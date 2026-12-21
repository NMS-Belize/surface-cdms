"""Private per-user state and one disposable workspace per wizard session."""
import fcntl
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
import logging
from pathlib import Path

ROOT = Path.home() / ".surface-cdms"
RUNTIME = ROOT / "runtime"
DATABASE = ROOT / "database" / "installer.sqlite3"
LOGS = ROOT / "logs"
DETAILS = LOGS / "installations"
META = ROOT / "install.json"
DRAFT = ROOT / "retry.json"
PACKAGE = Path(__file__).resolve().parent


def private_dir(path):
    path.mkdir(mode=0o700, exist_ok=True)
    if path.is_symlink() or path.stat().st_uid != os.getuid():
        raise PermissionError("Unsafe installer directory")
    path.chmod(0o700)


def initialize():
    for d in (ROOT, RUNTIME, DATABASE.parent, LOGS, DETAILS):
        private_dir(d)
    for p in (ROOT / "installation.lock", DATABASE, LOGS / "installer.log"):
        fd = os.open(p, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        os.close(fd)
        p.chmod(0o600)
    if META.is_file() and not META.is_symlink():
        META.chmod(0o600)


def write(path, text):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as tmp:
        tmp.write(text)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def save(path, data):
    write(path, json.dumps(data, indent=2) + "\n")


def read(path):
    if path.exists():
        return json.loads(path.read_text())
    return {}


@contextmanager
def installation_lock():
    initialize()
    with (ROOT / "installation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield lock.fileno()


def session():
    key = os.environ.get("SURFACE_WIZARD_ID", "")
    if not re.fullmatch("[a-f0-9]{32}", key):
        raise RuntimeError("Start the wizard with surface install")
    return RUNTIME / key


def authorized():
    try:
        return (session() / "sudo").is_file() and not (session() / "run").exists()
    except RuntimeError:
        return False


def log(message, task_id=None):
    # Callers supply fixed lifecycle labels, never exception text or form values.
    try:
        stamp = datetime.now(timezone.utc).isoformat()
        line = f"{stamp} {task_id or '-'} {message}"
        handler = RotatingFileHandler(LOGS / "installer.log", maxBytes=5*1024*1024, backupCount=5)
        try:
            handler.emit(logging.LogRecord("installer", logging.INFO, "", 0, line, (), None))
            (LOGS / "installer.log").chmod(0o600)
        finally:
            handler.close()
        if task_id and re.fullmatch("[a-f0-9-]{36}", task_id):
            path = DETAILS / (task_id + ".log")
            with path.open("a") as out:
                path.chmod(0o600)
                print(line, file=out)
    except OSError:
        pass


def workspace(folder, source):
    """Stage only the playbooks and input templates expected by Ansible Runner."""
    private_dir(folder)
    for name in ("project", "inventory", "env"):
        private_dir(folder / name)
    # A tracked template contains defaults only. Real settings belong exclusively
    # to the private session and must never be copied back to the package.
    template = source / "env/production.env.template"
    if template.is_file():
        write(folder / "env/production.env", template.read_text())
    for name in ("inventory/hosts", "env/settings", "env/envvars"):
        if (source / name).exists():
            write(folder / name, (source / name).read_text())
    for p in (source / "project").glob("*"):
        if p.name.startswith("remote") or (p.name != "restore_gate.py" and p.suffix not in (".yml", ".cfg")):
            continue
        content = p.read_text()
        if p.suffix == ".cfg":
            content = re.sub(r"(?m)^(become_password_file|connection_password_file|become_user)=.*$", "", content)
        write(folder / "project" / p.name, content)


def new_session(password):
    os.environ["SURFACE_WIZARD_ID"] = uuid.uuid4().hex
    return stage_session(password)


def stage_session(password):
    """Rebuild a retired wizard workspace under the installation lock."""
    root = session()
    private_dir(root)
    try:
        write(root / "sudo", password)
        workspace(root / "bootstrap", PACKAGE / "wx_playbook")
        workspace(root / "deployment", PACKAGE / "wx_config/ansible/surface_app")
    except BaseException:
        discard(root)
        raise
    log("Session created")
    return root


def discard(root):
    if root.parent != RUNTIME or not re.fullmatch("[a-f0-9]{32}", root.name) or root.is_symlink():
        raise ValueError("Refusing cleanup outside installer session")
    if root.is_dir():
        (root / "sudo").unlink(missing_ok=True)
        shutil.rmtree(root)
        log("Session removed")


def expire():
    for p in DETAILS.glob("*.log"):
        if p.stat().st_mtime < time.time() - 30*86400:
            p.unlink()


def invalidate(root):
    marker = root / "replacement-started"
    if marker.exists() and META.exists():
        current = read(META)
        pending = read(root / "pending.json")
        if (pending.get("installation_id") != current.get("installation_id")
                and current.get("surface_repo_path", "").rstrip("/") == pending.get("surface_repo_path", "").rstrip("/")):
            current["install_status"] = "unavailable"
            save(META, current)


def sweep():
    """Remove expired workspaces only after the caller has excluded a live wizard."""
    # Only called under the exclusive lock with no previous wizard listening.
    for p in RUNTIME.iterdir():
        if re.fullmatch("[a-f0-9]{32}", p.name) and p.is_dir() and not p.is_symlink():
            try:
                invalidate(p)
            finally:
                discard(p)
    expire()
