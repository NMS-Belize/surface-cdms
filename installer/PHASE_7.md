# Phase 7 · Interactive country selection

The installer keeps the Atlantic layout. See PHASE_6_ATLANTIC.md for installation instructions. The application archive and deployment playbooks have not changed.

- Choose a marker or search by English name, translated name, ISO2 or ISO3. Accents are optional. Use the arrow keys and Enter to select a search result.
- Show all locations displays the regional map. Select a numbered group to zoom in. Use Selected country to return. Switching views, changing the wizard language and reselecting the same country preserve your centre and zoom.
- To change the stored centre, click Edit centre & zoom and choose a point. Use the map zoom controls to set the starting level. The automatic zoom on selection only changes the preview. Reset restores country defaults. Selecting another country replaces the settings.
- The map uses the existing OpenStreetMap layer and local fallback. A change of country cancels the previous boundary request. The wizard respects the system preference for reduced motion.

## Adding countries

Follow PHASE_5.md for the country package, spatial data, fixtures and branding. In the installer’s static/surface_app/spatial_analysis/countries.json add the official two-letter code alongside the name and three-letter code. For example, Belize uses this entry.

    {"name": "Belize", "iso3": "BLZ", "iso2": "BZ"}

The browser uses iso2 for translations through Intl.DisplayNames. Older entries without iso2 keep their supplied name and support ISO3 search. No frontend code changes are required for a new country. Django continues to use the ISO3 identifier for installation.

## Verification

Run tests/country_smoke.py to check each country package. The optional Playwright test tests/twilight_smoke.py exercises the browser with external map requests blocked. Full deployment testing still requires an Ubuntu VM.
