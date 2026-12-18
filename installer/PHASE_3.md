# SURFACE installer · Phase 3 development build

This complete tree includes Phase 2 and the latest wizard PID recovery changes. The application and installer version remain 1.0.0. Use an isolated Ubuntu 22.04 or 24.04 AMD64 VM. Keep a verified external database backup, documents and original production.env before testing replacement. Only use trusted backup archives.

## Quick start

Exit any earlier wizard. Extract this tree in a fresh directory and activate the test virtual environment. From installer/ run

    python -m pip install -e .
    python tests/preflight_smoke.py
    python tests/worker_smoke.py
    python tests/wizard_restart.py
    surface doctor --preflight --parent "$HOME" --port 8080
    surface install

The CLI readiness check is read-only and uses your current Docker permissions. If it reports daemon access trouble, the wizard also checks the local Docker daemon using your authenticated session. The existing surface doctor command still diagnoses the installed environment. The --override option restarts only the wizard. It never approves a reinstall.

## What changes during setup

The installer appends surface to the parent directory. Review the actual path, available disk, application and database ports and container ownership. Docker Engine and Compose are provisioned when absent. Existing Docker installations must be operational with Compose 2.18 or newer. The installer no longer uninstalls Docker, removes repository files or adds your account to the docker group.

Warnings are advisory. Hardware prompts use fewer than 8 logical CPUs, 15 GiB usable RAM or 50 GiB free as review thresholds. A successful registry connection only tests TCP reachability. Allow extra disk space for Docker images, logs, database growth and FTP staging. The capacity check covers the unpacked application and backup files on the destination filesystem. It cannot predict every Docker storage requirement.

Checks run on the first and summary tabs. The server checks again under the installation lock before accepting the form. Confirmations expire after 30 minutes. Rerun checks if necessary. An unrelated or incomplete surface directory, a conflicting Compose project or a linked deployment directory blocks installation. Paths with linked or mounted data require manual review. A partial installation may need to be inspected and moved aside manually.

On a recognised installation, confirm the checkbox and type REINSTALL SURFACE on Summary. This stops the old Compose deployment. The previous installation is moved to a private sibling .surface-previous-<run-id>/surface directory before the new application is extracted. Retained files consume disk space and may contain credentials. There is no automatic rollback, data merge, upgrade or automatic deletion of that directory. Check surface info for its location after success. An interruption after Compose shutdown may leave the original services stopped.

Local backups must be outside the deployment. FTP downloads are staged privately before replacement. The installer scans the gzip archive and checks PostgreSQL 13 markers, archive paths and available space before stopping existing services. Scanning a large backup adds time. This check does not prove database consistency or verify credentials. Linked tablespaces are unsupported.

## VM acceptance checks

1. On a clean VM, verify the chosen parent, open ports and selected application port. Perform a fresh installation.
2. Start the wizard again. Confirm the existing folder is recognised and the install button stays disabled until both confirmations are supplied. Exit without submitting and check the running application.
3. On a disposable snapshot, try an occupied unrelated port and a parent containing an unrelated surface directory. Both should block installation.
4. Test a replacement from an external PostgreSQL 13 backup with the original credentials. Verify the previous directory, metadata and new services. Test FTP separately.

When replacing the application artifact, regenerate the checksum from the src/surface_cdms/artifacts directory using sha256sum surface-app-v1.0.0.tar.gz > SHA256SUMS with the matching versioned filename. Package only the matching archive and checksum. The checksum detects accidental corruption and is not a signature.

## Manual cleanup of previous installations

SURFACE never schedules deletion of a retained installation. There is no expiry or copy limit. Verify the new deployment and keep a separate database backup before removing any previous files.

After a successful run the wizard lists retained copies. Choose Keep all for now to leave the files untouched. To remove one, select Remove now, check the path, type REMOVE and provide your sudo password again. The original installation password has already been discarded. A reload can show the inventory again. Closing the wizard also keeps all copies.

- Run `surface previous` to see retained paths, retention dates in UTC, disk usage where readable, and protection status.
- Run `surface cleanup` to select one copy. Enter 0 to cancel. Repeat for additional copies. Removal is permanent and includes any credentials, documents and database files in that directory.
- A failed, cancelled, interrupted or timed-out replacement protects the recovery copy until a later successful installation at the same canonical SURFACE path. The installer uses its own records and prior Phase 3 run history. Folders without records require separate review.
- A mounted, changed or unverified tree cannot be removed. Docker must be accessible for cleanup. Check that no containers use the old directory. Cleanup does not prune Docker volumes or images.
- Run `python tests/previous_smoke.py` to test with disposable directories and simulated Docker and sudo calls.

## Recovery copies

- Available means the original replacement succeeded.
- Protected means the replacement did not succeed. The wizard and ordinary cleanup cannot remove this copy.
- Released means a subsequent installation succeeded at the same path. The copy is available for manual cleanup. No files are deleted by the release.
- Blocked indicates an independent verification problem. No override bypasses these checks.

The release check runs on successful installations after applying this update, including retries that find an empty destination. It considers only copies recorded before the new run began. It does not retroactively infer a release from a prior success.

If a retry has been abandoned, use `surface cleanup --include-protected` from the CLI only. Select the exact copy and confirm with `DELETE RECOVERY COPY`, then `REMOVE`, then your sudo password. Verify a separate backup first. The override leaves the installation lock, path, mount and Docker checks in place.
