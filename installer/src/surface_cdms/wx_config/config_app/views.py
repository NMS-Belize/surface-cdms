import os
import signal
from django.http import HttpResponse
from django.shortcuts import render, redirect
from django.views.decorators.http import require_POST
from django.utils.timezone import now

from surface_app.models import AnsibleRun
from surface_app.tasks import active_run
from .forms import InstallTypeForm


def index(request):
    run = active_run()
    form = InstallTypeForm(request.POST if request.method == "POST" else None)
    if not run and request.method == "POST" and form.is_valid():
        form.save()
        return redirect("configure_surface")
    return render(request, "config_app/index.html", {
        "surface_form": form, "allow_surface_install": not run,
        "surface_task_id": run.task_id if run else None,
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
    if active_run():
        return HttpResponse("Installation active. Close this tab to leave it running.", status=409)
    os.kill(os.getpid(), signal.SIGINT)
    return HttpResponse("Server shutting down...")
