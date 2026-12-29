"""Check catalog, country assets and wizard staging without touching a deployment."""
from pathlib import Path
import tempfile
import os
import sys
import shutil
from unittest.mock import patch
import yaml
import json

with tempfile.TemporaryDirectory() as tmp:
    home = Path(tmp)
    os.environ.update(HOME=tmp, DJANGO_SETTINGS_MODULE="wx_config.settings")
    app = Path(__file__).resolve().parents[1] / "src/surface_cdms/wx_config"
    sys.path.insert(0, str(app))
    import django
    django.setup()
    from django.core.management import call_command
    from surface_cdms import runtime as rt
    from surface_app import countries
    from surface_app.forms import SurfaceConfigurationForm
    from surface_app.models import InstallType
    from surface_app.utils import process_form, REGIONAL

    assert rt.ROOT.parent == home
    rt.initialize()
    call_command("migrate", interactive=False, verbosity=0)
    mode = InstallType.objects.create(install_type="local")
    for page in ("config_app/index.html", "surface_app/configuration.html", "surface_app/config_complete.html"):
        text = (app/"templates"/page).read_text()
        assert 'extends "base.html"' in text
        assert "version-flag" not in text
        # The completion details may show a country flag. The shared footer stays fixed.
        text = (app/"templates/base.html").read_text()
        assert "config_app/images/bz_flag.png" in text and "config_app/images/nms_logo.png" in text
        assert "brand.flag" not in text and "brand.agency" not in text
    assert "version-flag" not in (app/"static/surface_app/js/country-map.js").read_text()
    from django.test import Client
    client = Client(HTTP_HOST="localhost")
    (rt.ROOT / "static").mkdir(exist_ok=True)
    profiles = countries.catalog()
    assert profiles and "BLZ" in profiles
    for code in profiles:
        countries.package(code)
        for kind, url in profiles[code]["brand"].items():
            assert url == f"/install-surface/branding/{code}/{kind}.png"
            response = client.get(url)
            assert response.status_code == 200 and response["Content-Type"] == "image/png"
            assert b"".join(response.streaming_content) == countries.branding(code)[countries.PREVIEWS[kind]].read_bytes()
            response.close()
        assert set(profiles[code]["brand"]) == {"logo","icon","flag"}
        assert set(countries.branding(code)) == set(countries.BRANDING), code
    print(len(profiles), "country profiles, spatial data and fixture sets checked")

    assert client.get("/install-surface/branding/ATG/invalid.png").status_code == 404
    assert client.get("/install-surface/branding/ZZZ/logo.png").status_code == 404
    print("All packaged logo, flag and icon previews work without collected branding files")
    root = rt.new_session("test")
    rt.write(root/"run", "country-test")
    rt.write(root/"deployment/env/extravars", "{}")
    original = countries.BASE
    mock = home / "assets"
    shutil.copytree(original / "spatial_analysis", mock / "spatial_analysis")
    shutil.copytree(original / "fixtures", mock / "fixtures")
    assets = mock / "branding/BLZ"
    assets.mkdir(parents=True)
    coords = mock / "spatial_analysis/spatial_analysis_coords.json"
    items = countries.read(coords)
    next(item for item in items if item["notation"]=="BLZ").pop("topic_hierarchy")
    coords.write_text(json.dumps(items))
    fields = dict.fromkeys(REGIONAL, "1")
    fields["wis2box_topic_hierarchy"] = "origin/a/wis2/custom/data"

    fields.update(selected_country="BLZ", surface_repo_path=tmp, surface_port=8080, with_data="no",
                  admin="admin", admin_email="test@example.org", admin_password="test", confirm_admin_password="test",
                  surface_database_password="test", surface_secret_key="test", surface_encryption_key="A"*43+"=")
    with patch.object(countries, "BASE", mock):
        assert not SurfaceConfigurationForm(dict(fields,selected_country="###")).is_valid()
        assert not SurfaceConfigurationForm(dict(fields,map_latitude="nan")).is_valid()
        assert not SurfaceConfigurationForm(dict(fields,map_zoom="16")).is_valid()
        assert not countries.branding("BLZ")
        (assets/"logo.png").write_bytes(b"bad file")
        assert not SurfaceConfigurationForm(fields).is_valid()
        for name in countries.BRANDING:
            shutil.copyfile(original/"images/logo.png", assets/name)
        assert countries.profiles()["BLZ"]["topic_hierarchy"] == ""
        for value in ("", "   ", "a\nOTHER=value", "a $var"):
            invalid = SurfaceConfigurationForm(dict(fields, wis2box_topic_hierarchy=value))
            assert "wis2box_topic_hierarchy" in invalid.errors
        form = SurfaceConfigurationForm(fields)
        assert form.is_valid(), form.errors
        assert form.cleaned_data["timezone_name"] == "America/Belize"
        assert form.cleaned_data["map_latitude"] == "1"
        assert "branding/BLZ" in countries.catalog()["BLZ"]["brand"]["logo"]
        assert "branding/BLZ" not in countries.catalog()["JAM"]["brand"]["logo"]
        form.approval = {"state":["fresh"], "docker":False}
        job, _ = process_form(form, mode)
        prod = (Path(job)/"env/production.env").read_text().splitlines()
        assert "WIS2BOX_TOPIC_HIERARCHY=origin/a/wis2/custom/data" in prod
        variables = yaml.safe_load((Path(job)/"env/extravars").read_text())
        play = yaml.safe_load((app/"ansible/surface_app/project/install_surface.yml").read_text())
        tasks = [task for block in play[0]["tasks"] for task in block.get("block", [])
                 if "branding" in task["name"]]
        directory, copy = tasks
        base = "{{ surface_repo_path }}api/static/images/branding"
        assert directory["ansible.builtin.file"]["path"] == base
        assert directory["ansible.builtin.file"]["state"] == "directory"
        assert copy["ansible.builtin.copy"]["dest"] == base + "/{{ item.target }}"
        assert copy["ansible.builtin.copy"]["force"] is False
        copies = variables["country_branding"]
        assert {a["target"] for a in copies} == set(countries.BRANDING)
        for item in copies:
            assert Path(item["source"]).read_bytes() == (original/"images/logo.png").read_bytes()
        (mock/"spatial_analysis/BLZ_spatial_analysis/shape.png").unlink()
        assert not SurfaceConfigurationForm(fields).is_valid()
        # Stand-ins stay in temporary HOME. The release supplies its own fixture set.
        assert "SURFACE_IS_DEMO=False" in prod
        assert "DEMO" not in countries.catalog()
        demo = dict(fields, with_data="demo")
        for key in (*REGIONAL, "selected_country"):
            demo.pop(key)
        assert not SurfaceConfigurationForm(demo).is_valid()
        shutil.copytree(original/"vendor/maps", mock/"vendor/maps")
        fixtures = mock/"fixtures/DEMO_fixtures"
        from surface_app import checks
        rt.write(root/"deployment/env/extravars", "surface_artifact_path: test")
        rt.write(root/"sudo", "test")
        if fixtures.exists():
            shutil.rmtree(fixtures)
        with patch.object(checks, "report", return_value=([], {"valid": True})):
            failures, plan = checks.inspect(demo, False)
            assert not plan and {Path(r["asset"]).name for r in failures} == set(countries.FIXTURES)
        fixtures.mkdir(exist_ok=True)
        for name in countries.FIXTURES:
            shutil.copyfile(mock/"fixtures/BLZ_fixtures"/name, fixtures/name)
        logo = mock/"branding/DEMO"
        logo.mkdir(exist_ok=True)
        shutil.copyfile(original/"images/logo.png", logo/"logo.png")
        assert not list(countries.demo_problems())
        example = fixtures / countries.FIXTURES[0]
        saved = example.read_bytes()
        for content, hint in [(b"[]","non-empty"), (b"{","Invalid JSON"), (b"","empty"),
                              (b"version https://git-lfs.github.com/spec/v1","Git LFS")]:
            example.write_bytes(content)
            issue, = countries.demo_problems()
            assert example.name in issue[0] and hint in issue[1]
        example.write_bytes(saved)
        (logo/"flag.png").write_bytes(b"invalid")
        assert list(countries.demo_problems())[0][0]=="branding/DEMO/flag.png"
        (logo/"flag.png").unlink()
        assert "branding/DEMO" in countries.brand_urls("DEMO")["logo"]
        assert not SurfaceConfigurationForm(dict(demo, data_path="/tmp/dump.tar.gz")).is_valid()
        assert not SurfaceConfigurationForm(dict(fields, selected_country="DEMO")).is_valid()
        demo.update(selected_country="BLZ", map_zoom="13", timezone_name="America/Belize",
                    wis2box_topic_hierarchy="old/topic")
        form = SurfaceConfigurationForm(demo)
        assert form.is_valid(), form.errors
        form.approval = {"state":["fresh"], "docker":False}
        job,_ = process_form(form,mode)
        env = Path(job)/"env"
        config = yaml.safe_load((env/"extravars").read_text())
        prod = (env/"production.env").read_text().splitlines()
        assert all(x in prod for x in ("SURFACE_IS_DEMO=True","TIMEZONE_NAME=UTC","MAP_ZOOM=2","WIS2BOX_TOPIC_HIERARCHY="))
        assert config["with_data"]=="no" and config["create_admin"] and not config["restore_file"]
        assert Path(config["fixtures_files_path"]) == fixtures
        world = countries.read(Path(config["spatial_analysis_files_path"])/"Basemap.geojson")
        assert world["features"] and "Copyright" in world["license"]
        assert countries.valid_png(Path(config["spatial_analysis_files_path"])/"shape.png")
        assert rt.read(root/"pending.json")["installation_mode"]=="demo"
        assert rt.read(root/"pending.json")["country"]=="DEMO"
        print("Demo defaults, mode isolation, fixture staging and missing asset checks passed")
    print("Fallback, branding isolation, staging, invalid files, centre and zoom checks passed")
