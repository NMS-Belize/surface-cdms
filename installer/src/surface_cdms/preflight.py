"""Read-only installer checks shared by the CLI, wizard and deployment guard."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys
import tarfile
import time

from . import runtime as rt

GIB = 1024 ** 3
RELEASES = ("22.04", "24.04")


def host():
    try:
        info = platform.freedesktop_os_release()
    except OSError:
        info = {}
    return info.get("ID", "unknown"), info.get("VERSION_ID", ""), platform.machine()


def supported():
    name, release, arch = host()
    return name == "ubuntu" and release in RELEASES and arch in ("x86_64", "amd64")


def fingerprint(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]


def artifact(path):
    from .install import get_packaged_surface_artifact_path
    expected = get_packaged_surface_artifact_path()
    if path != expected or path.is_symlink():
        raise ValueError("Unexpected application package")
    checksum, name = (path.parent / "SHA256SUMS").read_text().strip().split()
    if name != path.name or hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        raise ValueError("Package checksum mismatch")
    with tarfile.open(path, "r:gz") as archive:
        members = archive.getmembers()
        for item in members:
            parts = Path(item.name).parts
            if not parts or parts[0] != "surface" or ".." in parts or not (item.isdir() or item.isfile()):
                raise ValueError("Invalid application archive")
        files = {item.name for item in members if item.isfile()}
        required = {"surface/docker-compose.yml", "surface/api/manage.py", "surface/api/startup.sh",
                    "surface/api/load_initial_data.sh", "surface/api/deploy_workflow_migrations.sh"}
        if not required <= files:
            raise ValueError("Incomplete application archive")
        return sum(item.size for item in members)


def target_state(target):
    """Never infer ownership from the folder name alone."""
    if target.name != "surface" or target.parent == Path("/") or target.is_symlink():
        raise ValueError("Unsafe or linked destination")
    if any(target.is_relative_to(p) or p.is_relative_to(target) for p in (rt.ROOT, rt.PACKAGE)):
        raise ValueError("Destination overlaps installer files")
    for ancestor in target.parents:
        if (ancestor / "docker-compose.yml").is_file() and (ancestor / "api/manage.py").is_file():
            raise ValueError("Select the parent of the installation, not a folder inside it.")
    if not target.exists():
        return ["fresh"]
    if not target.is_dir() or target.is_mount():
        raise ValueError("Target is a file or mount point")
    if not any(target.iterdir()):
        return ["empty", *fingerprint(target)]
    for folder in ("data", "data/postgresql", "data/backup", "api"):
        path = target / folder
        if path.is_symlink() or path.is_mount():
            raise ValueError("Linked or mounted deployment data requires manual review.")
    required = ["docker-compose.yml", "api/manage.py", "api/startup.sh", "api/production.env", ".env"]
    for name in required:
        file = target / name
        if not file.is_file() or file.resolve() != file:
            raise ValueError("Unrecognised or incomplete surface folder. Choose another parent folder.")
    compose = (target / "docker-compose.yml").read_bytes()
    if not all(name in compose for name in (b"surface-database", b"surface-api", b"surface-nginx")):
        raise ValueError("Unrecognised Compose project")
    return ["replace", *fingerprint(target), hashlib.sha256(compose).hexdigest()]


def check_previous(target):
    metadata = rt.read(rt.META)
    previous = metadata.get("surface_repo_path")
    if previous and Path(previous).resolve() != target and Path(previous).exists():
        raise ValueError("Existing deployment at " + str(previous) + ". Select its parent folder.")
    return metadata.get("surface_cdms_version", "unknown")


def port_free(port):
    with socket.socket() as sock:
        try:
            sock.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def docker(target, replacing, password=None):
    """Read only Compose labels and published ports. Never collect container environments."""
    binary = shutil.which("docker")
    if not binary and Path("/usr/bin/docker").is_file():
        binary = "/usr/bin/docker"
    if not binary:
        if replacing:
            raise ValueError("Docker missing. Restore access before replacing this deployment.")
        return False, set()
    cli = ["/usr/bin/docker"] if Path("/usr/bin/docker").exists() else [binary]
    if password and cli[0] == "/usr/bin/docker":
        cli = ["/usr/bin/sudo", "-S", "-k", "-p", "", "--", *cli]
    else:
        password = None

    def query(args):
        result = subprocess.run(cli + ["--host", "unix:///var/run/docker.sock", *args],
                                timeout=10, capture_output=True, text=True,
                                input=password + "\n" if password else "",
                                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        if result.returncode:
            raise ValueError("Check Docker daemon access and the Compose v2 plugin.")
        return result.stdout.strip()

    version = query(["compose", "version", "--short"])
    if tuple(int(v) for v in version.lstrip("v").split(".")[:2]) < (2, 18):
        raise ValueError("Update Docker Compose to 2.18 or newer")
    fmt = '{{.Names}}|{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.project.working_dir"}}|{{.Ports}}'
    ports = set()
    for line in query(["ps", "-a", "--format", fmt]).splitlines():
        name, project, directory, published = line.split("|", 3)
        if project == "surface" or name.startswith("surface-"):
            if not replacing or project != "surface" or directory.rstrip("/") != str(target):
                raise ValueError("Conflicting Docker container " + name + ". Inspect its project first.")
            for spec in published.split(", "):
                if "->" in spec:
                    ports.add(int(spec.split("->")[0].split(":")[-1]))
    return True, ports


def local_file(path, target):
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file() or source.is_relative_to(target) or source.is_relative_to(rt.RUNTIME):
        raise ValueError("Use a backup file outside the deployment and runtime directories.")
    with gzip.open(source, "rb") as stream:
        if len(stream.read(512)) != 512:
            raise ValueError("Incomplete gzip backup")
    return [str(source), *fingerprint(source)]


def report(data, archive, password=None, network=True):
    rows, plan = [], {}
    def add(name, text, status="pass"):
        rows.append(dict(name=name, detail=text, status=status))

    add("System", " ".join(host()) + " · Ubuntu 22.04 or 24.04 AMD64 required",
        "pass" if supported() else "fail")
    cpus = os.cpu_count() or 0
    ram = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB
    add("Processor and memory", f"{cpus} logical CPUs · {ram:.1f} GiB RAM",
        "warning" if cpus < 8 or ram < 15 else "pass")
    try:
        size = artifact(archive)
        add("Application", archive.name + " · SHA-256 verified")
        plan["artifact"] = str(archive)
    except (OSError, ValueError, tarfile.TarError, EOFError):
        size = 0
        add("Application", "Missing, incomplete or mismatched archive. Rebuild the package and checksum.", "fail")
    if network:
        try:
            with socket.create_connection(("registry-1.docker.io", 443), 3):
                add("Connectivity", "Docker registry reachable on TCP 443")
        except OSError:
            add("Connectivity", "Registry unreachable. Check network or proxy before downloading images.", "warning")
    try:
        raw = data.get("surface_repo_path", "").strip()
        if not raw or not Path(raw).expanduser().is_absolute():
            raise ValueError("Choose an absolute parent directory.")
        parent = Path(raw).expanduser().resolve()
        if any(x in str(parent) for x in ("{{", "{%", "\n", "\r")):
            raise ValueError("Invalid path")
        target = parent / "surface"
        ancestor = next(p for p in (parent, *parent.parents) if p.exists())
        if not ancestor.is_dir() or not os.access(ancestor, os.W_OK | os.X_OK):
            raise ValueError("Parent directory is not writable")
        state = target_state(target)
        version = check_previous(target)
        replacing = state[0] == "replace"
        plan.update(target=str(target), state=state, parent=[ancestor.as_posix(), *fingerprint(ancestor)[:2]])
        add("Destination", str(target))
        add("Installation", f"Existing SURFACE · recorded version {version}" if replacing else "Fresh installation",
            "warning" if replacing else "pass")
        free = shutil.disk_usage(ancestor).free
        add("Free disk space", f"{free/GIB:.1f} GiB · existing files stay on disk",
            "fail" if free < size else "warning" if free < 50*GIB else "pass")
    except (OSError, ValueError, RuntimeError, StopIteration, AttributeError) as exc:
        add("Destination", str(exc) if isinstance(exc, ValueError) else "Cannot verify path or installation metadata.", "fail")
        return rows, {}
    owned = set()
    try:
        installed, owned = docker(target, replacing, password)
        plan["docker"] = installed
        add("Docker and Compose", "Ready · reuse existing installation" if installed else "Will be installed", "pass" if installed else "warning")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        add("Docker and Compose", str(exc) if isinstance(exc, ValueError) else "Docker check unavailable or timed out.", "fail")
    try:
        port = int(data.get("surface_port", 8080))
        if not 1 <= port <= 65535 or port in (5432, 52376):
            raise ValueError
        plan["port"] = port
        for label, number in (("SURFACE", port), ("PostgreSQL", 5432)):
            if number in owned:
                add(label, f"Port {number} belongs to this deployment", "warning")
            elif port_free(number):
                add(label, f"Port {number} available")
            else:
                add(label, f"Port {number} already in use", "fail")
                if label == "SURFACE":
                    rows[-1]["occupied_port"] = number
    except (TypeError, ValueError):
        add("SURFACE", "Choose port 1–65535 excluding 5432 and 52376.", "fail")
    # Include sensitive choices in the signed preflight ticket.
    for option in ("docker_access", "django_debug"):
        plan[option] = data.get(option) in (True, "on", "true", "1")
    plan["restore"] = data.get("with_data") == "yes"
    if plan["restore"]:
        if data.get("dump_ftp_host"):
            plan["ftp"] = [str(data.get("dump_ftp_" + k, "") or "").strip() for k in ("host", "port", "dump_path")]
            add("FTP backup", "Downloaded and validated before replacement" if all(plan["ftp"]) else "Provide host, port and file path.",
                "warning" if all(plan["ftp"]) else "fail")
        else:
            try:
                plan["local"] = local_file(data.get("data_path", ""), target)
                add("Local backup", "Readable gzip · full archive check before deployment")
            except (OSError, EOFError, ValueError, RuntimeError):
                add("Local backup", "Select a readable .tar.gz outside the deployment directory.", "fail")
    return rows, plan if all(row["status"] != "fail" for row in rows) else {}


def validate_backup(source, free):
    """Scan once before stopping the old database, including the gzip trailer."""
    found = set()
    total = 0
    with gzip.open(source, "rb") as stream:
        with tarfile.open(fileobj=stream, mode="r|", bufsize=1024*1024) as archive:
            for item in archive:
                path = Path(item.name)
                if path.is_absolute() or ".." in path.parts or not (item.isfile() or item.isdir()):
                    raise ValueError("Unsafe backup member or unsupported tablespace")
                if item.isfile():
                    total += item.size
                    if total > free:
                        raise ValueError("Insufficient space for database extraction")
                    found.add(str(path))
                    if str(path) == "PG_VERSION" and archive.extractfile(item).read(32).strip() != b"13":
                        raise ValueError("Expected PostgreSQL 13")
        while stream.read(1024*1024):
            pass
    if not {"PG_VERSION", "global/pg_control", "backup_label"} <= found or not any(x.startswith("base/") for x in found):
        raise ValueError("Incomplete PostgreSQL physical backup")
    return total


def wait_for_release(ports, timeout=75):
    """Allow Docker shutdown and lingering TCP connections to settle."""
    deadline = time.monotonic() + timeout
    while True:
        busy = [p for p in ports if not port_free(p)]
        if not busy:
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError("TCP ports still unavailable after shutdown: " +
                             ", ".join(map(str, busy)))
        time.sleep(min(1, remaining))


def guard(root, stage):
    """Recheck the approved target at deployment boundaries. Reserve it only after services stop."""
    plan = rt.read(root / "approved.json")
    dest = Path(plan["target"])
    parent = dest.parent
    if not supported() or not plan.get("confirmed"):
        raise ValueError("No approved deployment")
    replacing = plan["state"][0] == "replace"
    if stage == "reserve" and replacing:
        if not plan.get("replace"):
            raise ValueError("Replacement was not approved")
        # Wait before the final checks so no approval or path check goes stale.
        wait_for_release((plan["port"], 5432))
    if target_state(dest) != plan["state"] or parent.resolve() != parent:
        raise ValueError("Destination changed after approval")
    ancestor = next(p for p in (parent, *parent.parents) if p.exists())
    if plan["parent"] != [str(ancestor), *fingerprint(ancestor)[:2]]:
        raise ValueError("Parent directory changed")
    check_previous(dest)
    size = artifact(Path(plan["artifact"]))
    if stage == "validate":
        if plan["restore"]:
            source = root / "restore.tar.gz" if "ftp" in plan else Path(plan["local"][0])
            if "local" in plan and local_file(str(source), dest) != plan["local"]:
                raise ValueError("Backup changed")
            sig = fingerprint(source)
            total = validate_backup(source, shutil.disk_usage(ancestor).free - size)
            if fingerprint(source) != sig:
                raise ValueError("Backup changed during validation")
            rt.save(root / "validated.json", {"size":total, "file":sig})
        return
    if plan["restore"]:
        verified = rt.read(root / "validated.json")
        source = root / "restore.tar.gz" if "ftp" in plan else Path(plan["local"][0])
        if fingerprint(source) != verified["file"]:
            raise ValueError("Backup changed after validation")
        size += verified["size"]
    if shutil.disk_usage(ancestor).free < size:
        raise ValueError("Insufficient free space")
    installed, owned = docker(dest, replacing, (root / "sudo").read_text())
    if not installed:
        raise ValueError("Docker unavailable during deployment")
    busy = [p for p in (plan["port"], 5432) if p not in owned and not port_free(p)]
    if busy:
        raise ValueError("TCP ports unavailable during final check: " +
                         ", ".join(map(str, busy)))
    if stage == "recheck":
        return
    if stage != "reserve":
        raise ValueError("Unknown deployment action")
    if replacing:
        if not plan.get("replace") or owned:
            raise ValueError("Replacement was not approved or old services are running")
        hold = parent / (".surface-previous-" + (root / "run").read_text())
        hold.mkdir(mode=0o700)
        # Persist the original inode before the atomic move. Inventory ignores
        # absent targets. A hard shutdown cannot strand an unrecorded copy.
        from surface_cdms.previous import remember
        remember((root / "run").read_text(), str(hold / "surface"), "INTERRUPTED", source=dest)
        dest.rename(hold / "surface")
        rt.write(root / "replacement-started", str(hold))
    if plan["state"][0] != "empty":
        dest.mkdir(parents=True, exist_ok=False)


if __name__ == "__main__":
    try:
        guard(Path(sys.argv[1]), sys.argv[2])
    except (tarfile.TarError, EOFError, gzip.BadGzipFile):
        raise SystemExit("Damaged backup archive")
    except ValueError as error:
        raise SystemExit(str(error))
