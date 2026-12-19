# SURFACE installer phase 5 — Country configuration

This source package includes the Phase 4 restore workflow and all earlier recovery safeguards. The SURFACE application archive is unchanged. There are no new Python dependencies.

## Try the wizard

Exit any idle wizard before changing installer versions. Extract the new installer into a clean folder. From installer/ with the test virtual environment activated, run

    python -m pip install -e .
    python tests/country_smoke.py
    surface install

Open Country Configuration. Choose a country or territory on the map, in the list or in the dropdown. Numbered markers group nearby locations. Selection fills the time zone, fixed offset, WIS2 topic, bounds, centre and starting zoom. These values come from the existing SURFACE country data.

The preview initially fits the boundaries. Choose Edit centre & zoom to see the configured startup view. Click to move its centre and use + or − for the zoom. Done editing keeps the changes. Reset restores the selected defaults. Show all locations preserves the selection. Choosing a different country replaces its settings and local edits. Check Summary before submitting. See previews/overview.png and previews/selected.png.

## Replace country placeholders

Each of the 18 country folders contains real PNG copies of the default SURFACE images. Replace the individual placeholders in the installer before deployment. Use the same filenames and valid PNGs up to 8 MiB each. Keep the original aspect ratios where possible.

For Belize, edit the files in

    installer/src/surface_cdms/wx_config/static/surface_app/branding/BLZ/

A deployment to /home/eltech/surface stores only the selected country's files in

    /home/eltech/surface/api/static/images/branding/

Ansible creates this directory automatically. The installed filenames are the same for every country. Use images/branding/logo.png for the main logo in Django static references. The separate directory prevents collisions. The copy task also skips files already present at the destination. Original application images and templates remain unchanged. The country-specific images are available for future integration in the application.

| Filename | Installer use |
|---|---|
| logo.png | Header, country preview and installation result |
| circle_logo_small.png | Configuration and result favicon |
| logo_stripped.png | Stored for later use |
| flag.png | Stored for later use |
| agency.png | Stored for later use |
| org_logo.png | Stored for later use |

The flag and agency images beside the version always come from config_app/images/bz_flag.png and config_app/images/nms_logo.png. The selected country cannot replace those footer assets.

Restart the wizard after changing files in an editable installation. Rebuild and reinstall a packaged wheel after edits. Editing the installer does not update an already running application. Keep your own copies of customised branding before replacing an installer directory.

## Add another country

Use the existing BLZ records as a template. Paths in this list are relative to src/surface_cdms/wx_config/static/surface_app/.

1. Add a name and unique uppercase ISO3 to spatial_analysis/countries.json.
2. Add the matching notation, centre, zoom, time zone, offset in minutes, WIS2 topic and geographic bounds to spatial_analysis/spatial_analysis_coords.json.
3. Include Basemap.geojson and shape.png in spatial_analysis/ISO3_spatial_analysis/. The basemap must use longitude and latitude coordinates.
4. Supply wx_country.json, wx_countryisocode.json and wx_administrativeregion.json in fixtures/ISO3_fixtures/. The restoration workflow still skips automatic fixture loading.
5. Copy the six placeholders to branding/ISO3/ and replace any that you have customised. Run the country smoke test and check both the map and installed assets on an isolated VM.

## Map sources

Leaflet 1.9.4 and Leaflet.markercluster 1.5.3 are bundled with their licences. The overview uses Natural Earth data distributed through world-atlas 2.0.2, converted to GeoJSON. See static/surface_app/vendor/maps/ for licences. The detail layer uses the supplied SURFACE basemaps. Map interaction does not require an external tile server. Installation still requires network access.
