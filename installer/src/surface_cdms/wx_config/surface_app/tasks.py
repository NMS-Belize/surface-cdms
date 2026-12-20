"""Queue-free, single-installation lifecycle for the local wizard."""
import os
from collections import Counter
from functools import lru_cache
import yaml
import subprocess
import sys
import threading
import time
import uuid
import sqlite3

import ansible_runner
from django.conf import settings
from django.utils.timezone import now

from surface_cdms.runtime import installation_lock
from .models import AnsibleEvent, AnsibleRun
from .utils import process_form
from .checks import approved
from surface_cdms import runtime as rt, recovery
from surface_cdms.previous import remember, session_tag, release_previous
from datetime import timedelta
from pathlib import Path
import re

ACTIVE = ("PENDING", "STARTED", "RUNNING", "CANCELLING")


def finish(run, status, message=""):
    """Commit successful metadata or protect the previous copy, then retire the temporary session."""
    root = rt.session()
    owned = (root / "run").is_file() and (root / "run").read_text() == run.task_id
    previous = None
    try:
        if owned and (root / "replacement-started").exists():
            previous = rt.read(root / "pending.json").get("previous_directory")
        if owned and status == "SUCCESS":
            metadata = rt.read(root / "pending.json")
            if metadata.get("installation_id") != run.task_id:
                raise ValueError("Missing deployment metadata")
            stop = now()
            seconds = int((stop - run.started_at).total_seconds())
            metadata.update(install_status="installed", cleanup_session=session_tag(), installed_at=stop.isoformat(),
                            install_started_at=run.started_at.isoformat(),
                            install_duration_seconds=seconds, install_duration_minutes=round(seconds / 60, 2))
            rt.save(rt.META, metadata)
            rt.DRAFT.unlink(missing_ok=True)
            recovery.CHECKPOINT.unlink(missing_ok=True)
        elif owned:
            rt.invalidate(root)
    except (OSError, ValueError, TypeError):
        message += " Could not update deployment metadata. Check services before retrying."
        if status == "SUCCESS":
            status = "FAILURE"
    finally:
        if owned:
            try:
                rt.discard(root)
            except OSError:
                message += " Workspace cleanup incomplete. Restart the installer to retry cleanup."
    if previous:
        try:
            remember(run.task_id, previous, status)
        except (OSError, ValueError):
            rt.log("Previous directory inventory unavailable", run.task_id)
        message += " Previous deployment retained at " + previous
    rt.log(status, run.task_id)
    AnsibleRun.objects.filter(pk=run.pk).update(
        status=status, output=message, finished_at=now(), updated_at=now()
    )

    if owned and status == "SUCCESS" and metadata.get("surface_repo_path"):
        try:
            release_previous(metadata, run.started_at)
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            rt.log("Could not release earlier recovery copies", run.task_id)


def recover_locked():
    # Only the lock owner can conclude that no worker still owns this run.
    AnsibleEvent.objects.filter(created_at__lt=now() - timedelta(days=30)).delete()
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
    """Pass the open lock descriptor to the child so a browser disconnect cannot unlock a live run."""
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
        if not rt.authorized():
            raise PermissionError("Start a new authenticated session")
        form.approval = approved(form)
        run = AnsibleRun.objects.create(task_id=str(uuid.uuid4()), port=form.cleaned_data["surface_port"])
        try:
            rt.write(rt.session() / "run", run.task_id)
            rt.save(rt.session() / "approved.json", form.approval)
            rt.log("Started", run.task_id)
            directory, playbook = process_form(form, install_type)
            launch(run, directory, playbook, fd)
        except Exception:
            finish(run, "FAILURE", "Check the backup source, deployment path and configuration.")
            if rt.session().exists():
                rt.discard(rt.session())
        return run


def execute(run, directory, playbook):
    """Stream structured events into SQLite. Only allowlisted details may reach the progress page."""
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

    try:
        source = Path(directory, "project", playbook).read_text()
    except OSError:
        finish(run, "FAILURE", "Deployment playbook unavailable.")
        return
    safe_tasks = set(re.findall(r"(?m)^ *- name: ([^{}\n]+)$", source))

    event_types = {"runner_on_ok", "runner_on_failed", "runner_on_unreachable",
                   "runner_on_skipped", "runner_on_start", "playbook_on_task_start",
                   "playbook_on_play_start", "playbook_on_start", "playbook_on_stats",
                   "runner_item_on_ok", "runner_item_on_failed", "runner_on_retry"}

    migration_failed = False

    def event_handler(event):
        nonlocal migration_failed
        # Store structured diagnostics only. Raw Runner output may contain
        # passwords, module arguments, environment dumps or FTP URLs.
        data = event.get("event_data") or {}
        kind = event.get("event") or "output"
        if kind not in event_types:
            kind = "output"
        task = data.get("task", "")
        if task not in safe_tasks:
            task = ""
        result = data.get("res") or {}
        code = result.get("rc") if isinstance(result, dict) else None
        line = f"{kind} {task}".strip()
        if type(code) is int:
            line += f" (exit {code})"
        if kind in ("runner_on_failed", "runner_on_unreachable"):
            # Invocation arguments include the entire migration script, including
            # every possible error. Only inspect actual process output.
            diagnostic = " ".join(str(result.get(k, "")) for k in ("stderr", "stdout", "msg")) if isinstance(result, dict) else ""
            if kind == "runner_on_failed" and task in (recovery.MIGRATE, recovery.VERIFY):
                migration_failed = True
                step = re.search(r"Failed step wx\.([0-9]{4})\b", diagnostic)
                if step:
                    line += " - wx." + step[1]
            for phrase in ("Pending trigger events", "404 Not Found", "No space left on device", "Permission denied",
                           "Unknown SURFACE migration history", "Inconsistent migration history", "Database migration failed",
                           "Conflicting migration branches", "Reverse migration blocked", "Pending migrations remain",
                           "Connection refused", "Address already in use", "Temporary failure resolving",
                           "Unsafe backup member or unsupported tablespace", "Incomplete PostgreSQL physical backup",
                           "Damaged backup archive", "Expected PostgreSQL 13", "Insufficient space for database extraction",
                           "Backup changed", "Insufficient free space", "Docker unavailable during deployment",
                           "Replacement was not approved or old services are running",
                           "Destination changed after approval", "Parent directory changed",
                           "Check Docker daemon access and the Compose v2 plugin"):
                if phrase.lower() in " ".join(diagnostic.lower().split()):
                    line += " - " + phrase
            # Keep diagnostics specific without logging raw Ansible output.
            if isinstance(result, dict):
                ports = re.fullmatch(
                    r"TCP ports (?:still unavailable after shutdown|unavailable during final check): "
                    r"[0-9]{1,5}(?:, [0-9]{1,5})?",
                    str(result.get("stderr", "")).strip(),
                )
                if ports:
                    line += " - " + ports.group()
        AnsibleEvent.objects.create(run=run, event_type=kind, host="localhost", task=task, stdout=line)
        rt.log(line, run.task_id)
        if task:
            rows.update(current_task=task, updated_at=now())
        return True

    try:
        result = ansible_runner.run(
            private_data_dir=str(directory), playbook=playbook, ident=run.task_id,
            envvars={"ANSIBLE_BECOME_PASSWORD_FILE": str(rt.session() / "sudo")},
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
    elif migration_failed:
        try:
            recovery.save(rt.session(), run.task_id)
        except Exception:
            finish(run, "FAILURE", "Migration failed. No verified restore checkpoint. Inspect the database before retrying.")
        else:
            finish(run, "RECOVERY_REQUIRED", "Correct the migration, then run surface install --resume.")
    else:
        finish(run, "FAILURE", f"Playbook failed with exit code {result.rc}.")


@lru_cache(maxsize=1)
def _planned_tasks():
    """Count named leaf tasks in the local, single-host deployment play."""
    def leaves(tasks):
        for task in tasks:
            if "block" in task:
                yield from leaves(task["block"])
            elif task.get("name"):
                yield task["name"]
    path = Path(__file__).resolve().parents[1] / "ansible/surface_app/project/install_surface.yml"
    try:
        return Counter(name for play in yaml.safe_load(path.read_text())
                       for name in leaves(play.get("tasks", [])))
    except (OSError, yaml.YAMLError):
        return Counter()


def progress_counts(events):
    # Count the final per-task result, never the individual loop items or retries.
    plan = _planned_tasks()
    results = Counter(e["task"] for e in events
                      if e["event_type"] in ("runner_on_ok", "runner_on_skipped"))
    total = sum(plan.values())
    done = sum((plan & results).values())
    return done, total


def installation_progress(events, status):
    if status == "SUCCESS":
        return 100
    done, total = progress_counts(events)
    return min(99, 100 * done // total) if total else 0


def get_ansible_task_status(task_id):
    active_run()
    run = AnsibleRun.objects.filter(task_id=task_id).first()
    if not run:
        return {"status": "NOT_FOUND", "events": []}
    events = list(run.events.order_by("id").values("event_type", "host", "task", "stdout"))
    done, total = progress_counts(events)
    failed = next((e for e in reversed(events) if e["event_type"] in
                   ("runner_on_failed", "runner_on_unreachable")), None)
    fault = failed["task"] if failed else ""
    hint = "general"
    if fault.startswith(("Check restored history", "Confirm all database migrations")):
        hint = "migration"
    elif fault == "Create Admin User":
        hint = "admin_create"
    elif fault == "Verify new administrator login in running SURFACE":
        hint = "admin_login"
    elif "database access" in fault:
        hint = "credentials"
    elif "PostgreSQL" in fault or "data dump" in fault:
        hint = "backup"
    elif "web response" in fault:
        hint = "web"
    elif "Docker" in fault:
        hint = "docker"
    elif "fixtures" in fault:
        hint = "fixtures"
    elif "reserve the destination" in fault:
        hint = "destination"
    end = run.finished_at or now()
    return {
        "elapsed": max(0, int((end - run.started_at).total_seconds())),
        "completed": done, "total": total,
        "heartbeat_age": (max(0, int((end - run.last_heartbeat_at).total_seconds()))
                          if run.status in ACTIVE and run.last_heartbeat_at else None),
        "failed_task": fault, "hint": hint,
        "can_retry": (run.status in ("FAILURE", "CANCELLED", "TIMEOUT", "INTERRUPTED")
                      and rt.authorized() and run.pk == AnsibleRun.objects.last().pk),
        "admin_verified": run.status == "SUCCESS" and any(
            e["event_type"] == "runner_on_ok" and e["task"] == "Verify new administrator login in running SURFACE"
            for e in events),
        "restored": any(e["task"] in ("Check restored history and apply forward migrations",
                                     "Verify restored schema and apply reviewed migrations") and
                        e["event_type"] == "runner_on_ok" for e in events) and run.status == "SUCCESS",
        "progress": installation_progress(events, run.status),
        "task_id": task_id, "status": run.status, "message": run.output,
        "current_task": run.current_task, "port": run.port,
        "events": events,
    }
