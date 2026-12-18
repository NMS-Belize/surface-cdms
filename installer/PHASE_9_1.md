# Phase 9.1 · Restore settings and administrator verification

Use this full installer instead of the Phase 9 ZIP. Close the idle wizard before updating. In the extracted installer folder and activated virtual environment, run python -m pip install -e . and then surface install.

## Restore settings

On Security choose Browse this server. The compact picker shows directories and files named production.env under Home, /mnt, /media and /srv. The server reads a regular, unlinked file up to 128 KiB and returns only the database password, secret key and encryption key to the local wizard. Other settings are ignored. Use Choose from this computer for a browser-local file or enter the values manually. Check that the file belongs to the selected backup. The picker does not verify the encryption key against stored data. The dump may still be selected locally or over FTP.

## Administrator

Admin password fields now preserve leading and trailing spaces and compare the exact values. Credentials are encoded as a single JSON payload for transport through Ansible standard input. Encoding is reversible. Keep the temporary workspace private. The two account tasks suppress raw Ansible results.

When an administrator is requested, the installer creates the account and later checks its credentials with Django AuthenticationForm in the running API container. Verification requires an active superuser with staff privileges. If verification fails, the installation reports failure and services may still be running. Inspect the account before retrying. The check does not exercise the browser session or proxy. Restoring without an additional administrator skips both tasks. Existing passwords are never reset by this change.

## Verification

Run python tests/restore_smoke.py. It checks picker restrictions, form validation, exact credential handling, account creation and authentication in a temporary Django database. The optional Playwright test exercises the picker and confirmation message. For a real deployment, test on a disposable Ubuntu machine with a backup copy and a unique new username. Check the verification event and sign in with the username in a private browser window.
