# Working on the SURFACE installer

Start at the repository root. Activate a virtual environment and run `make -C installer dev`. On a new checkout, run `bash scripts/build_surface_artifact.sh` once before starting the wizard. Run `surface verify-package` to check the archive and assets. For the version and distribution workflow see `../docs/development/releases.md`.

## Follow a request

Paths below start at `installer/src/surface_cdms/`.

| Question | Where to start | Invariant |
| --- | --- | --- |
| What happens after surface install? | cli.py → install.py → wx_playbook/project/wx_configuration.yml | Bootstrap prepares the wizard database and static assets. |
| How is port 52376 managed? | wizard.py, runtime.py | Validate process ownership before replacing an idle wizard. |
| Where is the form? | wx_config/templates/surface_app/configuration.html and wx_config/static/surface_app/js/ | Follow the script tags for the active assets. Translate new visible text in atlantic-languages.js. |
| What validates user choices? | wx_config/surface_app/forms.py, backups.py, countries.py | Validate on the server even if the browser has already checked. |
| What protects the existing deployment? | preflight.py and wx_config/surface_app/checks.py | Recheck the approved target before shutdown and reservation. |
| What starts the install? | wx_config/surface_app/views.py → tasks.py → utils.py | A single child owns the lock. Closing the browser leaves it running. |
| What actually deploys SURFACE? | wx_config/ansible/surface_app/project/install_surface.yml | Fresh installs load fixtures. Restores use restore_gate.py and skip fixtures. |
| What supplies progress and history? | tasks.py, models.py, config_complete.html, inspection.py | The status API reads structured events. Changing task names may affect progress, hints and completion notices. |
| What protects retained copies? | previous.py, preflight.py, runtime.py | Record identity before moving a directory. Cleanup is explicit. |

The installer uses Django with its own SQLite history. The application uses PostgreSQL. The wizard bootstrap migration command only changes the installer database. Application migrations run in the API image. Never use the installer SQLite database to test application migrations against production.

## Change a country

Use `wx_config/static/surface_app/` as the base. For a new ISO3 code, copy the structure of one existing country and replace its data. Avoid shipping another country's fixture rows.

1. Add the country name, ISO2 and ISO3 to `spatial_analysis/countries.json`. Add matching bounds, centre, zoom, time zone and topic defaults to `spatial_analysis/spatial_analysis_coords.json`.
2. Add `spatial_analysis/ISO3_spatial_analysis/Basemap.geojson` and `shape.png`. Verify that the map encloses the intended territory.
3. Add `fixtures/ISO3_fixtures/` with wx_country.json, wx_countryisocode.json and wx_administrativeregion.json. Check foreign keys on a fresh test deployment.
4. Provide six PNGs in `branding/ISO3/` named logo.png, logo_stripped.png, circle_logo_small.png, flag.png, agency.png and org_logo.png. Replace placeholders in place. Keep the two permanent footer images under config_app unchanged.
5. From installer/ run `python tests/country_smoke.py`. Restart the wizard to collect static files, select the country and inspect the tab icon, map and defaults. After installation check `surface/api/static/images/branding/`. Only the selected set goes there, without an ISO3 subdirectory. Original application images stay in place.
6. Review the files Git will include, especially GeoJSON files. Rebuild the wheel for every distributed change. Use a new beta number once testers have the previous build.

## Safe debugging

The env/production.env.template under the Ansible project is a package input. Use placeholders only. The wizard writes a private runtime production.env per run. Do not log form bodies, Runner payloads or encoded account values. Base64 is reversible. Add only known-safe diagnostic phrases to tasks.py. Never commit a real environment file.

Run `make test` from installer/. The SUCCESS, FAILURE, TIMEOUT and CANCELLED cases are intentional. The uninstall test uses a fake deployment in a temporary directory. Run `python tests/wizard_restart.py` separately with port 52376 free. Browser coverage is in tests/twilight_smoke.py and needs Playwright plus Chromium. These checks do not prove that a real database can be upgraded. Follow the repository's docs/testing checklists on disposable Ubuntu hosts.
