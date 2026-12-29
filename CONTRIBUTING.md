# Contributing to SURFACE CDMS

Contributions are welcome.

See [installer development](docs/development/developer-workflow.md) for the execution flow and country files.

## Reporting issues

When reporting a bug, include:

- Your operating system and version
- Your Python version
- The SURFACE CDMS version
- The command you ran
- The full error message or traceback
- Steps to reproduce the issue


## Developer workflow

Developers should follow the detailed workflow guide when creating new features, fixing bugs, or preparing pull requests:

```text
docs/development/developer-workflow.md
```

In general:

- Do not work directly on `main`.
- Create a feature or fix branch from the latest `main`.
- Keep changes focused and easy to review.
- Test the relevant SURFACE workflow before opening a pull request.
- Rebuild the installer wheel when changes affect the packaged SURFACE app artifact.
- Do not commit secrets, runtime files, Docker data, database files, or generated environment files.

If a change modifies files inside the top-level `surface/` directory, rebuild the packaged SURFACE app artifact before building the installer wheel:

```bash
./scripts/build_installer_wheel.sh
```

Pull requests should include a clear summary, the type of change, what was tested, and any notes reviewers should pay attention to.


## Database changes

**Whenever we introduce a new database constraint, we should include a data migration that prepares existing production databases for that constraint wherever a safe, deterministic correction exists.**

Follow the [constraint migration checklist](docs/development/developer-workflow.md#prepare-existing-data-for-new-constraints) and include upgrade test results in the pull request.

## Versioning

Follow [the release guide](docs/development/developer-workflow.md#6-build-the-release). Record changes in CHANGELOG.md.
