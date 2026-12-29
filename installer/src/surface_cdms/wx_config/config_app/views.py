import os
import signal
from surface_cdms import recovery, runtime as rt
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django.utils.timezone import now

from surface_app.models import AnsibleRun
from surface_app.tasks import active_run
from .forms import InstallTypeForm


def index(request):
    run = active_run()
    checkpoint = recovery.pending() if not run else None
    form = InstallTypeForm(request.POST if request.method == "POST" else None)
    if not run and rt.authorized() and request.method == "POST" and form.is_valid():
        if checkpoint and request.POST.get("start_new") != checkpoint["metadata"]["installation_id"]:
            return redirect("wx_configuration")
        if checkpoint:
            rt.write(rt.session() / "start-new", checkpoint["metadata"]["installation_id"])
        form.save()
        return redirect("configure_surface")
    return render(request, "config_app/index.html", {
        "authenticated": rt.authorized(), "surface_form": form, "allow_surface_install": not run,
        "surface_task_id": run.task_id if run else None,
        "checkpoint": checkpoint["metadata"] if checkpoint else None,
        "last_run": AnsibleRun.objects.last(),
    })


@require_POST
def terminate_task(request, task_id):
    AnsibleRun.objects.filter(task_id=task_id, status__in=("PENDING", "STARTED", "RUNNING")).update(
        status="CANCELLING", updated_at=now()
    )
    return redirect("config-complete", task_id=task_id)


@require_POST
def shutdown(request):
    try:
        with rt.installation_lock():
            rt.discard(rt.session())
    except BlockingIOError:
        return HttpResponse("Installation active. Close this tab to leave it running.", status=409)
    # Deliver the response first, even when the parent ignored SIGINT.
    response = HttpResponse("SURFACE installer closed. You can close this tab.")
    close = response.close

    def stop_after_response():
        close()
        os.kill(os.getpid(), signal.SIGTERM)

    response.close = stop_after_response
    return response
