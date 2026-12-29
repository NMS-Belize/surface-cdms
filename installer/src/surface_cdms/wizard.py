"""Manage only the current user's idle SURFACE wizard on Ubuntu."""
import errno
import re
import os
from pathlib import Path
import select
import signal
import socket
import sys

import click

from . import runtime

ADDRESS = ("127.0.0.1", 52376)
URL = "http://127.0.0.1:52376/"


def available():
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(ADDRESS)
            probe.listen(1)
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                return False
            raise
    return True


def listener_inode():
    # /proc/net/tcp uses little-endian IPv4 on supported Ubuntu amd64 hosts.
    rows = Path("/proc/net/tcp").read_text().splitlines()[1:]
    matches = [r[9] for r in map(str.split, rows)
               if r[1] == f"0100007F:{ADDRESS[1]:04X}" and r[3] == "0A"
               and int(r[7]) == os.getuid()]
    return matches[0] if len(matches) == 1 else None


def owns_socket(proc, inode):
    for fd in (proc / "fd").iterdir():
        try:
            if os.readlink(fd) == f"socket:[{inode}]":
                return True
        except FileNotFoundError:
            continue
    return False


def check_identity(proc, target_pid=None):
    args = (proc / "cmdline").read_bytes().rstrip(b"\0").split(b"\0")
    if args[1:] != [b"manage.py", b"runserver", b"127.0.0.1:52376", b"--noreload"]:
        return "command differs from the local wizard"
    if not (proc / "exe").readlink().name.startswith("python"):
        return "unexpected executable"
    cwd = (proc / "cwd").readlink()
    original = Path(str(cwd).removesuffix(" (deleted)"))
    if target_pid is not None:
        # Explicit recovery of an old wizard from a moved or removed source tree.
        # The exact venv invocation and socket holder must still match.
        if int(proc.name) != target_pid or Path(os.fsdecode(args[0])) != Path(sys.executable):
            return "requested PID or virtual environment differs"
        if original.parts[-3:] == ("src", "surface_cdms", "wx_config"):
            click.echo(f"PID {target_pid} matches the wizard command and interpreter. Source: {original}")
            return None
    if original.parts[-2:] == ("surface_cdms", "wx_config"):
        if cwd == original and (cwd / "surface_app/tasks.py").is_file() and (cwd / "wx_config/urls.py").is_file():
            return None
        # Phase 2 sets this UUID before spawning Django. Only inspect the
        # verified user's listener. Never display or save environment values.
        if re.search(rb"(?:^|\0)SURFACE_WIZARD_ID=[a-f0-9]{32}\0", (proc / "environ").read_bytes()):
            return None
        # Phase 1 has no wizard UUID. Its detached process can outlive an
        # in-place replacement of the original package. Verify the old path
        # and interpreter independently of the now-missing directory contents.
        expected = runtime.PACKAGE / "wx_config"
        python = Path(os.fsdecode(args[0]))
        if (original == expected and python == Path(sys.executable)
                and (proc / "exe").samefile(sys.executable)
                and os.getsid(int(proc.name)) == int(proc.name)
                and (expected / "manage.py").is_file()
                and (expected / "surface_app/tasks.py").is_file()
                and (expected / "wx_config/urls.py").is_file()):
            click.echo("Verified legacy wizard using the original project path and Python interpreter.")
            return None
        return (f"no Phase 2 session marker and legacy identity did not match. "
                f"Original directory: {original}. Expected: {expected}. "
                f"Interpreter: {python}. Expected: {sys.executable}")
    return "unexpected working directory"


def stop_locked(check=False, target_pid=None):
    """Caller holds the installation lock until the listener exits."""
    if available():
        return False
    inode = listener_inode()
    reason = "no unique loopback listener owned by this user"
    if inode:
        reason = "could not confirm socket ownership via /proc"
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                if proc.stat().st_uid != os.getuid() or not owns_socket(proc, inode):
                    continue
            except OSError:
                continue
            pid = int(proc.name)
            if target_pid is not None and pid != target_pid:
                reason = f"requested PID {target_pid} differs from listener PID {pid}"
                break
            try:
                handle = os.pidfd_open(pid)
            except (OSError, AttributeError):
                reason = f"PID {pid} could not be pinned with pidfd_open"
                break
            try:
                try:
                    failure = check_identity(proc, target_pid)
                    if failure:
                        reason = f"PID {pid}: {failure}"
                        break
                    if (proc.stat().st_uid != os.getuid() or listener_inode() != inode
                            or not owns_socket(proc, inode)):
                        reason = "listener changed during verification"
                        break
                except OSError as exc:
                    reason = f"PID {pid}: cannot verify process ({exc.strerror})"
                    break
                if check:
                    click.echo(f"Verified idle SURFACE wizard (PID {pid}). No changes made.")
                    return True
                # A pidfd pins the process identity even if the PID is reused.
                signal.pidfd_send_signal(handle, signal.SIGTERM)
                poller = select.poll()
                poller.register(handle, select.POLLIN)
                if not poller.poll(5000):
                    raise click.ClickException("Wizard did not exit within five seconds. No forced kill attempted.")
                if not available():
                    raise click.ClickException("Port 52376 is still occupied. No other process was stopped.")
                click.echo(f"Stopped SURFACE wizard (PID {pid}).")
                return True
            finally:
                os.close(handle)
    raise click.ClickException(
        "Port 52376 is occupied by an unverified listener. Nothing was stopped. "
        f"Reason: {reason}. "
        "Inspect it with lsof -nP -iTCP:52376 -sTCP:LISTEN."
    )


def stop(check=False, target_pid=None):
    try:
        with runtime.installation_lock():
            if not stop_locked(check, target_pid):
                click.echo("No wizard is listening on port 52376.")
            if not check and target_pid is None:
                runtime.sweep()
    except BlockingIOError:
        raise click.ClickException(f"Installation or startup in progress. View {URL}")
    except OSError as exc:
        raise click.ClickException(f"Unable to stop the wizard safely ({exc.strerror}).")
