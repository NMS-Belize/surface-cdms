"""Run on temporary trees only. Simulate Docker and sudo, never deploy."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from unittest.mock import patch

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp).resolve()
    os.environ.update(HOME=tmp, DJANGO_SETTINGS_MODULE="wx_config.settings")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src/surface_cdms/wx_config"))
    os.chdir(sys.path[0])
    import django
    django.setup()
    from django.test import Client
    from django.core.management import call_command
    from django.urls import reverse
    from click.testing import CliRunner
    from surface_cdms import runtime as rt, previous as prev
    from surface_cdms.cli import main
    from surface_app.tasks import AnsibleRun, finish

    assert rt.ROOT.parent == home
    rt.initialize()
    call_command("migrate", interactive=False, verbosity=0)
    call_command("collectstatic", interactive=False, verbosity=0)
    cli = CliRunner()
    assert "No previous" in cli.invoke(main, ["previous"]).output
    live = home / "surface"
    live.mkdir()
    (live / "keep").write_text("live")

    def fixture(status, legacy=False, parent=home):
        key = str(uuid.uuid4())
        hold = parent / (".surface-previous-" + key)
        hold.mkdir(mode=0o700)
        path = hold / "surface"
        (path / "api").mkdir(parents=True)
        for name in ("api/manage.py","api/startup.sh","api/production.env",".env","docker-compose.yml"):
            (path / name).write_text("surface-api surface-nginx surface-database")
        run = AnsibleRun.objects.create(task_id=key)
        if legacy:
            run.status = status
            run.output = " Previous deployment retained at " + str(path)
            run.save()
        else:
            root = rt.new_session("test")
            rt.write(root/"run", key)
            rt.write(root/"replacement-started", str(hold))
            rt.save(root/"pending.json", dict(installation_id=key, surface_repo_path=str(parent / "surface"),
                                            previous_directory=str(path)))
            finish(run, status)
            assert not root.exists()
        return key, path

    legacy, old = fixture("SUCCESS", True)
    other = home / "other"
    other.mkdir()
    failed, recovery = fixture("FAILURE", parent=other)
    retry, released = fixture("TIMEOUT")
    assert all(r["state"] == "Protected" for r in prev.inventory() if r["key"] != legacy)
    assert "ticket" not in next(r for r in prev.inventory() if r["key"] == failed)
    active, copy = fixture("SUCCESS")
    assert len(prev.inventory()) == 4
    assert "Protected" in cli.invoke(main, ["previous"]).output
    assert cli.invoke(main, ["cleanup"], input="0\n").exit_code == 0
    client = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
    url = reverse("retained", args=[active])
    assert client.get(reverse("retained", args=[failed])).status_code == 409
    assert client.get(reverse("config-complete",args=[active])).status_code == 200
    rows = {r["key"]:r for r in client.get(url).json()["rows"]}
    assert "ticket" not in rows[failed] and rows[failed]["state"] == "Protected"
    assert rows[retry]["state"] == "Released" and rows[retry]["ticket"] and released.exists()
    assert rows[active]["state"] == "Available"
    assert prev.records()[retry]["released_by"] == active
    print("Same-path retry released only its own recovery copy. No files removed.")
    data = dict(ticket=rows[active]["ticket"], password="test", confirm="REMOVE")
    assert client.post(url, data).status_code == 403
    data["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
    assert client.post(url, dict(data, confirm="")).status_code == 400
    assert client.post(url, dict(data, ticket="invalid")).status_code == 409
    with rt.installation_lock():
        assert client.post(url, data).status_code == 409
    print("Inventory, skip, session, failure protection, CSRF, ticket and lock checks passed")

    with patch.object(prev, "privileged", side_effect=["id", '[{"Source":"'+str(copy)+'/data"}]']):
        assert client.post(url, data).status_code == 409
    with patch.object(prev,"mounted",return_value=True):
        assert client.post(url, data).status_code == 409
    moved = copy.rename(copy.parent / "moved")
    copy.symlink_to(live)
    assert client.post(url, data).status_code == 409
    copy.unlink()
    moved.rename(copy)
    (copy/"changed").touch()
    assert client.post(url, data).status_code == 409
    assert copy.exists()
    print("Docker references, mounts, links and stale approvals blocked")

    def fake(password, args):
        assert password == "test"
        if args[0] == "/usr/bin/docker":
            return ""
        assert Path(args[-1]).resolve() in (old, copy, recovery, released)
        assert args[:-1] == ["/usr/bin/rm","-rf","--one-file-system","--"]
        subprocess.run(args, check=True)
        return ""

    with patch.object(prev, "privileged", side_effect=fake):
        data["ticket"] = next(r["ticket"] for r in client.get(url).json()["rows"] if r["key"] == active)
        assert client.post(url, data).status_code == 200
        assert client.post(url, data).status_code == 409
        assert not copy.exists() and old.exists() and "previous_directory" not in rt.read(rt.META)
        n = next(i for i, row in enumerate(prev.inventory(), 1) if row["key"] == legacy)
        result = cli.invoke(main, ["cleanup"], input=f"{n}\nREMOVE\ntest\n")
        assert result.exit_code == 0, (result.output,result.exception)
        assert not old.exists() and recovery.exists() and (live/"keep").read_text() == "live"
    print("Browser API and CLI each removed only the selected temporary installation")

    def select(key):
        return str(next(i for i,r in enumerate(prev.inventory(),1) if r["key"] == key))+"\n"

    with patch.object(prev, "privileged", side_effect=fake) as ops:
        override = ["cleanup", "--include-protected"]
        result = cli.invoke(main, ["cleanup"], input=select(failed))
        assert result.exit_code != 0 and recovery.exists()
        for answer in ("REMOVE\n", "DELETE RECOVERY COPY\nCancel\n"):
            result = cli.invoke(main, override, input=select(failed)+answer)
            assert "Nothing removed" in result.output and recovery.exists()
        with patch.object(prev, "mounted", return_value=True):
            assert all(r["stamp"] is None for r in prev.inventory(include_protected=True))
        ops.assert_not_called()
        result = cli.invoke(main, ["cleanup"], input=select(retry)+"REMOVE\ntest\n")
        assert result.exit_code == 0 and not released.exists() and recovery.exists()
        result = cli.invoke(main, override, input=select(failed)+"DELETE RECOVERY COPY\nREMOVE\ntest\n")
        assert result.exit_code == 0 and not recovery.exists() and (live/"keep").exists()
    assert not prev.inventory()
    print("Normal cleanup, protected override, both cancellation points and mount protection passed")
