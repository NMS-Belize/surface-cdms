"""Browse files in an authenticated local wizard. No backup payloads in HTTP."""
import os
import re
import stat
from cryptography.fernet import Fernet
from ftplib import FTP, error_perm, all_errors
from ipaddress import IPv4Address
from pathlib import Path, PurePosixPath
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST
from surface_cdms import runtime as rt

SUFFIXES = (".tar.gz",)
LIMIT = 500


def ftp_path(value):
    parts = value.strip("/").split("/")
    if any(not part or part in (".", "..") or any(ord(c)<32 for c in part) for part in parts):
        raise ValueError
    return "/".join(parts)


def env_name(name):
    return name.lower().endswith(".env") and not any(ord(c) < 32 for c in name)


def listing(folder, items, parent, *, settings=False):
    rows = []
    for name, kind in items:
        if name.startswith(".") and not (settings and kind == "file" and env_name(name)):
            continue
        if "/" in name or any(ord(c)<32 for c in name):
            continue
        allowed = env_name(name) if settings else name.lower().endswith(SUFFIXES)
        if kind == "dir" or (kind == "file" and allowed):
            rows.append({"name":name, "dir":kind == "dir", "path":str(folder / name)})
            if len(rows) > LIMIT:
                break
    rows.sort(key=lambda row: (not row["dir"], row["name"].lower()))
    return {"folder":str(folder), "parent":parent, "items":rows[:LIMIT], "limited":len(rows)>LIMIT}


def local_folder(value):
    roots = [Path.home().resolve(), Path("/mnt"), Path("/media"), Path("/srv")]
    folder = Path(value or roots[0]).expanduser().resolve(strict=True)
    root = next((r for r in roots if folder.is_relative_to(r)), None)
    if not root or folder.is_relative_to(rt.ROOT) or any(
            p.startswith(".") for p in folder.relative_to(root).parts):
        raise ValueError
    return folder, root


def local_listing(value, *, settings=False):
    folder, root = local_folder(value)

    def entries():
        for p in folder.iterdir():
            if not p.is_symlink() and (p.is_dir() or p.is_file()):
                yield p.name, "dir" if p.is_dir() else "file"
    return listing(folder, entries(), str(folder.parent) if folder != root else "", settings=settings)


def read_settings(value):
    # Pin each directory and refuse links, devices, pipes and oversized files.
    path = Path(value)
    if not path.is_absolute() or not env_name(path.name):
        raise ValueError
    folder, _ = local_folder(path.parent)
    if path.parent != folder:
        raise ValueError
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    directory = os.open("/", flags)
    try:
        for part in folder.parts[1:]:
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 131072:
            raise ValueError
        raw = stream.read(131073)
        if len(raw) > 131072:
            raise ValueError
    values = {}
    allowed = {"SURFACE_DB_PASSWORD", "POSTGRES_PASSWORD", "SURFACE_SECRET_KEY", "SURFACE_SECRET_ENCRYPTION_KEY"}
    for line in raw.decode("utf-8-sig").splitlines():
        match = re.fullmatch(r"\s*(?:export\s+)?(\w+)\s*=\s*(.*)", line)
        if not match or match[1] not in allowed:
            continue
        key = match[1]
        val = re.sub(r"\s+#.*$", "", match[2]).strip()
        if len(val) >= 2 and val[0] in "'\"" and val[0] == val[-1]:
            val = val[1:-1]
        if key in values or not re.fullmatch(r"[!-~]+", val) or any(c in val for c in "$'\"\\"):
            raise ValueError
        values[key] = val
    passwords = {values[k] for k in ("POSTGRES_PASSWORD", "SURFACE_DB_PASSWORD") if k in values}
    if len(passwords) != 1 or "SURFACE_SECRET_KEY" not in values:
        raise ValueError
    encryption = values.get("SURFACE_SECRET_ENCRYPTION_KEY", "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}=", encryption):
        raise ValueError
    Fernet(encryption.encode("ascii"))
    return {"values": [passwords.pop(), values["SURFACE_SECRET_KEY"], encryption]}


def ftp_request(data, browse):
    host = str(IPv4Address(data.get("host","").strip()))
    port = int(data.get("port",""))
    user = data.get("username","").strip()
    password = data.get("password","")
    if not 1 <= port <= 65535 or not user or not password or any(c in user+password for c in "\r\n\x00"):
        raise ValueError
    with FTP() as ftp:
        ftp.connect(host, port, timeout=10)
        ftp.login(user, password)
        if browse:
            value = data.get("folder","").strip("/")
            folder = PurePosixPath("/")
            if value:
                folder /= ftp_path(value)
                ftp.cwd(str(folder).lstrip("/"))
            result = listing(folder, ((name, facts.get("type")) for name, facts in ftp.mlsd()),
                             str(folder.parent) if value else "")
            return result
        # Login can be tested before choosing a backup. Older clients may
        # explicitly request the separate non-empty file check as well.
        if not data.get("dump_path", "").strip():
            return {"message": "FTP login successful."}
        path = ftp_path(data["dump_path"].strip())
        ftp.voidcmd("TYPE I")
        if not ftp.size(path):
            raise ValueError
        return {"message":"Connected. The selected file exists and is not empty."}


@never_cache
@sensitive_post_parameters("password")
@require_POST
def files(request, source):
    if not rt.authorized():
        return JsonResponse({"status":"error","message":"Wizard session expired."},status=403)
    if source not in ("local","ftp","test","settings","import"):
        return JsonResponse({"status":"error","message":"Unknown source."},status=400)
    try:
        data = request.POST
        if source == "import":
            result = read_settings(data.get("path", ""))
        elif source in ("local", "settings"):
            result = local_listing(data.get("folder"), settings=source=="settings")
        else:
            result = ftp_request(data,source=="ftp")
        return JsonResponse({"status":"success", **result})
    except error_perm as exc:
        message = ("FTP login rejected." if str(exc).startswith("530") else
                   "FTP operation denied or unsupported. Check the path or enter it manually.")
    except (ValueError, RuntimeError) + all_errors:
        if source in ("settings","import"):
            return JsonResponse({"message":"Could not read the .env file. Check the file or enter the values manually."}, status=400)
        message = ("Browse your home, /mnt, /media or /srv, or enter the file path manually."
                   if source=="local" else "Check the FTP address, port, credentials and path. Enter a path manually if listing is unsupported.")
    return JsonResponse({"status":"error","message":message}, status=400)
