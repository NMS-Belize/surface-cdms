"""Group page-access APIs for the combined SURFACE User Management page.

Security policy:
- GET requires user-management:read; PUT requires user-management:write.
- Superusers automatically pass SURFACE's existing user_can() checks.
- Permission writes are full replacements, matching the old endpoint contract.
- Missing rows mean "no access". Read is required for Write or Delete.

Keep the URL names and response shapes of the old permission APIs so that the
existing Vue permission editor's behavior remains compatible.
"""

import json

from django.contrib.auth.models import Group
from django.db import IntegrityError
from django.db import transaction
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from wx.models import WxGroupPageAccess, WxPermissionPages
from wx.user_management_views import (
    AccessRevoked,
    InputError,
    PROTECTED_GROUP_IDS,
    _assert_current_actor,
    _audit,
    _body,
    _error,
    _text,
    user_management_api_required,
)


MAX_PERMISSION_PAYLOAD_BYTES = 262144


def _permission_error(message, http_status=400):
    """Use an error format already supported by SURFACE's wxFetch frontend."""
    return JsonResponse({"message": message}, status=http_status)


def _validated_group_name(request, current_id=None):
    """Accept only a small JSON body with a unique, non-blank group name."""
    data = _body(request, {"name"})
    name = _text(data, "name", Group._meta.get_field("name").max_length, required=True)
    duplicates = Group.objects.filter(name__iexact=name)
    if current_id is not None:
        duplicates = duplicates.exclude(pk=current_id)
    if duplicates.exists():
        raise InputError("A group with this name already exists.", "name")
    return name


@csrf_protect
@require_http_methods(["GET", "POST"])
@user_management_api_required()
def managed_groups_info(request):
    """GET retains the original list shape; POST creates a permissionless group."""
    if request.method == "GET":
        groups = list(Group.objects.order_by("name").values("id", "name"))
        return JsonResponse(groups, safe=False)

    try:
        with transaction.atomic():
            actor = _assert_current_actor(request.user.pk, "write")
            name = _validated_group_name(request)
            group = Group.objects.create(name=name)
        _audit("group_created", actor.pk, group.pk, name=group.name)
        return JsonResponse({"group": {"id": group.pk, "name": group.name}}, status=201)
    except AccessRevoked as exc:
        return _error(str(exc), status=403)
    except InputError as exc:
        return _error(str(exc), field=exc.field)
    except IntegrityError:
        return _error("A group with this name already exists.", field="name")


@csrf_protect
@require_http_methods(["GET", "PATCH", "DELETE"])
@user_management_api_required()
def managed_group_detail(request, group_id):
    """Inspect impact, rename, or delete an ordinary group.

    DELETE only needs a group ID: no user account is deleted. Django removes
    membership links and CASCADE removes the group's WxGroupPageAccess rows.
    The GET counts power a deliberate, informative confirmation dialog.
    """
    if request.method == "GET":
        group = Group.objects.filter(pk=group_id).first()
        if group is None:
            return _error("Group not found.", status=404)
        return JsonResponse({"group": {
            "id": group.pk,
            "name": group.name,
            "protected": group.pk in PROTECTED_GROUP_IDS,
            "user_count": group.user_set.count(),
            "page_permission_count": WxGroupPageAccess.objects.filter(group_id=group.pk).count(),
        }})

    try:
        with transaction.atomic():
            action = "delete" if request.method == "DELETE" else "write"
            actor = _assert_current_actor(request.user.pk, action)
            group = Group.objects.select_for_update().filter(pk=group_id).first()
            if group is None:
                return _error("Group not found.", status=404)

            # Even superusers cannot modify reserved groups via this page.
            if group.pk in PROTECTED_GROUP_IDS:
                return _error("This system group is protected from changes.", status=403)

            if request.method == "PATCH":
                name = _validated_group_name(request, current_id=group.pk)
                old_name = group.name
                group.name = name
                group.save(update_fields=["name"])
                result = {"id": group.pk, "name": group.name}
            else:
                old_name = group.name
                removed_users = group.user_set.count()
                removed_access = WxGroupPageAccess.objects.filter(group_id=group.pk).count()
                group.delete()

        if request.method == "PATCH":
            _audit("group_renamed", actor.pk, group_id, old_name=old_name, new_name=name)
            return JsonResponse({"group": result})

        _audit("group_deleted", actor.pk, group_id, name=old_name,
               affected_users=removed_users, affected_page_access=removed_access)
        return JsonResponse({
            "message": "Group deleted successfully.",
            "affected_users": removed_users,
            "removed_page_permissions": removed_access,
        })
    except AccessRevoked as exc:
        return _error(str(exc), status=403)
    except InputError as exc:
        return _error(str(exc), field=exc.field)
    except IntegrityError:
        return _error("A group with this name already exists.", field="name")


@require_http_methods(["GET"])
@user_management_api_required()
def managed_permission_pages_info(request):
    """Return the same category metadata consumed by the old permission matrix."""
    pages = (
        WxPermissionPages.objects
        .select_related("category")
        .order_by("category__sort_order", "category__name", "name")
    )

    output = []
    for page in pages:
        output.append({
            "id": page.pk,
            "name": page.name,
            "url_name": page.url_name,
            "description": page.description,
            "category": {
                "id": page.category_id,
                "name": page.category.name if page.category_id else None,
            },
        })

    return JsonResponse(output, safe=False)


@csrf_protect
@require_http_methods(["GET", "PUT"])
@user_management_api_required()
def managed_group_page_access(request, group_id):
    """Read or fully replace the access matrix for a Django group.

    GET returns a dict keyed by page URL names, containing only existing rows.
    PUT accepts a dict with every page key and read/write/delete booleans.

    The old endpoint also used PUT as a full replacement. We additionally
    require *all* current pages in the payload: if a new page appears while
    an administrator is editing, a stale save must not silently revoke its
    access (or overwrite a concurrently updated set of page definitions).
    """
    if not Group.objects.filter(pk=group_id).exists():
        return _permission_error("Group not found.", http_status=404)

    if request.method == "GET":
        rows = (
            WxGroupPageAccess.objects
            .filter(group_id=group_id)
            .select_related("page")
        )
        data = {
            row.page.url_name: {
                "can_read": row.can_read,
                "can_write": row.can_write,
                "can_delete": row.can_delete,
            }
            for row in rows
        }
        return JsonResponse(data)

    if request.content_type != "application/json":
        return _permission_error("Content-Type must be application/json.")

    if len(request.body) > MAX_PERMISSION_PAYLOAD_BYTES:
        return _permission_error("Permission data is too large.")

    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _permission_error("Invalid JSON request body.")

    if not isinstance(payload, dict):
        return _permission_error("Expected an object keyed by page URL names.")

    # Serialize writes to the same group. The original implementation deletes
    # and recreates all rows, so transactions are essential to avoid partial
    # changes if a database constraint fails.
    with transaction.atomic():
        group = Group.objects.select_for_update().filter(pk=group_id).first()
        if group is None:
            return _permission_error("Group not found.", http_status=404)

        # Reserved administrative groups are read-only, including for Django
        # superusers. They still remain visible through the GET API.
        if group.pk in PROTECTED_GROUP_IDS:
            return _permission_error("This system group's permissions are protected.", http_status=403)

        # Recheck the actor's latest membership/permissions inside the same
        # transaction rather than relying only on the initial HTTP check.
        try:
            _assert_current_actor(request.user.pk, "write")
        except AccessRevoked as exc:
            return _permission_error(str(exc), http_status=403)

        pages = {
            page.url_name: page
            for page in WxPermissionPages.objects.all()
        }
        submitted = set(payload)
        expected = set(pages)

        unknown = submitted - expected
        if unknown:
            return _permission_error("Unknown page: {}.".format(sorted(unknown)[0]))

        # Reject incomplete submissions rather than accidentally deleting
        # permissions for hidden/unloaded pages during a full PUT replacement.
        missing = expected - submitted
        if missing:
            return _permission_error(
                "Permission pages have changed. Refresh and try again.",
                http_status=409,
            )

        replacements = []
        for url_name, flags in payload.items():
            if not isinstance(flags, dict):
                return _permission_error("{}: expected permission flags.".format(url_name))

            permitted_fields = {"can_read", "can_write", "can_delete"}
            if set(flags) != permitted_fields:
                return _permission_error("{}: expected Read, Write and Delete flags.".format(url_name))

            # bool("false") is True in Python. Require JSON booleans exactly to
            # prevent unexpectedly granting permissions on malformed requests.
            if any(type(flags[field]) is not bool for field in permitted_fields):
                return _permission_error("{}: permission flags must be booleans.".format(url_name))

            can_read = flags["can_read"]
            can_write = flags["can_write"]
            can_delete = flags["can_delete"]

            if (can_write or can_delete) and not can_read:
                return _permission_error(
                    "{}: Read must be enabled for Write or Delete.".format(url_name)
                )

            # The absence of a record means no access. Do not create all-false
            # rows: this matches the existing WxGroupPageAccess storage rules.
            if not (can_read or can_write or can_delete):
                continue

            replacements.append(WxGroupPageAccess(
                group=group,
                page=pages[url_name],
                can_read=can_read,
                can_write=can_write,
                can_delete=can_delete,
            ))

        WxGroupPageAccess.objects.filter(group=group).delete()
        if replacements:
            WxGroupPageAccess.objects.bulk_create(replacements)

    return JsonResponse({"message": "ok"})