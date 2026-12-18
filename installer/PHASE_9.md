# Phase 9 · Installation progress and recovery

Use this complete installer in place of Phase 8 Simplified. After any active run finishes, close the old wizard. Update the installer in the existing virtual environment with python -m pip install -e . and start surface install.

Progress includes elapsed time and tasks processed, including skipped tasks. Percentages estimate task count, not time remaining. A delayed worker update triggers a warning after 30 seconds. The wizard keeps polling. Closing the tab leaves the worker running.

Download log saves the structured event history for this run. It excludes raw Ansible output and form settings. Review the file before sharing it. The original 30-day event retention limit still applies.

After a failure, inspect the last step and guidance. Check surface previous and review any partial installation. Exit and authenticate again with surface install. Open the last installation to review saved settings or use the normal setup flow. Enter credentials again and repeat system checks. Retries restart installation. No automatic rollback, deletion or mid-task continuation is attempted.

Before moving a previous deployment, the installer records its recovery location and directory identity. If the worker exits unexpectedly after the move, the retained installation remains protected. The existing cleanup and release rules still apply. The application archive and Phase 8 forward migration policy are unchanged.

## Verification

Run python tests/preflight_smoke.py and python tests/worker_smoke.py inside the installed environment. The optional tests/twilight_smoke.py needs Playwright and Chromium. On a disposable Ubuntu VM, check a fresh installation and restore, reopen progress during a run, download the log and confirm surface previous after an interrupted reinstall. Keep independent backups.
