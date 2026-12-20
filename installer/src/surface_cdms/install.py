"""SURFACE CDMS install/configuration logic."""
import os
import sys
import subprocess
from surface_cdms import wizard
import time
import urllib.request
from surface_cdms.runtime import installation_lock
from pathlib import Path

from surface_cdms import runtime
import yaml
import ansible_runner
import click

from surface_cdms.version import get_surface_version, normalize_surface_version


# Package directory:
# installer/src/surface_cdms/
PACKAGE_DIR = Path(__file__).resolve().parent

WEBAPP_PROJECT_PATH = PACKAGE_DIR / "wx_config"
ARTIFACTS_DIR = PACKAGE_DIR / "artifacts"


def wx_configuration(sudo_password, restart_wizard=False, dev=False, resume=False):
    """Hold the lock during bootstrap. The Django wizard hands deployment to a separate worker."""
    try:
        with installation_lock() as fd:
            if restart_wizard:
                wizard.stop_locked()
            elif not wizard.available():
                click.echo("Port 52376 is occupied. Inspect the listener with "
                           "lsof -nP -iTCP:52376 -sTCP:LISTEN. To replace an idle "
                           "SURFACE wizard, run surface install --restart-wizard.", err=True)
                return False
            ensure_current_python_bin_on_path()
            runtime.sweep()
            root = runtime.new_session(sudo_password)
            server = None
            ready = False
            try:
                bootstrap = root / "bootstrap"
                runtime.write(bootstrap / "env/extravars", yaml.safe_dump({
                    "django_webapp_path": str(WEBAPP_PROJECT_PATH),
                    "surface_python_executable": sys.executable,
                }))
                runtime.write(root / "deployment/env/extravars", yaml.safe_dump({
                    "surface_artifact_path": str(get_packaged_surface_artifact_path()),
                    "surface_artifact_version": get_surface_version(),
                }))
                result = ansible_runner.run(
                    private_data_dir=str(bootstrap), playbook="wx_configuration.yml",
                    envvars={"ANSIBLE_BECOME_PASSWORD_FILE": str(root / "sudo")},
                )
                if result.status != "successful":
                    click.echo("Wizard preparation failed.", err=True)
                    return False
                subprocess.run([sys.executable, "manage.py", "prepare_history"],
                               cwd=WEBAPP_PROJECT_PATH, check=True)
                if resume:
                    from . import recovery
                    task_id = recovery.prepare(root, sudo_password)
                url = "http://127.0.0.1:52376/"
                # Only the HTTP process needs live assets. Bootstrap and the
                # deployment playbooks continue to use their regular settings.
                environment = os.environ.copy()
                environment.pop("SURFACE_WIZARD_DEV", None)
                environment.pop("SURFACE_WIZARD_DEADLINE", None)
                if dev:
                    environment["SURFACE_WIZARD_DEV"] = "1"
                    environment["SURFACE_WIZARD_DEADLINE"] = str(time.monotonic() + 3600)
                    click.echo("Development wizard enabled. Refresh the browser after editing.")
                server = subprocess.Popen(
                    [sys.executable, "manage.py", "runserver", "127.0.0.1:52376", "--noreload"],
                    cwd=WEBAPP_PROJECT_PATH, start_new_session=True, env=environment,
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                for _ in range(60):
                    if server.poll() is not None:
                        break
                    try:
                        with urllib.request.urlopen(url, timeout=1):
                            pass
                    except OSError:
                        time.sleep(0.5)
                        continue
                    if resume:
                        recovery.launch(task_id, root, fd)
                        url += f"install-surface/config-complete/{task_id}/"
                    ready = True
                    runtime.log("Wizard ready")
                    click.echo(f"Open {url} to monitor recovery." if resume else f"Open {url} to configure SURFACE.")
                    click.launch(url)
                    return True
                raise RuntimeError("Wizard startup failed")
            finally:
                if not ready:
                    if server and server.poll() is None:
                        server.terminate()
                    runtime.discard(root)
    except (click.ClickException, click.Abort):
        raise
    except BlockingIOError:
        click.echo("Installation or startup in progress. View http://127.0.0.1:52376/", err=True)
    except Exception as exc:
        click.echo(f"Installer startup failed ({type(exc).__name__}).", err=True)
    return False


def ensure_current_python_bin_on_path() -> None:
    """
    Ensure commands installed in the active Python environment are available.

    This is especially important for pipx installs. The `surface` command runs
    from the pipx environment, but subprocesses may not automatically see the
    pipx venv's bin directory.

    Do not use Path.resolve() here because venv/pipx Python executables may be
    symlinks to the system Python. We want the venv/pipx bin directory itself.
    """

    python_bin_dir = Path(sys.executable).parent
    current_path = os.environ.get("PATH", "")

    if str(python_bin_dir) not in current_path.split(os.pathsep):
        os.environ["PATH"] = str(python_bin_dir) + os.pathsep + current_path


# Kept for callers using the original helper.
python_version_to_surface_version = normalize_surface_version


def get_packaged_surface_artifact_path() -> Path:
    """Only deploy an archive matching this installer, even if others exist."""
    path = ARTIFACTS_DIR / f"surface-app-v{get_surface_version()}.tar.gz"
    if not path.is_file():
        raise FileNotFoundError(f"Missing {path.name}. Rebuild the application archive from the repository root.")
    return path
