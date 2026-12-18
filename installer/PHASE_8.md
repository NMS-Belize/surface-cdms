# Phase 8 · Automatic forward migrations

Use this package in place of the earlier Phase 8 ZIP. Restart the wizard after updating the installer. The application archive is unchanged.

Fresh installations run load_initial_data.sh with bash -e. Local and FTP restores use a temporary API container to inspect the extracted database and apply outstanding forward migrations through Django, regardless of count. No per-release approval list is required. The installer still verifies the application archive during preflight. Restores skip initial and country fixtures. Review and apply any required reference data manually after startup.

Missing SURFACE history, unrecognised migration records (including removed or renamed files), missing dependencies, conflicting branches, reverse plans, failed or incomplete migrations stop the installation. Check the log and compare the source and target histories before retrying. The original backup remains the recovery source. The previous deployment may already be stopped and the new database partly migrated. There is no automatic rollback.

Django migration records cannot detect every manual schema change. Forward migrations can change data or remove tables. Review wx.0095 and any SynopTableConfiguration data before deploying. Test releases with representative backup copies, including application access, permissions, stored credentials and reference data.

Run python tests/migration_smoke.py in the installer environment. It uses isolated Django migrations with SQLite. Rehearse both fresh installation and restoration on an Ubuntu test machine with Docker and PostgreSQL before production use.
