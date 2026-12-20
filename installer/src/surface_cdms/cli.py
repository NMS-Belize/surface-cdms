"""Console script for SURFACE CDMS."""

import subprocess
import sys

import click

from surface_cdms.doctor import run_doctor
from surface_cdms.info import show_info
from surface_cdms.install import wx_configuration
from surface_cdms.version import get_surface_version

from surface_cdms.manage import (
    restart_services,
    show_containers,
    show_logs,
    start_services,
    stop_services,
    uninstall_surface,
)


def validate_sudo_password(sudo_password: str) -> bool:
    """
    Validate the sudo password before running the installer.

    This prevents the Ansible playbook from starting with an incorrect sudo
    password and hanging later on tasks that require privilege escalation.
    """

    try:
        result = subprocess.run(
            ["sudo", "-S", "-v", "-k"],
            input=f"{sudo_password}\n",
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )

        return result.returncode == 0

    except OSError as exc:
        raise click.ClickException("Cannot run sudo. Check that sudo is installed.") from exc
    except subprocess.TimeoutExpired:
        return False


@click.group()
@click.version_option(version=get_surface_version(), prog_name="SURFACE CDMS")
def main(args=None):
    """SURFACE CDMS installer and management command-line interface."""
    return 0


@main.command()
@click.option("--json", "as_json", is_flag=True, help="Output machine-readable JSON.")
def status(as_json):
    """Show recorded deployment and latest installer run."""
    from .inspection import report
    report(1, as_json, overview=True)


@main.command()
@click.option("--limit", type=click.IntRange(1, 1000), default=10, show_default=True)
@click.option("--json", "as_json", is_flag=True, help="Output machine-readable JSON.")
def history(limit, as_json):
    """List recent installer runs, newest first."""
    from .inspection import report
    report(limit, as_json)


@main.command("verify-package")
@click.option("--json", "as_json", is_flag=True, help="Output machine-readable JSON.")
def verify_package(as_json):
    """Check application checksum, archive layout, wizard files and country assets."""
    from .inspection import check
    check(as_json)


# surface info
@main.command()
def info():
    """Show information about the SURFACE CDMS installer environment."""

    show_info()


# surface doctor
@main.command()
@click.option("--preflight", is_flag=True, help="Check readiness for a local installation.")
@click.option("--parent", type=click.Path(), default="~", help="Parent of the surface directory.")
@click.option("--port", type=click.IntRange(1, 65535), default=8080)
def doctor(preflight, parent, port):
    """Check whether the SURFACE CDMS installer environment looks healthy."""

    if preflight:
        from .preflight import report
        from .install import get_packaged_surface_artifact_path
        try:
            archive = get_packaged_surface_artifact_path()
        except OSError as error:
            raise click.ClickException(str(error))
        rows, plan = report({"surface_repo_path":parent, "surface_port":port}, archive)
        for row in rows:
            click.echo(f"{row['status'].upper():8} {row['name']}: {row['detail']}")
        if not plan:
            raise click.ClickException("Resolve failed checks before installing.")
        return
    passed = run_doctor()

    if not passed:
        raise click.ClickException("SURFACE CDMS doctor checks failed.")
    

# surface up
@main.command()
@click.option(
    "--sudo",
    prompt="[sudo] password",
    prompt_required=False,
    hide_input=True,
    required=False,
    help="Run `surface up` with escalated privileges.",
)
def up(sudo):
    """Start SURFACE Docker services."""

    if sudo is not None and (not sudo or not validate_sudo_password(sudo)):
        raise click.ClickException("Invalid sudo password.")

    raise SystemExit(start_services(sudo))


# surface down
@main.command()
@click.option(
    "--sudo",
    prompt="[sudo] password",
    prompt_required=False,
    hide_input=True,
    required=False,
    help="Run `surface down` with escalated privileges.",
)
def down(sudo):
    """Bring down SURFACE Docker services."""

    if sudo is not None and (not sudo or not validate_sudo_password(sudo)):
        raise click.ClickException("Invalid sudo password.")

    raise SystemExit(stop_services(sudo))


# surface restart
@main.command()
@click.option(
    "--sudo",
    prompt="[sudo] password",
    prompt_required=False,
    hide_input=True,
    required=False,
    help="Run `surface restart` with escalated privileges.",
)
def restart(sudo):
    """Restart SURFACE Docker services."""

    if sudo is not None and (not sudo or not validate_sudo_password(sudo)):
        raise click.ClickException("Invalid sudo password.")

    raise SystemExit(restart_services(sudo))


# surface logs
@main.command()
@click.argument("service", required=False)
@click.option(
    "--sudo",
    prompt="[sudo] password",
    prompt_required=False,
    hide_input=True,
    required=False,
    help="Run `surface logs` with escalated privileges.",
)
@click.option("-f", "--follow", is_flag=True, help="Follow log output.")
@click.option("--tail", type=click.IntRange(min=0), default=None, help="Number of lines to show from the end of logs.")
def logs(service, follow, tail, sudo):
    """Show SURFACE Docker logs."""

    if sudo is not None and (not sudo or not validate_sudo_password(sudo)):
        raise click.ClickException("Invalid sudo password.")

    raise SystemExit(show_logs(service=service, follow=follow, tail=tail, sudo=sudo))


# surface containers
@main.command()
@click.option(
    "--sudo",
    prompt="[sudo] password",
    prompt_required=False,
    hide_input=True,
    required=False,
    help="Run `surface containers` with escalated privileges.",
)
def containers(sudo):
    """Show SURFACE Docker containers."""

    if sudo is not None and (not sudo or not validate_sudo_password(sudo)):
        raise click.ClickException("Invalid sudo password.")

    raise SystemExit(show_containers(sudo))


@main.command("stop-wizard")
@click.option("--check", is_flag=True, help="Verify the listener without stopping it.")
@click.option("--pid", type=click.IntRange(min=2), help="Target only this wizard PID, including a relocated legacy wizard.")
def stop_wizard(check, pid):
    """Close the idle local installer without stopping SURFACE services."""
    from surface_cdms.wizard import stop
    stop(check=check, target_pid=pid)


# surface install
@main.command()
@click.option("--resume", is_flag=True, help="Retry a paused restore without extracting the database again.")
@click.option("--dev", is_flag=True,
              help="Refresh source assets and reload Python in an idle local wizard.")
@click.option("--restart-wizard", "--override", is_flag=True,
              help="Replace this user's idle wizard. Discards unsubmitted settings.")
@click.option(
    "--sudo-password",
    help="Sudo password to install required packages.",
)
def install(sudo_password, restart_wizard, dev, resume):
    """Start the SURFACE CDMS install/configuration process."""
    from .preflight import supported
    if not supported():
        raise click.ClickException("SURFACE requires Ubuntu 22.04 or 24.04 on AMD64.")

    if sudo_password is None:
        sudo_password = click.prompt("[sudo] password", hide_input=True)
    if not sudo_password or not validate_sudo_password(sudo_password):
        click.echo(click.style("Invalid sudo password. Installation cancelled.", fg="red"))
        raise SystemExit(1)

    click.echo(click.style("Starting SURFACE CDMS installer...", fg="green"))

    if not wx_configuration(sudo_password, restart_wizard=restart_wizard, dev=dev, resume=resume):
        raise SystemExit(1)


# surface uninstall
@main.command()
@click.option(
    "--sudo-password",
    prompt="[sudo] password",
    prompt_required=True,
    hide_input=True,
    required=True,
    confirmation_prompt=False,
    help="Sudo password to uninstall SURFACE.",
)
@click.option(
    "--keep-images",
    is_flag=True,
    help="Do not remove Docker images during uninstall.",
)
def uninstall(keep_images, sudo_password):
    """Uninstall SURFACE CDMS from this machine."""

    if not sudo_password or not validate_sudo_password(sudo_password):
        click.echo(click.style("Invalid sudo password. Uninstall cancelled.", fg="red"))
        raise SystemExit(1)

    from surface_cdms.runtime import installation_lock
    try:
        with installation_lock():
            raise SystemExit(uninstall_surface(sudo=sudo_password, remove_images=not keep_images))
    except BlockingIOError:
        raise click.ClickException("An installation is in progress.")


@main.command()
def previous():
    """List retained installations and their disk usage."""
    from .previous import show
    show()


@main.command()
@click.option("--include-protected", is_flag=True, help="Allow recovery copies with extra confirmation.")
def cleanup(include_protected):
    """Review and permanently remove a selected previous installation."""
    from .previous import show
    show(cleanup=True, include_protected=include_protected)


if __name__ == "__main__":
    sys.exit(main())
