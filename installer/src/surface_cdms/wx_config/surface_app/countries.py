"""Country defaults and deployment assets shared by the wizard and Ansible."""
import json
from pathlib import Path
import re
from zoneinfo import ZoneInfo

from django.templatetags.static import static
from django.urls import reverse
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe
from django.views.decorators.cache import never_cache

BASE = Path(__file__).resolve().parents[1] / "static" / "surface_app"
BOUNDS = ("INITIAL_LATITUDE", "INITIAL_LONGITUDE", "FINAL_LATITUDE", "FINAL_LONGITUDE")
FIXTURES = ("wx_country.json", "wx_countryisocode.json", "wx_administrativeregion.json")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def profiles():
    spatial = BASE / "spatial_analysis"
    names = read(spatial / "countries.json")
    coordinates = read(spatial / "spatial_analysis_coords.json")
    defaults = {item["notation"]: item for item in coordinates}
    if len(defaults) != len(coordinates):
        raise ValueError("Duplicate country defaults")
    result = {}
    for country in names:
        code = country["iso3"]
        if not re.fullmatch("[A-Z]{3}", code) or code in result or code not in defaults:
            raise ValueError("Invalid, duplicate or missing country code in the installer")
        item = defaults[code]
        ZoneInfo(item["timezone_name"])
        bounds = [float(item["spatial_analysis"][key]) for key in BOUNDS]
        south, west, north, east = bounds
        if not (-90 <= south < north <= 90 and -180 <= west < east <= 180
                and -90 <= float(item["country_center_lat"]) <= 90
                and -180 <= float(item["country_center_lng"]) <= 180
                and 0 <= int(item["map_zoom"]) <= 15 and -720 <= int(item["timezone_offset"]) <= 840
                and country["name"]):
            raise ValueError("Invalid map settings for " + code)
        # ISO 3166-1 alpha-2 lets browsers localise the display name. Older
        # packages without it still use their supplied name and ISO3 code.
        iso2 = country.get("iso2")
        if iso2 is not None and (not isinstance(iso2, str) or not re.fullmatch("[A-Z]{2}", iso2)):
            raise ValueError("Invalid ISO2 code for " + code)
        # An unknown WIS2 topic must be supplied during setup.
        topic = item.get("topic_hierarchy") or ""
        if not isinstance(topic, str):
            raise ValueError("Invalid WIS2 topic for " + code)
        result[code] = dict(item, topic_hierarchy=topic.strip(), name=country["name"], iso2=iso2)
    return result


# DEMO is an installation profile. Never feed it to ISO lookups or the map catalogue.
DEMO = "DEMO"


def demo_fields():
    item = read(BASE / "spatial_analysis/demo.json")
    ZoneInfo(item["timezone_name"])
    if not -720 <= int(item["timezone_offset"]) <= 840:
        raise ValueError("Invalid demo timezone")
    south, west, north, east = (float(item["spatial_analysis"][k]) for k in BOUNDS)
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError("Invalid demo bounds")
    return dict(regional(dict(item, topic_hierarchy="")), selected_country=DEMO,
                map_latitude=item["country_center_lat"], map_longitude=item["country_center_lng"],
                map_zoom=item["map_zoom"])


def basemap(code, spatial):
    # Share the bundled world map with the installer. No network request needed.
    return BASE / "vendor/maps/world.geojson" if code == DEMO else spatial / "Basemap.geojson"


def demo_problems():
    """Report packaged file names only. Never display fixture data or host paths."""
    assets = {
        "spatial_analysis/demo.json": "profile",
        "spatial_analysis/DEMO_spatial_analysis/shape.png": "png",
        "vendor/maps/world.geojson": "map",
        "vendor/maps/atlas-license.txt": "license",
        **{"fixtures/DEMO_fixtures/" + name: "fixture" for name in FIXTURES},
        **{"branding/DEMO/" + name: "optional" for name in BRANDING},
    }
    for name, kind in assets.items():
        path = BASE / name
        try:
            if path.is_symlink() or path.resolve() != path:
                yield name, "Replace the symbolic link with a regular file."
            elif not path.exists() and kind == "optional":
                continue
            elif not path.is_file():
                yield name, "File missing. Check the folder and filename."
            elif not path.stat().st_size:
                yield name, "File is empty."
            else:
                with path.open("rb") as stream:
                    pointer = stream.read(64).startswith(b"version https://git-lfs.github.com/spec/")
                if pointer:
                    yield name, "Git LFS pointer found. Run git lfs pull in the repository."
                elif kind == "profile":
                    demo_fields()
                elif kind in ("optional", "png") and not valid_png(path):
                    yield name, "Use a valid PNG up to 8 MiB."
                elif kind == "map":
                    data = read(path)
                    if not isinstance(data, dict) or not data.get("features"):
                        yield name, "GeoJSON features missing."
                elif kind == "fixture":
                    rows = read(path)
                    if not isinstance(rows, list) or not rows:
                        yield name, "Expected a non-empty JSON array."
        except json.JSONDecodeError as error:
            yield name + f" ({error.lineno}, {error.colno})", "Invalid JSON at the indicated line and column."
        except UnicodeError:
            yield name, "Use UTF-8 encoding."
        except (OSError, RuntimeError):
            yield name, "Cannot read file. Check permissions."
        except (ValueError, KeyError, TypeError, AttributeError):
            yield name, "Check the timezone, coordinates and map settings."


def package(code):
    if code != DEMO and not re.fullmatch("[A-Z]{3}", code):
        raise ValueError("Invalid country code")
    spatial = BASE / "spatial_analysis" / (code + "_spatial_analysis")
    fixtures = BASE / "fixtures" / (code + "_fixtures")
    if code == DEMO:
        problem = next(demo_problems(), None)
        if problem:
            raise ValueError(" ".join(problem))
        return spatial, fixtures
    files = [spatial / "shape.png", basemap(code, spatial), *(fixtures / f for f in FIXTURES)]
    if any(not f.is_file() or f.resolve() != f or not f.stat().st_size for f in files):
        raise ValueError("Incomplete spatial files or fixtures for " + code)
    if not read(basemap(code, spatial)).get("features"):
        raise ValueError("Empty basemap for " + code)
    for name in FIXTURES:
        rows = read(fixtures / name)
        if not isinstance(rows, list):
            raise ValueError("Invalid country fixture for " + code)
    branding(code)
    return spatial, fixtures


def regional(item):
    fields = {"timezone_name": item["timezone_name"], "timezone_offset": item["timezone_offset"],
              "wis2box_topic_hierarchy": item["topic_hierarchy"]}
    fields.update({"spatial_analysis_" + k.lower(): item["spatial_analysis"][k] for k in BOUNDS})
    return fields


def catalog():
    result = {}
    for code, item in profiles().items():
        result[code] = dict(item, fields=regional(item),
                            shape=static(f"surface_app/spatial_analysis/{code}_spatial_analysis/Basemap.geojson"),
                            brand=brand_urls(code))
    return result


# Never target application defaults. Use the same installed filenames for every country.
BRANDING = ("logo.png", "logo_stripped.png", "circle_logo_small.png", "org_logo.png", "flag.png", "agency.png")


def valid_png(path):
    if not path.is_file() or path.resolve() != path or not 24 <= path.stat().st_size <= 8 * 1024**2:
        return False
    with path.open("rb") as handle:
        header = handle.read(16)
        handle.seek(-8, 2)
        return (header == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                and handle.read() == b"IEND\xaeB`\x82")


def branding(code):
    """Collect the selected country’s optional PNGs for isolated deployment."""
    if code != DEMO and not re.fullmatch("[A-Z]{3}", code):
        raise ValueError("Invalid country code")
    result = {}
    for name in BRANDING:
        path = BASE / "branding" / code / name
        if not path.exists() and not path.is_symlink():
            continue
        if not valid_png(path):
            raise ValueError("Invalid country asset " + name)
        result[name] = path
    return result


PREVIEWS = {"logo": "logo.png", "icon": "circle_logo_small.png", "flag": "flag.png"}


def preview_path(code, name):
    # Resolve the file from the same package that supplies the deployment.
    # A previous collectstatic run may have no copy of a newly added logo.
    if name not in PREVIEWS or (code != DEMO and not re.fullmatch("[A-Z]{3}", code)):
        raise Http404
    path = BASE / "branding" / code / PREVIEWS[name]
    try:
        if valid_png(path):
            return path
    except OSError:
        pass
    if name == "flag":
        raise Http404
    return BASE / "images" / PREVIEWS[name]


@never_cache
@require_safe
def preview(request, code, name):
    if code != DEMO and code not in profiles():
        raise Http404
    path = preview_path(code, name)
    try:
        return FileResponse(path.open("rb"), content_type="image/png")
    except OSError:
        if name == "flag":
            raise Http404
        return FileResponse((BASE / "images" / PREVIEWS[name]).open("rb"), content_type="image/png")


def brand_urls(code):
    urls = {}
    for name, default in PREVIEWS.items():
        # Never substitute another country's flag for an absent asset.
        if name == "flag":
            if code != "XXX":
                try:
                    preview_path(code, name)
                except Http404:
                    continue
                urls[name] = reverse("country-preview", args=[code, name])
            continue
        urls[name] = static("surface_app/images/" + default)
        if code != "XXX" and preview_path(code, name).parent != BASE / "images":
            urls[name] = reverse("country-preview", args=[code, name])
    return urls
