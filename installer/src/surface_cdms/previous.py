"""Inventory retained SURFACE trees. Only explicit user requests can remove one."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess

import click

from . import runtime as rt
from .preflight import target_state


def session_tag():
    return hashlib.sha256(rt.session().name.encode()).hexdigest()


def remember(task_id, previous, status, *, source=None):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", task_id):
        raise ValueError("Invalid installation identifier")
    record = rt.ROOT / "previous"
    rt.private_dir(record)
    path = Path(previous)
    rt.save(record / (task_id + ".json"), {
        "path": previous, "status": status,
        "date": datetime.now(timezone.utc).isoformat(),
        "identity": identity(source if source is not None else path),
    })


def identity(path):
    stat = path.lstat()
    return [stat.st_dev, stat.st_ino]


def records():
    # Phase 3 builds before the inventory recorded the path in the run result.
    found = {}
    if rt.DATABASE.exists() and rt.DATABASE.stat().st_size:
        with sqlite3.connect(rt.DATABASE.as_uri() + "?mode=ro", uri=True) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='surface_app_ansiblerun'").fetchone():
                for key, status, date, output in db.execute(
                    "SELECT task_id,status,finished_at,output FROM surface_app_ansiblerun "
                    "WHERE output LIKE '%Previous deployment retained at %'"
                ):
                    path = output.rsplit("Previous deployment retained at ", 1)[1]
                    found[key] = dict(path=path, status=status, date=str(date))
    for file in (rt.ROOT / "previous").glob("*.json"):
        found[file.stem] = rt.read(file)
    return {k: v for k, v in found.items() if not v.get("removed")}


RECOVERY = {"RECOVERY_REQUIRED", "FAILURE", "CANCELLED", "TIMEOUT", "INTERRUPTED"}


def retention(record):
    if record["status"] == "SUCCESS":
        return "Available"
    if record["status"] in RECOVERY:
        return "Released" if record.get("released_by") else "Protected"
    return "Blocked"


def release_previous(metadata, started_at):
    """Called under the installation lock after a successful run is committed."""
    live = Path(metadata["surface_repo_path"])
    if live.name != "surface" or live.resolve(strict=True) != live:
        return
    directory = rt.ROOT / "previous"
    rt.private_dir(directory)
    for key, record in records().items():
        if retention(record) != "Protected" or key == metadata["installation_id"]:
            continue
        if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", key):
            continue
        path = live.parent / (".surface-previous-" + key) / "surface"
        if str(path) != record["path"]:
            continue
        try:
            # Legacy SQLite timestamps are naive UTC. Never infer ordering from mtime.
            saved = datetime.fromisoformat(record["date"])
            if saved.tzinfo is None:
                saved = saved.replace(tzinfo=timezone.utc)
            if saved >= started_at:
                continue
            stamp = verify(path, record)
            rt.save(directory / (key + ".json"), dict(
                record, identity=stamp[2][1:3], released_by=metadata["installation_id"],
                released_at=metadata["installed_at"],
            ))
            rt.log("Recovery copy released for manual cleanup", key)
        except (OSError, ValueError, RuntimeError):
            rt.log("Recovery copy remains protected", key)


def mounted(path):
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        mount = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), line.split()[4])
        if Path(mount).is_relative_to(path):
            return True
    return False


def verify(path, record):
    hold = path.parent
    stat = hold.lstat()
    if (hold.resolve(strict=True) != hold or stat.st_uid != os.getuid()
            or stat.st_mode & 0o077 or path.is_symlink() or mounted(hold)
            or (record.get("identity") and identity(path) != record["identity"])):
        raise ValueError("Changed, linked or mounted installation")
    live = rt.read(rt.META).get("surface_repo_path")
    if live:
        current = Path(live).resolve()
        if current.is_relative_to(hold) or hold.is_relative_to(current):
            raise ValueError("Current installation")
    state = target_state(path)
    if state[0] != "replace":
        raise ValueError("Incomplete installation")
    return [str(path), identity(hold), state]


def size(path):
    # PostgreSQL files may be private to the database account.
    try:
        result = subprocess.run(["/usr/bin/du", "-shx", "--", str(path)],
                                capture_output=True, timeout=15, text=True)
        if not result.returncode:
            return result.stdout.split()[0]
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "Size unavailable"


def inventory(measure=True, *, include_protected=False):
    rows = []
    for key, record in records().items():
        if not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", key):
            continue
        path = Path(record["path"])
        if not path.is_absolute() or path.name != "surface" or path.parent.name != ".surface-previous-" + key:
            continue
        row = dict(key=key, path=str(path), date=record["date"][:19].replace("T", " ") + " UTC",
                   size="Size unavailable", reason="", state=retention(record), stamp=None)
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            row["reason"] = "Cannot inspect this directory"
        try:
            stamp = verify(path, record)
            if measure:
                row["size"] = size(path)
            if row["state"] in ("Available", "Released"):
                row["stamp"] = stamp
            elif row["state"] == "Protected":
                row["reason"] = "Recovery copy from an unsuccessful installation"
                if include_protected:
                    row["stamp"] = stamp
            else:
                row["reason"] = "Unconfirmed installation outcome"
        except (OSError, ValueError, RuntimeError):
            row["state"] = "Blocked"
            row["reason"] = "Directory changed or could not be verified"
        rows.append(row)
    return sorted(rows, key=lambda r: r["date"], reverse=True)


def privileged(password, args):
    if not password or any(c in password for c in "\r\n\x00"):
        raise ValueError("Enter your sudo password.")
    result = subprocess.run(
        ["/usr/bin/sudo", "-k", "-S", "-p", "", "--", *args],
        input=password + "\n", text=True, capture_output=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"},
    )
    if result.returncode:
        raise ValueError("Command failed. Check sudo access, Docker and directory permissions.")
    return result.stdout


def unused(hold, password):
    docker = ["/usr/bin/docker", "--host", "unix:///var/run/docker.sock"]
    ids = privileged(password, [*docker, "ps", "-aq", "--no-trunc"]).split()
    if ids:
        mounts = privileged(password, [*docker, "inspect", "--type", "container",
                                       "--format", "{{json .Mounts}}", *ids])
        for line in mounts.splitlines():
            for item in json.loads(line) or []:
                if item.get("Source"):
                    src = Path(item["Source"]).resolve()
                    if src.is_relative_to(hold) or hold.is_relative_to(src):
                        raise ValueError("A Docker container still references this directory.")


def remove(key, stamp, password, task_id=None, *, protected_confirmed=False):
    with rt.installation_lock():
        if task_id and not current_session(task_id):
            raise ValueError("This installation session has expired.")
        record = records().get(key)
        override = protected_confirmed and task_id is None
        if not stamp or not record or (retention(record) == "Protected" and not override):
            raise ValueError("This copy is protected.")
        row = next((r for r in inventory(False, include_protected=override) if r["key"] == key), None)
        if not row or row["stamp"] != stamp:
            raise ValueError("Selection changed. Refresh the list.")
        path = Path(row["path"])
        hold = path.parent
        unused(hold, password)
        # Pin the parent. Never depend on the working directory chosen by sudo.
        fd = os.open(hold, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            stat = os.fstat(fd)
            if [stat.st_dev, stat.st_ino] != stamp[1] or verify(path, record) != stamp:
                raise ValueError("Directory changed. Refresh the list.")
            pinned = f"/proc/{os.getpid()}/fd/{fd}/surface"
            privileged(password, ["/usr/bin/rm", "-rf", "--one-file-system", "--", pinned])
        finally:
            os.close(fd)
        if os.path.lexists(path):
            raise ValueError("Cleanup incomplete. Inspect the previous directory.")
        if hold.exists() and identity(hold) == stamp[1] and not any(hold.iterdir()):
            hold.rmdir()
        rt.private_dir(rt.ROOT / "previous")
        rt.save(rt.ROOT / "previous" / (key + ".json"), {"removed": True})
        meta = rt.read(rt.META)
        if meta.get("previous_directory") == str(path):
            meta.pop("previous_directory")
            rt.save(rt.META, meta)
        rt.log("Previous installation removed", key)


def current_session(task_id):
    meta = rt.read(rt.META)
    return (meta.get("installation_id") == task_id and meta.get("install_status") == "installed"
            and meta.get("cleanup_session") == session_tag())


def show(cleanup=False, *, include_protected=False):
    try:
        rows = inventory(include_protected=include_protected)
        if not rows:
            click.echo("No previous SURFACE installations found.")
            return
        click.echo("Previous installations are kept indefinitely until you remove them.")
        for n, row in enumerate(rows, 1):
            click.echo(f"{n}. {row['date']} · {row['size']} · {row['state']}")
            if row["reason"]:
                click.echo("   " + row["reason"])
            click.echo("   " + row["path"])
        if not include_protected and any(row["state"] == "Protected" for row in rows):
            click.echo("A successful retry at the same path releases recovery copies. "
                       "To review an exception, run surface cleanup --include-protected.")
        if not cleanup:
            click.echo("Use surface cleanup to remove a previous installation.")
            return
        if not any(row["stamp"] for row in rows):
            return
        n = click.prompt("Choose one number to remove, or 0 to keep all", default=0,
                         type=click.IntRange(0, len(rows)))
        if not n:
            return
        row = rows[n-1]
        if not row["stamp"]:
            raise click.ClickException(row["reason"])
        click.echo("Permanently delete all files, database data and credentials in " + row["path"])
        protected = row["state"] == "Protected"
        if protected:
            click.echo("WARNING! The replacement failed. This may be your only recoverable copy. "
                       "Verify a separate backup before continuing.")
            if click.prompt("Type DELETE RECOVERY COPY to proceed", default="Cancel") != "DELETE RECOVERY COPY":
                click.echo("Nothing removed.")
                return
        if click.prompt("Type REMOVE to confirm", default="Cancel") != "REMOVE":
            click.echo("Nothing removed.")
            return
        remove(row["key"], row["stamp"], click.prompt("Sudo password", hide_input=True),
               protected_confirmed=protected)
        click.echo("Selected previous installation removed.")
    except BlockingIOError:
        raise click.ClickException("Installation or cleanup already in progress.")
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        raise click.ClickException(str(error))
