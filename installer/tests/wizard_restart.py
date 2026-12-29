"""Exercise the real local wizard in an isolated HOME. No deployment or sudo."""
import errno
import http.cookiejar
import os
from pathlib import Path
import signal
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from unittest.mock import patch

with tempfile.TemporaryDirectory() as tmp:
    os.environ["HOME"] = tmp
    from surface_cdms import runtime, wizard, install
    from click.testing import CliRunner
    from surface_cdms.cli import main

    runner = CliRunner()
    def command(*args):
        return runner.invoke(main, list(args))

    # Match the wizard's reuse policy after shutdown. Bind once so a
    # competing listener cannot claim the port between check and use.
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            other.bind(wizard.ADDRESS)
            other.listen()
        except OSError as exc:
            if exc.errno != errno.EADDRINUSE:
                raise
            raise SystemExit(
                "Test requires free port 52376. Let any installation finish "
                "before closing the idle wizard and retrying."
            ) from None
        result = command("stop-wizard")
        assert result.exit_code and "unverified" in result.output, (result.output, result.exception)
        assert not wizard.available()
    print("Unrelated listener protected")
    runtime.initialize()
    cwd = install.WEBAPP_PROJECT_PATH
    for cmd in ("migrate", "collectstatic"):
        subprocess.run([sys.executable,"manage.py",cmd,"--noinput","--verbosity","0"], cwd=cwd, check=True)
    old = runtime.new_session("dummy")
    children = []
    cookies = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(cookies))
    spawn = subprocess.Popen

    def capture(*a, **kw):
        child = spawn(*a, **kw)
        if "runserver" in a[0]:
            children.append(child)
        return child

    try:
        legacy = Path(tmp) / "previous/surface_cdms/wx_config"
        shutil.copytree(cwd, legacy)
        first = capture([sys.executable,"manage.py","runserver","127.0.0.1:52376","--noreload"],
                        cwd=legacy, start_new_session=True, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if not wizard.available():
                break
            time.sleep(.05)
        assert first.poll() is None and not wizard.available()
        shutil.rmtree(legacy)
        print("Replaced directory:", Path(f"/proc/{first.pid}/cwd").readlink())
        result = command("stop-wizard", "--check")
        assert result.exit_code == 0 and first.poll() is None and old.exists(), result.output
        result = command("stop-wizard")
        assert result.exit_code == 0, (result.output, result.exception)
        assert first.wait(timeout=2) == -signal.SIGTERM and not old.exists()
        print("Replaced source tree: idle wizard stopped")
        shutil.copytree(cwd, legacy)
        env = os.environ.copy()
        env.pop("SURFACE_WIZARD_ID", None)
        unknown = capture([sys.executable,"manage.py","runserver","127.0.0.1:52376","--noreload"],
                          env=env, cwd=legacy, start_new_session=True, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if not wizard.available():
                break
            time.sleep(.05)
        shutil.rmtree(legacy)
        result = command("stop-wizard")
        assert result.exit_code and "no Phase 2 session marker" in result.output and unknown.poll() is None, result.output
        # Reproduce an in-place Phase 1 -> Phase 2 source replacement.
        shutil.copytree(cwd, legacy)
        with patch.object(runtime, "PACKAGE", legacy.parent):
            result = command("stop-wizard", "--check")
            assert result.exit_code == 0 and "legacy wizard" in result.output and unknown.poll() is None, result.output
            with runtime.installation_lock():
                assert command("stop-wizard").exit_code != 0 and unknown.poll() is None
            result = command("stop-wizard")
            assert result.exit_code == 0 and unknown.wait(timeout=4) == -signal.SIGTERM, result.output
        print("Legacy wizard without marker: check, lock protection and stop passed")
        print("Unmarked Django lookalike protected")
        relocated = Path(tmp) / "src/surface_cdms/wx_config"
        shutil.copytree(cwd, relocated)
        stale = capture([sys.executable,"manage.py","runserver","127.0.0.1:52376","--noreload"],
                        env=env, cwd=relocated, start_new_session=True, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if not wizard.available():
                break
            time.sleep(.05)
        shutil.rmtree(relocated)
        pid = str(stale.pid)
        assert command("stop-wizard").exit_code != 0
        assert command("stop-wizard", "--pid", str(os.getpid())).exit_code != 0
        with runtime.installation_lock():
            assert command("stop-wizard", "--pid", pid).exit_code != 0
        result = command("stop-wizard", "--pid", pid, "--check")
        assert result.exit_code == 0 and stale.poll() is None, result.output
        result = command("stop-wizard", "--pid", pid)
        assert result.exit_code == 0 and stale.wait(timeout=3) == -signal.SIGTERM, result.output
        assert wizard.available()
        print("Relocated, deleted /tmp/.../src wizard without marker: PID recovery passed")
        old = runtime.new_session("dummy")
        first = capture([sys.executable,"manage.py","runserver","127.0.0.1:52376","--noreload"],
                        cwd=cwd, start_new_session=True, stderr=subprocess.DEVNULL)
        for _ in range(100):
            if not wizard.available():
                break
            time.sleep(.05)
        assert first.poll() is None and not wizard.available()
        assert not install.wx_configuration("dummy")
        with runtime.installation_lock():
            assert command("stop-wizard").exit_code != 0
            assert not install.wx_configuration("dummy", restart_wizard=True)
        assert first.poll() is None and old.exists()
        print("Active lock and default startup protected")
        with patch("surface_cdms.preflight.supported", return_value=True), patch.object(install, "get_packaged_surface_artifact_path", return_value="test"), \
             patch.object(install.ansible_runner, "run") as bootstrap, \
             patch("click.launch"), patch("subprocess.Popen",side_effect=capture), \
             patch("surface_cdms.cli.validate_sudo_password",return_value=True):
            bootstrap.return_value.status = "successful"
            result = command("install","--override","--sudo-password","dummy")
            assert result.exit_code == 0, (result.output, result.exception)
        assert first.wait(timeout=2) == -signal.SIGTERM and not old.exists()
        print("Override replaced idle wizard and removed old session")
        normal = children[-1]
        assert b"SURFACE_WIZARD_DEV=1" not in Path(f"/proc/{normal.pid}/environ").read_bytes()
        with patch("surface_cdms.preflight.supported", return_value=True), patch.object(install, "get_packaged_surface_artifact_path", return_value="test"), \
             patch.object(install.ansible_runner, "run") as bootstrap, \
             patch("click.launch"), patch("subprocess.Popen",side_effect=capture), \
             patch("surface_cdms.cli.validate_sudo_password",return_value=True):
            bootstrap.return_value.status = "successful"
            result = command("install","--dev","--override","--sudo-password","dummy")
            assert result.exit_code == 0, (result.output, result.exception)
        assert normal.wait(timeout=2) == -signal.SIGTERM
        assert b"SURFACE_WIZARD_DEV=1" in Path(f"/proc/{children[-1].pid}/environ").read_bytes()
        assert command("stop-wizard","--check").exit_code == 0
        print("Development override and listener verification passed")
        with opener.open(wizard.URL,timeout=3) as page:
            page.read()
        token = next(c.value for c in cookies if c.name == "csrftoken")
        req = urllib.request.Request(wizard.URL+"shutdown/", data=b"", headers={"X-CSRFToken":token})
        with opener.open(req, timeout=3) as response:
            assert b"installer closed" in response.read()
        children[-1].wait(timeout=4)
        assert wizard.available() and not runtime.session().exists()
        assert command("stop-wizard").exit_code == 0
        print("Exit released port and cleaned up. Repeated stop is safe.")
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
                child.wait(timeout=5)
