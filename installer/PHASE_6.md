# Phase 6 · Twilight

This complete installer source tree includes the same SURFACE application archive as Phase 5. Use Ubuntu 22.04 or 24.04 LTS AMD64. Keep any locally customised branding or replacement application archives separately before changing installer directories.

For an editable checkout, close the idle wizard with `surface stop-wizard`. Unpack to a separate directory, activate your existing installer virtual environment, then run from the new installer directory.

    python -m pip install -e . --no-deps
    surface install

The command assumes the Phase 5 dependencies are installed. For a clean environment use `python -m pip install -e .`. Open the URL printed by the new process. A hard reload may help if a tab still has an older page.

## What changed

The desktop sidebar uses the Twilight CSS gradient without an image. On small screens steps move across the top. The SURFACE logo links home. Vue 2.7.16 and Vuetify 2.7.2 are bundled locally for navigation. These legacy dependencies are past upstream support. The Django form, approval checks, task worker and deployment playbooks retain their existing roles.

The selected language is stored by browser origin. The wizard interface supports English, Spanish and French. Some validation messages, technical check details, map labels and worker logs use the original language. Keep literal confirmation phrases in English.

The browser requests visible map tiles from OpenStreetMap. The tile provider receives the client IP and requested map area. The map retains SURFACE spatial boundaries and falls back to the packaged Natural Earth data on tile failure. To use local maps exclusively, clear data-tiles in configuration.html. The footer and installed country asset paths remain as described in PHASE_5.md.

## Verification

Run the existing smoke scripts with the installer environment. Run wizard_restart.py only when port 52376 is free. The optional tests/twilight_smoke.py requires Playwright with Chromium. Set SURFACE_TEST_BROWSER to a local Chromium executable if needed. This browser test blocks external requests and uses a temporary home. It does not deploy SURFACE.

For acceptance on an Ubuntu VM, verify fresh installation and restore, switch languages during configuration, review the summary, and confirm completion, restart and previous installation handling.
