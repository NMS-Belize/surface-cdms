"""Queue-free, single-installation lifecycle for the local wizard."""
import os
import subprocess
import sys
import threading
import time
import uuid

import ansible_runner
from django.conf import settings
from django.utils.timezone import now

from surface_cdms.runtime import installation_lock
from .models import AnsibleEvent, AnsibleRun
from .utils import process_form, update_install_metadata_status

ACTIVE = ("PENDING", "STARTED", "RUNNING", "CANCELLING")


def finish(run, status, message=""):
    try:
        update_install_metadata_status("installed" if status == "SUCCESS" else "failed")
    except (OSError, ValueError, TypeError):
        message += " Could not update installation metadata."
        if status == "SUCCESS":
            status = "FAILURE"
    AnsibleRun.objects.filter(pk=run.pk).update(
        status=status, output=message, finished_at=now(), updated_at=now()
    )


def recover_locked():
    # Only the lock owner can conclude that no worker still owns this run.
    for run in AnsibleRun.objects.filter(status__in=ACTIVE):
        finish(run, "INTERRUPTED", "Worker stopped unexpectedly. Check services before retrying.")


def active_run():
    if not AnsibleRun.objects.filter(status__in=ACTIVE).exists():
        return None
    try:
        with installation_lock():
            recover_locked()
    except BlockingIOError:
        pass
    return AnsibleRun.objects.filter(status__in=ACTIVE).last()


def launch(run, directory, playbook, fd):
    child = subprocess.Popen(
        [sys.executable, "manage.py", "run_installation", run.task_id,
         directory, playbook, str(fd)],
        cwd=settings.BASE_DIR, start_new_session=True, pass_fds=(fd,),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    threading.Thread(target=child.wait, daemon=True).start()


def submit_installation(form, install_type):
    with installation_lock() as fd:
        recover_locked()
        run = AnsibleRun.objects.create(task_id=str(uuid.uuid4()), port=form.cleaned_data["surface_port"])
        try:
            directory, playbook = process_form(form, install_type)
            launch(run, directory, playbook, fd)
        except Exception:
            finish(run, "FAILURE", "Could not prepare configuration or launch worker.")
        return run


def execute(run, directory, playbook):
    rows = AnsibleRun.objects.filter(pk=run.pk)
    if not rows.filter(status="PENDING").update(
        status="RUNNING", process_id=os.getpid(), last_heartbeat_at=now(), updated_at=now()
    ):
        if rows.filter(status="CANCELLING").exists():
            finish(run, "CANCELLED")
        return

    last_seen = time.monotonic()

    def cancel():
        nonlocal last_seen
        if time.monotonic() - last_seen >= 5:
            rows.update(last_heartbeat_at=now())
            last_seen = time.monotonic()
        return rows.filter(status="CANCELLING").exists()

    def event_handler(event):
        data = event.get("event_data") or {}
        task = data.get("task") or event.get("task") or ""
        AnsibleEvent.objects.create(
            run=run, event_type=event.get("event") or "output", host=data.get("host"),
            task=task, stdout=event.get("stdout") or "",
        )
        if task:
            rows.update(current_task=task, updated_at=now())
        return True

    try:
        result = ansible_runner.run(
            private_data_dir=str(directory), playbook=playbook, ident=run.task_id,
            event_handler=event_handler, cancel_callback=cancel, quiet=True,
        )
    except Exception as exc:
        finish(run, "FAILURE", f"Runner stopped unexpectedly ({type(exc).__name__}).")
        return
    if result.status == "successful" and result.rc == 0:
        finish(run, "SUCCESS")
    elif result.status == "canceled":
        finish(run, "CANCELLED", "Cancelled. Review partial changes before retrying.")
    elif result.status == "timeout":
        finish(run, "TIMEOUT", "Installation exceeded the configured time limit.")
    else:
        finish(run, "FAILURE", f"Playbook failed with exit code {result.rc}.")


def get_ansible_task_status(task_id):
    active_run()
    run = AnsibleRun.objects.filter(task_id=task_id).first()
    if not run:
        return {"status": "NOT_FOUND", "events": []}
    return {
        "task_id": task_id, "status": run.status, "message": run.output,
        "current_task": run.current_task, "port": run.port,
        "events": list(run.events.order_by("id").values("event_type", "host", "task", "stdout")),
    }
