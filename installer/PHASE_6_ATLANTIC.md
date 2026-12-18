# Phase 6 · Atlantic

This installer supersedes Slate. The setup and progress screens share the same width and background header, including the completion and cleanup states. The sidebar is a solid #165785. Click the logo to return home.

For an editable installation with the existing Phase 6 virtual environment active, stop the idle wizard with `surface stop-wizard`. Unpack the archive separately, preserve your customised country assets and application archive, then run these commands inside the new installer directory.

    python -m pip install -e . --no-deps
    surface install

For a new virtual environment use `python -m pip install -e .`. No new dependencies were added.

## Backup selection

Choose restore and browse the server or enter FTP details. Search filters the current listing. Open a folder or select a backup and press Use backup. Cancelling the picker leaves the existing path unchanged. Switching the form to FTP setup clears the local path. A server may return at most 500 entries. Enter a path manually for other files. FTP transfers are unencrypted.

## Previous installations

On successful installation each retained copy has its own card. Review removal opens the existing confirmation form. The selected path, confirmation phrase and sudo check are still required. Protected copies have no removal button. Skipping cleanup preserves all copies indefinitely. Run `surface cleanup` later.

## Tests

The optional Playwright test retains the filename tests/twilight_smoke.py. It checks responsive widths, local and simulated FTP selection, card protection and the log viewport. See PHASE_6_SLATE.md for the other Phase 6 checks.
