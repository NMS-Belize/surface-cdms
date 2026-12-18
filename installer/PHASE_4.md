# Phase 4 — Backup restoration

This build includes Phase 3 recovery and manual cleanup. The installed SURFACE application archive is unchanged. Use a snapshot or disposable Ubuntu 22.04 or 24.04 AMD64 VM for acceptance testing. Exit any idle older wizard before replacing the installer. Keep verified backups outside the deployment tree.

## Run locally

From the extracted installer folder in the activated environment run

    python -m pip install -e .
    python tests/restore_smoke.py
    surface install

## Fresh installation

Create an administrator and generate the security values. The application still loads migrations and fixtures through its existing startup workflow for new installations.

## Restore

1. Select Restore a database backup. Choose a trusted PostgreSQL 13 physical backup. A compressed SQL dump is incompatible.
2. Select a local archive or use FTP. Local browsing starts in your home directory and also supports /mnt, /media and /srv. Listings omit hidden names, links and unrelated files. Enter other readable paths manually. Browsing shows up to 500 folders and .tar.gz or .tgz files per directory.
3. For FTP use an IPv4 address, port, user and password on a trusted network. FTP transfers are unencrypted and direct. Paths are relative to the login directory. Browsing requires MLSD. Manual paths also work. The file test uses SIZE in binary mode. Contents are checked after staging.
4. On Admin Account & Security, choose the original production.env or enter the original values. The browser reads up to 128 KiB and selects SURFACE_DB_PASSWORD (or POSTGRES_PASSWORD), SURFACE_SECRET_KEY and SURFACE_SECRET_ENCRYPTION_KEY. Both password entries must agree if provided. Use simple single-line assignments. Shell interpolation, embedded quotes, backslashes, spaces and non-ASCII credentials are unsupported. The installer never executes the file. Unrelated settings, including mail and LRGS credentials, are not imported.
5. Use the existing administrator by default. To add another administrator choose a unique username. A duplicate can fail the installation. Switching between fresh and restore modes clears the three security fields.
6. Review the source, country and replacement directory. Confirm replacement only after reviewing the checks. FTP staging and archive checks run before the previous deployment is stopped. The API database connection check runs after extraction and startup. A connection failure at that point requires review and does not automatically roll back.
7. Verify login with an existing account, historical observations, encrypted integrations and the selected country. A successful connection does not establish that encryption keys match or that the schema is compatible. This build does not perform a version upgrade, apply migrations to restored databases or reload fixtures. Review schema and fixture changes separately before production use. Keep previous copies until verification is complete.

## VM acceptance

Run fresh, local restore and FTP restore separately. Verify that an invalid import cannot populate partial secrets, that existing users are retained, and that the optional new account works. Use surface previous to inspect retained deployments. Nothing is deleted automatically.
