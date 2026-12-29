"""Exercise a restore pause and resume in disposable wizard state, without sudo."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import uuid

import click
import yaml

with tempfile.TemporaryDirectory() as home:
    os.environ["HOME"] = home
    os.environ["DJANGO_SETTINGS_MODULE"] = "wx_config.settings"
    src = Path(__file__).resolve().parents[1] / "src"
    wizard = src / "surface_cdms/wx_config"
    sys.path[:0] = [str(src), str(wizard), str(wizard / "ansible/surface_app/project")]
    import django
    django.setup()
    from django.core.management import call_command
    from surface_app import tasks
    from surface_app.models import AnsibleRun
    from surface_cdms import recovery as rec, runtime as rt
    import restore_gate

    rt.initialize()
    call_command("migrate", interactive=False, verbosity=0)
    repo = Path(home) / "surface"
    (repo / "api").mkdir(parents=True)
    for name in ("api/manage.py", "api/startup.sh", ".env", "api/production.env"):
        (repo / name).write_text("private-test")
    (repo / "docker-compose.yml").write_text("surface-database surface-api surface-nginx")
    services = "".join(c * 64 + " " + service + "\n" for c, service in zip("abc", ("cache", "postgres", "redis")))
    mounts = json.dumps([dict(Source=str(repo / "data/postgresql"), Destination="/var/lib/postgresql/data")])

    def commands(password, args):
        assert password == "private-test"
        if "ps" in args:
            return services
        if "inspect" in args:
            return mounts
        assert "pg_controldata" in args[-1]
        return "Database system identifier: 56789\n"

    def migration(*args, stdout, **kwargs):
        stdout.write("  Applying wx.0080_auto_20260925_1617...")
        raise RuntimeError("pending trigger events private-test")

    with patch.object(restore_gate, "inspect_database", return_value=True), patch("sys.stderr", new_callable=io.StringIO) as err:
        try:
            restore_gate.restore(None, migration)
        except SystemExit as exc:
            diagnostic = err.getvalue() + str(exc)
        assert "wx.0080" in diagnostic and "private-test" not in diagnostic

    def runner(event_handler, **kwargs):
        result = dict(rc=1, stderr=diagnostic, invocation=dict(stdin="Unknown SURFACE migration history private-test"))
        event_handler(dict(event="runner_on_failed", event_data=dict(task=rec.MIGRATE, res=result)))
        return SimpleNamespace(rc=1, status="failed")

    def refuse():
        try:
            rec.prepare(root, "private-test")
        except click.ClickException:
            return
        raise AssertionError("Unsafe recovery accepted")

    with patch.object(rec, "privileged", commands), patch.object(rec, "docker"), patch("click.confirm", return_value=True):
        root = rt.new_session("private-test")
        refuse()
        run = AnsibleRun.objects.create(task_id=str(uuid.uuid4()))
        rt.write(root / "run", run.task_id)
        rt.save(root / "pending.json", dict(installation_id=run.task_id, installation_mode="restore",
                surface_repo_path=str(repo)+"/", application_port=8080, installer_version=rec.get_surface_version()))
        rt.write(root / "deployment/env/extravars", "create_admin: false\npassword: private-test")
        with patch.object(tasks.ansible_runner, "run", runner):
            tasks.execute(run, str(root / "deployment"), "install_surface.yml")
        run.refresh_from_db()
        assert run.status == "RECOVERY_REQUIRED" and not root.exists()
        line = run.events.get().stdout
        assert "wx.0080" in line and "Pending trigger events" in line
        assert "Unknown" not in line and "private-test" not in line + rec.CHECKPOINT.read_text()
        root = rt.new_session("private-test")
        (repo / ".env").write_text("changed")
        refuse()
        (repo / ".env").write_text("private-test")
        original = services
        services = services.replace("b"*64, "d"*64)
        refuse()
        services = original
        job = rec.prepare(root, "private-test")
        play = (root / "deployment/project/resume.yml").read_text()
        from surface_app.models import AnsibleEvent
        plan = tasks._count_plan(play)
        assert sum(plan.values()) == 12 < sum(tasks._planned_tasks().values())
        plan.pop(rec.CONFLICT)
        historical = AnsibleRun.objects.create(task_id="history",status="SUCCESS")
        for name in plan.elements():
            AnsibleEvent.objects.create(run=historical, task=name, event_type="runner_on_ok")
        state = tasks.get_ansible_task_status("history")
        assert state["resuming"] and state["completed"] == state["total"] == 11
        historical.delete()
        assert "pg_isready" in play and "POSTGRES_USER" in play and "POSTGRES_DB" in play
        assert rec.MIGRATE in play and rec.VERIFY in play and "Starting up SURFACE" in play
        for forbidden in ("load_initial_data", "Restore data dump", "restore_file", "Extract SURFACE", "Stop only", "fixtures"):
            assert forbidden not in play
        assert yaml.safe_load((root / "deployment/env/extravars").read_text())["with_data"] == "yes"
        with rt.installation_lock() as fd, patch.object(tasks, "launch") as launch:
            rec.launch(job, root, fd)
            resumed, directory, playbook, lock = launch.call_args.args
            assert resumed.task_id == job and lock == fd and playbook == "resume.yml"
            refuse()
            with patch.object(tasks.ansible_runner, "run", return_value=SimpleNamespace(rc=0, status="successful")):
                tasks.execute(resumed, directory, playbook)
            assert rt.read(rt.META)["installation_id"] == job
            assert not rec.CHECKPOINT.exists() and not root.exists()
    # Drive the HTTP endpoint with real CSRF, isolated state and mocked host operations.
    from django.test import Client
    from django.urls import reverse
    from surface_app.models import InstallType
    InstallType.objects.create(install_type="local")
    (rt.ROOT / "static").mkdir(exist_ok=True)
    client = Client(HTTP_HOST="localhost", enforce_csrf_checks=True)
    def pause_admin(event_handler, **kwargs):
        event_handler(dict(event="runner_on_failed", event_data=dict(task=rec.CONFLICT, res={})))
        return SimpleNamespace(rc=2, status="failed")

    with patch.object(rec, "privileged", commands), patch.object(rec, "docker"), \
            patch("surface_cdms.cli.validate_sudo_password", side_effect=lambda s:s=="private-test"), \
            patch.object(tasks, "launch") as launch:
        root = rt.new_session("private-test")
        run = AnsibleRun.objects.create(task_id=str(uuid.uuid4()))
        rt.write(root/"run", run.task_id)
        rt.save(root/"pending.json", dict(installation_id=run.task_id, installation_mode="restore",
                surface_repo_path=str(repo)+"/", application_port=8080, installer_version=rec.get_surface_version()))
        rt.write(root/"deployment/env/extravars", "create_admin: true")
        with patch.object(tasks.ansible_runner,"run",runner):
            tasks.execute(run,str(root/"deployment"),"install_surface.yml")
        assert not root.exists() and b'welcome-resume' in client.get('/').content
        url = reverse('recover-installation',args=[run.task_id])
        assert client.post(url,{}).status_code==403
        data=dict(csrfmiddlewaretoken=client.cookies["csrftoken"].value,action="resume",sudo="wrong")
        assert client.post(url,data).status_code==403 and not root.exists()
        data["sudo"]="private-test"
        assert client.post(url,dict(data,action="create")).status_code==400
        assert client.post(url,dict(data,action="skip")).status_code==400
        with rt.installation_lock():
            assert client.post(url,data).status_code==409
        (repo/".env").write_text("changed")
        assert client.post(url,data).status_code==409 and not root.exists()
        (repo/".env").write_text("private-test")
        for fail_again in (True,False):
            assert not tasks.get_ansible_task_status(run.task_id)["resume"]["admin"]
            assert client.post(url,data).status_code==200
            run,directory,playbook,fd=launch.call_args.args
            assert playbook == rec.BEFORE_ADMIN
            env=yaml.safe_load((root/"deployment/env/extravars").read_text())
            assert env["defer_admin"] and not env["admin_payload"] and not env["create_admin"]
            plan=tasks._count_plan((root/"deployment/project"/playbook).read_text())
            assert rec.MIGRATE in plan and "Collect Static Files" in plan
            assert "Starting up SURFACE" not in plan and "Create Admin User" not in plan
            def success(**kwargs):
                return SimpleNamespace(rc=0,status="successful")
            with patch.object(tasks.ansible_runner,"run",runner if fail_again else success):
                tasks.execute(run,directory,playbook)
            assert not root.exists() and rec.pending()["admin"]
            assert rec.pending()["reason"]==("migration" if fail_again else "admin_ready")
            url=reverse("recover-installation",args=[run.task_id])
        assert tasks.get_ansible_task_status(run.task_id)["resume"]["admin"]
        data.update(username="operator",email="a@example.org",secret=" secret ",confirm=" secret ")
        assert client.post(url,dict(data,action="create",confirm="bad")).status_code==400
        for choice in ("create","create","skip"):
            assert client.post(url,dict(data,action=choice)).status_code==200
            resumed,directory,playbook,fd=launch.call_args.args
            assert client.post(url,data).status_code==409
            env=yaml.safe_load((root/"deployment/env/extravars").read_text())
            assert env["create_admin"] == bool(env["admin_payload"]) == (choice=="create")
            if choice=="create":
                assert json.loads(rec.base64.b64decode(env["admin_payload"]))["password"]==" secret "
            plan=(root/"deployment/project"/playbook).read_text()
            assert "Restore data dump" not in plan and "load_initial_data" not in plan
            if launch.call_count>1:
                assert rec.MIGRATE not in plan and "Collect Static Files" not in plan and rec.VERIFY in plan
            url=reverse("recover-installation",args=[resumed.task_id])
            if choice=="skip":
                with patch.object(tasks.ansible_runner,"run",return_value=SimpleNamespace(rc=0,status="successful")):
                    tasks.execute(resumed,directory,playbook)
                assert not rec.CHECKPOINT.exists() and not root.exists()
            else:
                with patch.object(tasks.ansible_runner,"run",pause_admin):
                    tasks.execute(resumed,directory,playbook)
                assert rec.pending()["reason"]=="admin" and not root.exists()
                assert "private-test" not in rec.CHECKPOINT.read_text()
                assert tasks.get_ansible_task_status(resumed.task_id)["resume"]["admin"]
        fail=AnsibleRun.objects.create(task_id="failed",status="FAILURE")
        assert client.post(reverse("recover-installation",args=[fail.task_id]),dict(data, action="review")).status_code==200
        assert rt.authorized() and not (root/"run").exists()
        rt.discard(root)
    print("Browser recovery, invalid credentials, lock, duplicate retries, skip and review passed.")
    print("Restore pause, redaction, identity checks and continuation passed.")
