from django.core import signing
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods
from surface_cdms import previous
import sqlite3
import os
import pwd
from surface_cdms import runtime as rt
from .utils import retry_defaults
from . import countries
import secrets
from cryptography.fernet import Fernet
import string

from django.shortcuts import render, redirect
from django.urls import reverse
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST
from .checks import review, ReviewRequired
from django.conf import settings
from django.utils.translation import gettext as _
from .forms import SurfaceConfigurationForm
from .models import InstallType, AnsibleRun
from .tasks import active_run, submit_installation, get_ansible_task_status



# Safe for Docker Compose .env / env_file values.
# Avoid "$" because Docker Compose treats it as variable interpolation.
# Avoid quotes, spaces, backslashes, and shell-sensitive characters.
SAFE_ENV_SECRET_CHARS = string.ascii_letters + string.digits + "_-.@#"


@require_POST
def preflight(request):
    if not rt.authorized():
        return JsonResponse({"error": "Session expired. Exit and restart the wizard."}, status=409)
    try:
        return JsonResponse(review(request.POST))
    except (OSError, ValueError, KeyError):
        return JsonResponse({"error": "Could not inspect this workspace. Restart the wizard."}, status=409)


@never_cache
@sensitive_post_parameters()
def configure_surface(request):
    install_type = InstallType.objects.last()
    if not install_type or active_run() or not rt.authorized():
        return redirect("wx_configuration")
    form = SurfaceConfigurationForm(request.POST if request.method == "POST" else None, initial=retry_defaults())
    if request.method == "POST" and form.is_valid():
        try:
            run = submit_installation(form, install_type)
        except ReviewRequired as error:
            form.add_error(None, str(error))
        except (BlockingIOError, PermissionError):
            return redirect("wx_configuration")
        else:
            return redirect("config-complete", task_id=run.task_id)

    # Preload the home directory of the account running Django.
    user_home_dir = pwd.getpwuid(os.geteuid()).pw_dir

    return render(request, 'surface_app/configuration.html', {'form': form, 'countries': countries.catalog(), 'default_brand': countries.brand_urls('XXX'), 'user_home_dir': user_home_dir, 'install_type':  install_type.install_type, })


# get the status of the current task
@require_GET
def task_status(request, task_id):
    task_status = get_ansible_task_status(task_id)

    return JsonResponse(task_status)


# config_complete page view
def config_complete(request, task_id):
    # check if task id exists if not redirect to the home page (wx_configuration)
    if AnsibleRun.objects.filter(task_id=task_id).exists():
        meta = rt.read(rt.META)
        try:
            root = rt.session()
            if (root / "run").read_text() == task_id:
                meta = rt.read(root / "pending.json")
        except (OSError, RuntimeError):
            pass
        code = meta.get("country") if meta.get("installation_id") == task_id else None
        return render(request, "surface_app/config_complete.html", {
            "task_id": task_id, "brand": countries.brand_urls(code or "XXX"),
        })
    else:
        return redirect(reverse('wx_configuration'))


def generate_env_safe_secret(length=50):
    """
    Generate a random secret that is safe to write into Docker Compose env files.

    This avoids characters like '$' that Docker Compose may interpret as
    environment variable references.
    """

    return "".join(secrets.choice(SAFE_ENV_SECRET_CHARS) for _ in range(length))


# generate encryption key
def gen_encrypt_key(request):
    """
    Generate a Fernet encryption key.

    Fernet keys are URL-safe base64 strings and are safe for env files.
    Example characters: letters, numbers, '-', '_', '='
    """

    key = Fernet.generate_key().decode("utf-8")
    return JsonResponse({"key": key})


# generate secret key
def gen_secret_key(request):
    """
    Generate a Django SECRET_KEY value that is safe for Docker Compose env files.

    Not using Django's get_random_secret_key() here because it can include '$',
    which Docker Compose interprets as variable interpolation.
    """

    key = generate_env_safe_secret(50)
    return JsonResponse({"key": key})


# generate password key
def gen_db_pwd(request):
    """
    Generate a database password safe for Docker Compose env files.
    """

    pwd = generate_env_safe_secret(32)
    return JsonResponse({"pwd": pwd})


# retrieve country details
@require_GET
def retr_country_details(request):
    item = countries.catalog().get(request.GET.get("iso3_code"))
    if item:
        return JsonResponse(item)
    return JsonResponse({"error": "Unknown country"}, status=404)


@never_cache
@sensitive_post_parameters("password")
@require_http_methods(["GET", "POST"])
def retained(request, task_id):
    try:
        if not (previous.current_session(task_id) and
                AnsibleRun.objects.filter(task_id=task_id, status="SUCCESS").exists()):
            return JsonResponse({"error": "Use surface previous to review retained installations."}, status=409)
        salt = "cleanup-" + task_id
        if request.method == "POST":
            if request.POST.get("confirm") != "REMOVE":
                return JsonResponse({"error": "Type REMOVE to confirm."}, status=400)
            key, stamp = signing.loads(request.POST.get("ticket", ""), salt=salt, max_age=900)
            previous.remove(key, stamp, request.POST.get("password"), task_id)
            return JsonResponse({"removed": True})
        rows = previous.inventory()
        for row in rows:
            stamp = row.pop("stamp")
            if stamp:
                row["ticket"] = signing.dumps([row["key"], stamp], salt=salt)
        return JsonResponse({"rows": rows})
    except signing.BadSignature:
        message = "Selection expired. Refresh this page."
    except BlockingIOError:
        message = "Installation or cleanup in progress. Try again later."
    except (ValueError, RuntimeError, OSError, sqlite3.Error):
        message = ("Could not complete the request. Check your password and Docker access. "
                   "Run surface previous to check the remaining copies.")
    return JsonResponse({"error": message}, status=409)
