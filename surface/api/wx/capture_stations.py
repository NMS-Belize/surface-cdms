"""Station eligibility shared by the two manual capture forms only."""
from django.http import JsonResponse


def criteria(*, synoptic):
    return dict(is_active=True, is_automatic=False, is_reference=False,
                is_synoptic=synoptic)


def eligible(station, *, synoptic):
    # A null classification must not silently match either form.
    return all(getattr(station, name) is value
               for name, value in criteria(synoptic=synoptic).items())


def set_station_context(context, station_model, request, *, synoptic):
    stations = list(station_model.objects.filter(**criteria(synoptic=synoptic))
                    .values("id", "name", "code"))
    context["station_list"] = stations
    requested = request.GET.get("station_id")
    selected = next((s["id"] for s in stations if str(s["id"]) == requested), None)
    context["station_id"] = selected if selected is not None else "null"
    context["capture_station_notice"] = (
        message(synoptic) if requested not in (None, "", "null") and selected is None else ""
    )


def message(synoptic):
    if synoptic:
        return "SYNOP Capture requires an active manual synoptic station. Use Daily Capture for non-synoptic stations."
    return "Daily Capture requires an active manual non-synoptic station. Use SYNOP Capture for synoptic stations."


def rejected(*, synoptic):
    return JsonResponse({"success": False, "error": "ineligible_capture_station",
                         "message": message(synoptic)}, status=422)


def lock_eligible(cursor, station_id, offset, *, synoptic):
    # Execute on the caller's connection. FOR SHARE keeps classification
    # and UTC offset stable through the mutation, including external writers.
    cursor.execute("""
        SELECT id FROM wx_station
        WHERE id = %s AND is_active IS TRUE AND is_automatic IS FALSE
          AND is_reference IS FALSE AND is_synoptic = %s
          AND utc_offset_minutes = %s
        FOR SHARE
    """, [int(station_id), synoptic, int(offset)])
    return bool(cursor.fetchall())
