# Phase 9.2 · Restore picker and cancellation

This full package supersedes Phase 9.1. Close an idle wizard before updating the installer and restart with surface install.

In Security, Browse this server accepts .env files regardless of capitalization, including .env itself, production.env and backup.env. Choose the file containing the original SURFACE database password, secret key and encryption key. The same file access and content checks apply. Database backup browsing remains separate.

Cancel installation opens a confirmation card. Keep installing and Escape close it without sending a request. Confirming posts the existing cancellation form. Cancellation can leave partial changes. The card closes if the wizard learns that the run has already ended.

Run python tests/restore_smoke.py to exercise the file checks. The optional Playwright test tests/twilight_smoke.py also exercises the picker and cancellation card with a simulated run.
