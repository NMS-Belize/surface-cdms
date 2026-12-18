# Phase 6 · Slate

This revision supersedes the Twilight interface. The application archive and deployment playbook are unchanged. Use the setup commands in PHASE_6.md. Keep customised logos and locally replaced application artifacts when switching source directories.

- The card radius follows the bundled login template (10px). The step body scrolls independently, with the navigation buttons always available.
- Installation, Security and Country precede System checks and Summary. The checks run again on Summary before enabling installation. LRGS still installs automatically. Configure credentials from the main application.
- The country control accepts a name or three-letter code. The language selector uses the browser control.
- The progress estimate counts named playbook tasks that completed or were skipped. It excludes retries, individual loop items and task groups. A long restore may stay at one percentage. Only successful completion displays 100%.
- The log viewport scrolls internally. Use the eye button to toggle its colour scheme.
- Cleanup is manual. Skipping removal keeps copies indefinitely. Protected copies have no removal action in the wizard.
- The backup picker and previous installation layout remain available while their redesign is under review. The separate design review uses sample data.

Run the six installer smoke scripts and tests/twilight_smoke.py (filename retained for compatibility). The latter uses Playwright Chromium, isolated temporary data and simulated status responses. It does not install SURFACE or remove real copies. The Ubuntu VM acceptance test should include a fresh installation and a restore.
