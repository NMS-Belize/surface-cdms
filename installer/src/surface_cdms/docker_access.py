"""Local Docker access. Only grant membership after an explicit reviewed opt-in."""
import grp
import os
import pwd
import socket
import subprocess

import click


def account():
    return pwd.getpwuid(os.geteuid()).pw_name


def grant(password):
    from .previous import privileged

    if os.geteuid() == 0:
        return "root"
    user = account()
    group = grp.getgrnam("docker")
    if group.gr_gid in os.getgroups() or group.gr_gid == os.getegid():
        return "active"
    if user not in group.gr_mem:
        privileged(password, ["/usr/sbin/usermod", "-aG", "docker", "--", user])
    return "login"


def compose_password(explicit, validate):
    # Check access before issuing a command. Never replay a failed operation
    # with sudo or silently redirect a custom Docker context to a local daemon.
    if explicit is None:
        if os.getenv("DOCKER_HOST") or os.getenv("DOCKER_CONTEXT"):
            return None
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(2)
                client.connect("/var/run/docker.sock")
        except PermissionError:
            # A saved context can select a different daemon even without
            # DOCKER_CONTEXT. Elevating would use root's configuration.
            try:
                context = subprocess.run(
                    ["docker", "context", "show"], capture_output=True,
                    text=True, timeout=5, check=True,
                )
            except (OSError, subprocess.SubprocessError):
                return None
            if context.stdout.strip() != "default":
                return None
            explicit = click.prompt("[sudo] Docker access requires elevation. Password", hide_input=True)
        except OSError:
            # Let Docker explain daemon, socket and context errors.
            return None
        else:
            return None
    if not explicit or not validate(explicit):
        raise click.ClickException("Invalid sudo password.")
    return explicit
