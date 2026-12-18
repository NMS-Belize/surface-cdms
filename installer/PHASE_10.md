# Packaging update for 1.1.0-beta.1

Start with README.md and DEVELOPERS.md. The repository release guide is docs/development/releases.md. Earlier phase files describe historical decisions.

Use make dev from the installer directory to install build tools. make release rebuilds the application from the parent repository when available, runs isolated checks and creates verified Python distributions. make package uses the currently bundled archive. Neither command uploads files.

Run python -m pip check and verify both supported Ubuntu versions before promoting a beta. The wizard worker, country data, application archive and dependency versions all need review before public release.
