"""Run an isolated real development wizard on a temporary loopback port."""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

with tempfile.TemporaryDirectory() as directory:
    os.environ["HOME"] = directory
    from surface_cdms import runtime
    runtime.initialize()
    home = Path(directory)
    src = home / "surface_cdms"
    shutil.copytree(runtime.PACKAGE, src)
    cwd = src / "wx_config"
    env = dict(os.environ, PYTHONPATH=str(home))
    def manage(*args):
        subprocess.run([sys.executable, "manage.py", *args], cwd=cwd, env=env, check=True)
    manage("migrate", "--verbosity", "0")
    css = cwd / "static/probe.css"
    css.write_text("old")
    manage("collectstatic", "--verbosity", "0", "--noinput")
    css.write_text("first")
    session = runtime.new_session("dummy")
    env.update(SURFACE_WIZARD_DEV="1", SURFACE_WIZARD_ID=session.name,
               SURFACE_WIZARD_DEADLINE=str(time.monotonic()+90))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = "127.0.0.1:%d" % sock.getsockname()[1]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def read(path):
        with opener.open("http://"+address+path, timeout=2) as response:
            return response.read()
    server = subprocess.Popen([sys.executable,"manage.py","runserver",address,"--noreload"],
                              cwd=cwd,env=env,stdout=subprocess.DEVNULL)
    try:
        for _ in range(100):
            assert server.poll() is None
            try:
                read("/")
                break
            except OSError:
                time.sleep(.1)
        assert read("/static/probe.css")==b"first"
        css.write_text("second")
        assert read("/static/probe.css")==b"second"
        template = cwd / "templates/config_app/index.html"
        template.write_text("edited-template")
        assert b"edited-template" in read("/")
        marker = home / "restart"
        with runtime.installation_lock():
            with (cwd / "wx_config/settings.py").open("a") as f:
                f.write("\nPath(%r).touch()\n" % str(marker))
            time.sleep(2)
            assert not marker.exists()
        for _ in range(100):
            if marker.exists():
                try:
                    if b"edited-template" in read("/"):
                        break
                except OSError:
                    pass
            time.sleep(.1)
        else:
            raise AssertionError("Python reload failed")
        assert server.poll() is None and session.exists()
        print("Live static files, templates, locked reload and same-process restart passed")
    finally:
        server.terminate()
        server.wait(timeout=5)
