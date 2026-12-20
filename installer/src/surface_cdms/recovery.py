"""Keep only public deployment facts after a migration failure, never credentials."""
import base64
import hashlib
import json
from pathlib import Path
import re
import uuid

import click
import yaml

from . import runtime as rt
from .preflight import docker, target_state
from .previous import privileged
from .version import get_surface_version

CHECKPOINT = rt.ROOT / "restore-recovery.json"
MIGRATE = "Check restored history and apply forward migrations"
VERIFY = "Confirm all database migrations are complete"
READY = "Wait for PostgreSQL to accept connections"
FIELDS = ("metadata_version", "installation_id", "installation_mode", "installation_type",
          "surface_repo_path", "compose_file", "surface_cdms_version", "installer_version",
          "country", "timezone", "application_port", "operating_system", "operating_system_version",
          "previous_directory")


def identity(repo, password):
    if repo.resolve(strict=True) != repo or target_state(repo)[0] != "replace":
        raise ValueError("Unexpected restore location")
    docker(repo, True, password)
    cli = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
    listing = privileged(password, cli + ["ps", "--no-trunc", "--filter",
        "label=com.docker.compose.project=surface", "--format",
        '{{.ID}} {{.Label "com.docker.compose.service"}}'])
    services = [line.split() for line in listing.splitlines()]
    if len(services) != 3 or sorted(pair[1] for pair in services if len(pair) == 2) != ["cache", "postgres", "redis"]:
        raise ValueError("Expected only the database and cache services")
    db = next(pair[0] for pair in services if pair[1]=="postgres")
    if not re.fullmatch("[0-9a-f]{64}", db):
        raise ValueError("Unknown database container")
    mounts = json.loads(privileged(password, cli + ["inspect", "--type", "container",
        "--format", "{{json .Mounts}}", db]))
    if not any(m["Source"] == str(repo/"data/postgresql") and
               m["Destination"] == "/var/lib/postgresql/data" for m in mounts):
        raise ValueError("Unexpected database mount")
    # Only read PostgreSQL's numeric cluster ID. Do not capture container env.
    control = privileged(password, cli + ["exec", "--user", "postgres", db,
        "sh", "-ec", 'LC_ALL=C pg_controldata "$PGDATA"'])
    cluster = re.search(r"(?m)^Database system identifier:\s*([0-9]+)\s*$", control)
    if not cluster:
        raise ValueError("Database identity unavailable")
    files = {}
    for name in ("docker-compose.yml", ".env", "api/production.env", "api/manage.py", "api/startup.sh"):
        path = repo / name
        files[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    stat = repo.stat()
    return dict(directory=[stat.st_dev, stat.st_ino], files=files, container=db, cluster=cluster[1])


def save(root, task_id):
    meta = rt.read(root/"pending.json")
    if meta.get("installation_id") != task_id or meta.get("installation_mode") != "restore":
        raise ValueError("Only a restored deployment can resume")
    variables = yaml.safe_load((root/"deployment/env/extravars").read_text())
    repo = Path(meta["surface_repo_path"])
    stamp = identity(repo, (root/"sudo").read_text().strip("\n"))
    rt.save(CHECKPOINT, dict(metadata={k:meta[k] for k in FIELDS if k in meta},
                             admin=bool(variables["create_admin"]), identity=stamp))


def resume_play(source):
    # Build a new, short play from the packaged continuation. Never replay
    # archive extraction, container replacement, setup or initial fixtures.
    play, = yaml.safe_load(source)
    groups = play["tasks"]
    i = next(i for i,g in enumerate(groups) if g["name"] == "Start Docker services")
    steps = groups[i]["block"]
    start = next(i for i,t in enumerate(steps) if t["name"] == READY)
    checks = [t for t in steps[start:] if t["name"] != "Initialise fresh database with migrations and fixtures"]
    if [t["name"] for t in checks] != [READY, "Verify database access using SURFACE credentials", MIGRATE, VERIFY]:
        raise ValueError("Unexpected restore playbook")
    play["tasks"] = [dict(groups[i], block=checks), *groups[i+1:]]
    def leaves(tasks):
        for task in tasks:
            if "block" in task:
                yield from leaves(task["block"])
            else:
                yield task["name"]

    # Fail closed if a future playbook adds work to the continuation.
    if list(leaves(play["tasks"][1:])) != [
        "Verify the static dir", "Collect Static Files", "Create Admin User",
        "Starting up SURFACE", "Verify the data dir", "Wait for SURFACE web response",
        "Verify new administrator login in running SURFACE",
    ]:
        raise ValueError("Unexpected post-migration steps")
    return yaml.safe_dump([play], sort_keys=False, width=200)


def prepare(root, password):
    from .inspection import runs
    saved = rt.read(CHECKPOINT)
    latest = runs(1)
    if not saved or not latest or latest[0]["status"] != "RECOVERY_REQUIRED":
        raise click.ClickException("No pending migration checkpoint. Older builds cannot resume automatically.")
    meta = saved["metadata"]
    repo = Path(meta["surface_repo_path"])
    if (meta["installation_id"] != latest[0]["task_id"] or
            meta["installer_version"] != get_surface_version() or meta["installation_mode"] != "restore"):
        raise click.ClickException("Recovery record is stale or belongs to a different version.")
    click.echo(f"Restored deployment: {repo} (v{meta['installer_version']})")
    click.confirm("Recheck migrations and finish installation using this database?", abort=True)
    payload = ""
    if saved["admin"]:
        account = dict(username=click.prompt("New administrator username"),
                       email=click.prompt("New administrator email"),
                       password=click.prompt("New administrator password", hide_input=True, confirmation_prompt=True))
        if not all(v.strip() and "\n" not in v and "\r" not in v for v in account.values()):
            raise click.ClickException("Administrator fields must be nonempty single lines.")
        payload = base64.b64encode(json.dumps(account).encode()).decode()
    try:
        if identity(repo, password) != saved["identity"]:
            raise ValueError()
    except (ValueError, OSError, KeyError, IndexError):
        raise click.ClickException("Cannot confirm the original deployment, services and database. Nothing resumed.")
    job = root / "deployment"
    project = job / "project"
    rt.write(project/"resume.yml", resume_play((project/"install_surface.yml").read_text()))
    task = str(uuid.uuid4())
    rt.write(root/"run", task)
    rt.save(root/"pending.json", dict(meta, installation_id=task))
    rt.write(job/"env/extravars", yaml.safe_dump(dict(surface_repo_path=str(repo)+"/",
        with_data="yes", create_admin=saved["admin"], admin_payload=payload,
        wizard_app_port=int(meta["application_port"]))))
    return task


def launch(task_id, root, fd):
    """Use the same worker and inherited lock as a submission from the wizard."""
    import os
    import sys
    import django
    sys.path.insert(0, str(rt.PACKAGE / "wx_config"))
    os.environ["DJANGO_SETTINGS_MODULE"] = "wx_config.settings"
    django.setup()
    from surface_app.models import AnsibleRun
    from surface_app import tasks

    port = int(rt.read(root / "pending.json")["application_port"])
    run = AnsibleRun.objects.create(task_id=task_id, port=port)
    try:
        tasks.launch(run, str(root / "deployment"), "resume.yml", fd)
    except OSError:
        run.delete()
        raise
