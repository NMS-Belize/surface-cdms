# SURFACE installer · Phase 2 development build

This source tree includes the corrected Phase 1 Docker prerequisites and the supplied SURFACE 1.0.0 application. The version remains 1.0.0 to match the archive. Use a fresh source directory. Never overlay this on a package containing old credentials. Exit the earlier wizard first.

**Historical Phase 2 notes.** See PHASE_3.md for the current deployment safeguards and acceptance checks.

## Test in an activated virtual environment

From the installer directory run

    python -m pip install -e .
    python tests/worker_smoke.py

The smoke test uses temporary HOME and source directories. It runs real Ansible Runner with harmless local tasks and mocks the destructive uninstall commands. It does not run Docker, transfer files by FTP, authenticate sudo or restore a database.

For a VM deployment run

    surface install

Use the interactive prompt. Never put credentials on the command line. Submit the wizard within one hour of opening it. Closing a browser tab does not stop an active installation. Explicitly exit the wizard when finished. After failure, exit and run surface install again. The saved draft restores installation path, port, restore selection, local backup path, admin username/email, country, map, timezone and WIS2 topic. Re-enter all credentials, FTP settings and LRGS details. Preserve your original encryption key when restoring.

## Storage and lifecycle

All paths below are relative to ~/.surface-cdms, private to the invoking Linux user. The existing per-user lock remains. Start upgrades as the same account.

- database/installer.sqlite3 retains run summaries. Phase 1 package-local history is not imported because it may contain unsanitised output.
- logs/installer.log rotates at 5 MiB with five backups. logs/installations holds per-run logs. Detailed events and per-run logs expire after 30 days at the next installer startup. Persistent output uses event types, static task names, numeric exit codes and selected error categories. Raw module output stays in the disposable Ansible workspace.
- static contains the wizard’s collected static assets.
- runtime holds UUID session directories. One 0600 sudo file is shared between the bootstrap and deployment playbooks. Temporary deployment settings and FTP downloads are deleted with the session. Local backups are read directly. Deployed configuration files are separate. If a crash prevents cleanup, the next startup under the lock sweeps abandoned sessions. Deletion is not secure erasure.
- retry.json stores the non-secret draft after submission. Success and uninstall remove it.
- install.json is atomically replaced on success. A failed attempt before replacement leaves existing metadata intact. A failed replacement of the same target marks the previous record unavailable. Recovery does not roll back changes.
- surface uninstall removes the deployment and active metadata while retaining installer history and logs.

## VM acceptance checks

Test fresh deployment, restore from external local storage and FTP, wizard exit before submission, failure and authenticated retry, and a reboot during a disposable test run. Verify history survives a package reinstall. Confirm runtime is empty after normal exit and that original backup files and deployed configuration are present. Check surface info, then test uninstall on a disposable deployment only.

The previous package included a populated outbound email credential. The email username and password defaults are now blank. Configure real mail credentials separately in the deployed environment if required. Rotate any previously distributed active password. Review earlier package copies and logs separately.
