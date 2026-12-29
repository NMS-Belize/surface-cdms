"""Prepare a local installation from the private session and immutable templates."""
import base64
import json
import platform
import sys
from pathlib import Path
import yaml
from surface_cdms import runtime as rt
from . import countries
from surface_cdms.version import get_surface_version, normalize_surface_version

REGIONAL = (
    "timezone_name", "timezone_offset", "map_latitude", "map_longitude", "map_zoom",
    "spatial_analysis_initial_latitude", "spatial_analysis_initial_longitude",
    "spatial_analysis_final_latitude", "spatial_analysis_final_longitude",
    "wis2box_topic_hierarchy",
)
RETRY_FIELDS = REGIONAL + ("surface_repo_path", "surface_port", "selected_country",
                           "with_data", "data_path", "admin", "admin_email")


def retry_defaults():
    draft = rt.read(rt.DRAFT)
    return {k: draft[k] for k in RETRY_FIELDS if k in draft}


def process_form(form, install_type):
    """Separate reusable form defaults from private job inputs. Publish pending metadata only on success."""
    if install_type.install_type != "local":
        raise ValueError("Only local installs are supported")
    root = rt.session()
    job = root / "deployment"
    env = job / "env"
    lrgs = rt.PACKAGE / "wx_config/ansible/surface_app/env/lrgs"
    data = form.cleaned_data
    rt.save(rt.DRAFT, {k: data[k] for k in RETRY_FIELDS})
    parent = Path(data["surface_repo_path"]).expanduser().resolve()
    repo = parent / "surface"
    if (repo.is_symlink() or rt.ROOT.is_relative_to(repo) or repo.is_relative_to(rt.ROOT)
            or rt.PACKAGE.is_relative_to(repo) or repo.is_relative_to(rt.PACKAGE)):
        raise ValueError("Unsafe installation directory")
    demo = data["with_data"] == "demo"
    country = data["selected_country"]
    if demo != (country == countries.DEMO):
        raise ValueError("Installation profile mismatch")
    spatial, fixtures = countries.package(country)
    if demo:
        # Reuse the bundled atlas and retain its attribution in the deployed GeoJSON.
        atlas = countries.basemap(country, spatial)
        world = countries.read(atlas)
        world["license"] = (atlas.parent / "atlas-license.txt").read_text(encoding="utf-8")
        staged_map = root / "demo-spatial"
        staged_map.mkdir(mode=0o700, exist_ok=True)
        (staged_map / "shape.png").write_bytes((spatial / "shape.png").read_bytes())
        rt.write(staged_map / "Basemap.geojson", json.dumps(world, separators=(",", ":")))
        spatial = staged_map
    # Stage chosen branding before the old deployment is stopped.
    brand_files = []
    for name, path in countries.branding(country).items():
        staged = root / name
        staged.write_bytes(path.read_bytes())
        staged.chmod(0o600)
        brand_files.append({"source": str(staged), "target": name})
    version = normalize_surface_version(get_surface_version())
    restore = data["with_data"] == "yes"
    ftp = restore and bool(data["dump_ftp_host"])
    if restore and not ftp:
        original = Path(data["data_path"]).expanduser().resolve(strict=True)
        if not original.is_file() or original.is_relative_to(repo) or original.is_relative_to(rt.RUNTIME):
            raise ValueError("Select an external backup")
    if ftp and not all(data[k] for k in ("dump_ftp_port", "dump_ftp_dump_path", "dump_ftp_username", "dump_ftp_password")):
        raise ValueError("Incomplete FTP configuration")
    os_info = platform.freedesktop_os_release()
    previous = {}
    if form.approval.get("replace"):
        previous["previous_directory"] = str(parent / (".surface-previous-" + (root / "run").read_text()) / "surface")
    rt.save(root / "pending.json", {
        **previous,
        "docker_access_requested": bool(data.get("docker_access")),
        "django_debug": bool(data.get("django_debug")),
        "metadata_version": 2, "installation_id": (root / "run").read_text(),
        "installation_mode": "demo" if demo else ("restore" if restore else "fresh"), "installation_type": "local",
        "surface_repo_path": str(repo) + "/", "compose_file": str(repo / "docker-compose.yml"),
        "surface_cdms_version": version, "installer_version": version,
        "country": country, "timezone": data["timezone_name"], "application_port": data["surface_port"],
        "operating_system": os_info.get("NAME"), "operating_system_version": os_info.get("VERSION_ID"),
    })
    prod = env / "production.env"
    defaults = prod.read_text().split("# USER MODIFIED SETTINGS")[0]
    # Always take debug from this wizard. An imported backup must never turn it on.
    defaults = "".join(line for line in defaults.splitlines(keepends=True)
                       if not line.strip().startswith(("SURFACE_DJANGO_DEBUG=", "SURFACE_IS_DEMO=")))
    settings = {k.upper(): data[k] for k in REGIONAL + ("lrgs_user", "lrgs_password")}
    settings.update(SURFACE_IS_DEMO=demo, SURFACE_DJANGO_DEBUG=bool(data.get("django_debug")), SURFACE_CDMS_VERSION=version, SURFACE_SECRET_KEY=data["surface_secret_key"],
                    SURFACE_SECRET_ENCRYPTION_KEY=data["surface_encryption_key"],
                    SURFACE_DB_PASSWORD=data["surface_database_password"],
                    POSTGRES_PASSWORD=data["surface_database_password"])
    if any("\n" in str(v) or "\r" in str(v) for v in settings.values()):
        raise ValueError("Invalid multiline setting")
    rt.write(prod, defaults + "# USER MODIFIED SETTINGS\n" +
             "".join(f"{k}={v}\n" for k, v in settings.items()))
    rt.write(env / ".env", f'NGINX_PORT={data["surface_port"]}\n')
    variables = yaml.safe_load((env / "extravars").read_text())
    client = repo / "api/LrgsClient"
    # Ansible templates and converts variable strings. Use an opaque transport
    # value so punctuation, spaces and literal template syntax survive unchanged.
    # This is encoding only. Keep the private workspace and no_log protections.
    create_admin = not restore or bool(data.get("new_admin"))
    account = dict(username=data["admin"], email=data["admin_email"], password=data["admin_password"])
    payload = base64.b64encode(json.dumps(account).encode()).decode() if create_admin else ""
    variables.update(
        surface_install_parent_path=str(parent) + "/", surface_repo_path=str(repo) + "/",
        approved_session=str(root), wizard_python=sys.executable,
        wizard_app_port=int(data["surface_port"]),
        deployment_mode=form.approval["state"][0], docker_present=form.approval["docker"],
        create_admin=create_admin, admin_payload=payload,
        prod_env_path=str(prod), env_path=str(env / ".env"),
        with_data="yes" if restore else "no", dump_via_ftp=str(ftp).lower(),
        restore_file=str(root / "restore.tar.gz") if ftp else str(original) if restore else "",
        country_branding=brand_files,
        spatial_analysis_files_path=str(spatial),
        fixtures_files_path=str(fixtures),
        LRGSClient_path=str(client), lrgs_install_jar=str(lrgs / "lrgs-client-install-6-2-RC03.jar"),
        lrgs_installation_script=str(lrgs / "LRGS-installation-script"),
    )
    for name in ("decj", "getDcpMessages", "msgaccess", "rtstat"):
        variables["lrgs_" + name] = str(client / "bin" / name)
    if ftp:
        variables.update(ftp_host=data["dump_ftp_host"], ftp_port=data["dump_ftp_port"],
                         ftp_username=data["dump_ftp_username"], ftp_password=data["dump_ftp_password"],
                         ftp_data_dump=data["dump_ftp_dump_path"])
    rt.write(env / "extravars", yaml.safe_dump(variables))
    return str(job), "install_surface.yml"
