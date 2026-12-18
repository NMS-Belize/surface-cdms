# SURFACE CDMS installer
 
**1.1.0-beta.1 · Local evaluation build**

For developers see DEVELOPERS.md. From a full repository checkout run `make -C installer dev` and `bash scripts/build_surface_artifact.sh` after activating your environment. For packaging see docs/development/releases.md in the parent repository.

Local setup and management for Ubuntu 22.04 and 24.04 LTS on AMD64. Use a regular user with sudo access. The installer contains the versioned application archive. Keep an independent database backup and the original environment settings before replacing an installation.

## Start from the source folder

Use the extracted installer directory. For a new environment run the first two commands. If your existing environment is already active, start at the third command.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
surface verify-package
surface doctor --preflight --parent "$HOME" --port 8080
surface install
```

Use the intended parent directory and port. Open http://127.0.0.1:52376/ on the same machine. Enter the sudo password at the hidden prompt. Do not pass passwords on command lines. Closing the browser leaves the installer worker running.

## Commands

| Command | Purpose |
| --- | --- |
| surface status | Show recorded deployment and most recent run |
| surface history --limit 5 | Show recent runs in UTC |
| surface verify-package | Check the archive, required resources and country data |
| surface info | Show paths, versions and deployment metadata |
| surface doctor | Check local dependencies and recorded deployment files |
| surface doctor --preflight | Check installation readiness for the specified target |
| surface stop-wizard --check | Inspect the listener without stopping it |
| surface stop-wizard | Close the idle wizard |
| surface install --restart-wizard | Replace an idle wizard and discard unsubmitted edits |
| surface containers | Inspect Docker containers |
| surface logs --tail 100 | Read application service logs |
| surface up / down / restart | Manage the deployed services |
| surface previous | Review retained directories |
| surface cleanup | Review and explicitly remove a selected copy |
| surface uninstall | Uninstall the live deployment after confirmation |

Status, history and verify-package accept --json. Status reflects installer records. Use surface containers to check live services. An interrupted run can still be recorded as running until the wizard reconciles it.

## Restore and recovery

Select the dump on the server or via FTP. Prefer a local file. FTP is unencrypted. Choose the matching .env file on Security, or enter the original three settings. Restores apply forward migrations and skip fixtures. Review any required reference data manually. A new administrator is optional on restore. Creating one triggers a credential check in the running API.

If installation stops, inspect the failed step and download the structured log. Check surface previous before retrying. A retry starts from the beginning. Retained installations stay on disk until explicit cleanup. Protect independent backups, especially before uninstalling or removing a retained directory.

## Building and testing

See PHASE_10.md for the local build commands. Install a tested wheel with python -m pip install followed by its exact path. Older PHASE files record the changes in each iteration. The application user manual is [available here](https://drive.google.com/file/d/1yXNMtJANoSxN-3roaM9hh5OzoR3vKAC9/view?usp=drive_link).

Installer license is GPL-3.0-only. See LICENSE.
