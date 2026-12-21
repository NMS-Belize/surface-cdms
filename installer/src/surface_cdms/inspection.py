"""Read-only command-line checks. Never start Django or recover a run here."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tarfile

import click

from . import runtime as rt
from .version import get_surface_version


def runs(limit):
    if not rt.DATABASE.is_file() or not rt.DATABASE.stat().st_size:
        return []
    with closing(sqlite3.connect(rt.DATABASE.as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='surface_app_ansiblerun'").fetchone():
            return []
        # Exclude arbitrary output, event bodies, form values and credentials.
        rows = db.execute("""
            SELECT task_id, status, started_at, finished_at, current_task, port
            FROM surface_app_ansiblerun ORDER BY id DESC LIMIT ?
        """, (limit,))
        return [dict(row) for row in rows]


def display(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def report(limit, as_json, *, overview=False):
    try:
        rows = runs(limit)
        result = {"runs": rows}
        if overview:
            meta = rt.read(rt.META)
            if not isinstance(meta, dict):
                raise ValueError
            result.update(installer_version=get_surface_version(),
                          deployment=meta.get("install_status", "not installed"),
                          application_version=meta.get("surface_cdms_version"),
                          port=meta.get("application_port"))
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise click.ClickException("Cannot read installer records. Check file access and wizard migrations.") from exc
    if as_json:
        click.echo(json.dumps(result))
        return
    if overview:
        click.echo("Recorded deployment  " + display(result["deployment"]))
        if result["application_version"]:
            click.echo("Application version  " + display(result["application_version"]))
        if result["port"]:
            click.echo("Application port     " + display(result["port"]))
    if not rows:
        click.echo("No installation runs recorded.")
        return
    click.echo("Started (UTC)        Recorded status   Installation ID")
    for row in rows:
        click.echo(f'{display(row["started_at"])[:19]}  {display(row["status"]):17} {display(row["task_id"])}')
        if row["current_task"] and row["status"] != "SUCCESS":
            click.echo("  Last task  " + display(row["current_task"]))


def verify():
    from .preflight import artifact
    from .install import get_packaged_surface_artifact_path
    from .wx_config.surface_app import countries
    archive = get_packaged_surface_artifact_path()
    if list(archive.parent.glob("surface-app-v*.tar.gz")) != [archive]:
        raise ValueError("Expected one application archive")
    artifact(archive)
    for relative in (
        "wx_playbook/project/wx_configuration.yml",
        "wx_config/manage.py",
        "wx_config/ansible/surface_app/project/install_surface.yml",
        "wx_config/ansible/surface_app/project/restore_gate.py",
        "wx_config/ansible/surface_app/env/production.env.template",
        "wx_config/templates/surface_app/configuration.html",
        "wx_config/templates/surface_app/config_complete.html",
        "wx_config/templates/base.html",
        "wx_config/templates/surface_app/picker.html",
        "wx_config/static/surface_app/js/restore.js",
        "wx_config/static/surface_app/js/languages.js",
        "wx_config/static/surface_app/js/progress.js",
        "wx_config/static/surface_app/js/setup.js",
        "wx_config/static/surface_app/css/installer.css",
        "wx_config/static/surface_app/vendor/ui/vue.min.js",
        "wx_config/static/surface_app/vendor/ui/vuetify.min.js",
        "wx_config/static/surface_app/vendor/ui/icons.woff",
        "wx_config/static/surface_app/vendor/maps/world.geojson",
    ):
        path = rt.PACKAGE / relative
        if not path.is_file() or path.is_symlink() or not path.stat().st_size:
            raise ValueError("Missing or invalid installer file " + relative)
    profiles = countries.profiles()
    if not profiles:
        raise ValueError("Missing country profiles")
    for code in profiles:
        countries.package(code)
    return {"version": get_surface_version(), "archive": archive.name, "countries": len(profiles),
            "sha256": (archive.parent / "SHA256SUMS").read_text().split()[0]}


def check(as_json):
    try:
        result = verify()
    except (ValueError, OSError, KeyError, TypeError, AttributeError, EOFError, tarfile.TarError) as exc:
        raise click.ClickException(f"Package verification failed. {exc}") from exc
    if as_json:
        click.echo(json.dumps(result))
    else:
        click.echo(f"Verified {result['archive']} and {result['countries']} country packages.")
        click.echo("SHA-256  " + result["sha256"])
