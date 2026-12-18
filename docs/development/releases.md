# SURFACE CDMS · From a checkout to a Python release

This guide uses 1.1.0-beta.1 as a worked example. The repository is the input. The wheel is the installer delivered to a tester. A successful build does not create a Git tag, GitHub release or PyPI upload.

## 1. Choose a release stage

| Purpose | VERSION | Git tag | Python package |
| --- | --- | --- | --- |
| Country and branding tests | 1.1.0-beta.1 | v1.1.0-beta.1 | 1.1.0b1 |
| Next shared beta | 1.1.0-beta.2 | v1.1.0-beta.2 | 1.1.0b2 |
| Feature-complete rehearsal | 1.1.0-rc.1 | v1.1.0-rc.1 | 1.1.0rc1 |
| Candidate after a fix | 1.1.0-rc.2 | v1.1.0-rc.2 | 1.1.0rc2 |
| Approved stable build | 1.1.0 | v1.1.0 | 1.1.0 |
| Compatible maintenance fix | 1.1.1 | v1.1.1 | 1.1.1 |

Use a beta while changing the country list, maps or UI. Freeze feature work for an RC and rehearse an actual deployment. A fix after sharing an RC gets another RC number. Rebuild and verify the final version from the approved source. The metadata and archive names change, so renaming an RC wheel is insufficient. For a new backward-compatible feature line use a minor increment. For a breaking change to the supported interface consider a major increment.

## 2. Prepare a development environment

Run these commands from the directory containing VERSION, scripts, installer and surface. Use a separate checkout for this beta. Keep the existing deployment and database backups outside the checkout.

```bash
python3 -m venv installer/.venv
source installer/.venv/bin/activate
make -C installer dev
python -m pip check
python scripts/version.py
```

If the virtual environment already exists, activate it and run the remaining commands. On Ubuntu the python3-venv and make packages must be available. The dev target installs requirements_dev.txt from the installer directory. Its editable project dependency installs the CLI and runtime requirements. It also installs build, setuptools, wheel, packaging, Twine and tox. End users installing the wheel do not need these developer tools.

If the old release command reports No module named build, run the dev target above. The smoke tests could already use Django and Ansible. The later python -m build command required another module in that same interpreter. This project uses --no-isolation so the local environment also supplies the build backend. The new check fails early and names missing tools.

## 3. Understand the two layers

| Location | Role |
| --- | --- |
| surface/ | Current application source, Docker Compose and Django migrations |
| scripts/build_surface_artifact.sh | Packages surface/ into a versioned tarball, excluding runtime data and environment files, then refreshes SHA256SUMS |
| dist/ | Root application archives and sidecar checksums |
| installer/src/surface_cdms/artifacts/ | One matching application tarball and its manifest, embedded in the wheel |
| installer/pyproject.toml | Python package metadata, dependencies and the surface CLI entry point |
| installer/README.md | Python package long description, maintained independently of the root README |
| installer/scripts/smoke.py | Seven isolated checks. Expected failure and mock uninstall output exercise recovery |
| installer/scripts/release.py | Builds a source distribution and wheel in temporary staging, compares package files and checks metadata |
| installer/dist/ | Python distributions and SHA256SUMS for the current build |

The wheel contains the application archive. Someone installing the wheel can then run surface install. Installing the Python package by itself does not replace a running SURFACE deployment or migrate its database.

## 4. Build the current checkout

```bash
bash scripts/build_installer_wheel.sh
surface verify-package
(cd installer/dist && sha256sum -c SHA256SUMS)
```

The equivalent command is `make -C installer release`. Choose one. The wrapper delegates to Make. The sequence checks tools, rebuilds the application and its checksum, runs tests, builds the Python distributions, verifies their contents and runs Twine checks. An interrupted build can leave older files in dist. Use only the matching pair listed in the newly verified manifest.

For a fast installer-only iteration, `make -C installer package` deliberately reuses an existing matching archive. It cannot tell whether application source changed. Use the full build for every shared release. Use `bash scripts/build_surface_artifact.sh` alone to refresh the application when developing in editable mode.

## 5. Test exactly what will ship

Use a separate test host or clean checkout. From the repository root use a second virtual environment so an editable install cannot hide missing files.

```bash
python3 -m venv /tmp/surface-beta1-test
source /tmp/surface-beta1-test/bin/activate
python -m pip install ./installer/dist/surface_cdms-1.1.0b1-py3-none-any.whl
python -m pip check
surface --version
surface verify-package
surface doctor --preflight --parent "$HOME" --port 8080
surface install
```

Use a disposable Ubuntu 22.04 and 24.04 AMD64 target with independent backups. Check a fresh install, a current restore and an older supported restore. Confirm that a new administrator can sign in, existing accounts work and encrypted configuration can be read. Check country branding and fixture behaviour. Exercise cancellation and recovery, and check that retained copies persist. Follow the two docs/testing checklists. The migration test's wx.0002 through wx.0004 are synthetic SQLite operations. They do not upgrade production data.

## 6. Cut the next build

After changing countries or branding, reactivate the developer environment. From the repository root run these commands only when ready for beta 2.

```bash
source installer/.venv/bin/activate
python scripts/version.py --set 1.1.0-beta.2
python scripts/version.py
make -C installer dev
bash scripts/build_installer_wheel.sh
```

The version helper updates VERSION and the project version together. It does not edit the changelog, Git or production. Refresh editable metadata after each change. Review CHANGELOG.md, public instructions, map inputs and git status. If a new country was added, verify its Basemap.geojson is tracked and its six PNGs are present. Check that no real credentials, backups, generated workspaces or local virtual environments are included. Review the production.env.template defaults and application archive before external distribution.

## 7. Share only when ready

For personal tests use the wheel directly. For a team prerelease, commit the reviewed source, record the commit and checksum, create the matching v-prefixed tag against that commit and open a GitHub draft release. Mark it as a pre-release. Attach the wheel, Python source archive and installer/dist/SHA256SUMS. Describe known limitations and tested hosts. The automatically generated GitHub source ZIP is a repository snapshot. It may lack generated artifacts and cannot replace the wheel.

TestPyPI is optional for testing the Python upload path. Use a separate test project configuration and trusted publishing or an appropriately scoped credential. If publishing to PyPI is later approved, upload the exact tested wheel and source archive together. Never upload SHA256SUMS, the inner application tarball or every historical file in dist. Never reuse an already distributed version for changed bytes. GitHub and PyPI releases are independent unless a separate workflow connects them. No upload is part of these scripts.

Once a prerelease exists on the intended package index, request the exact version with `python -m pip install "surface-cdms==1.1.0b1"`. Ordinary pip installs generally prefer stable releases. An explicit version makes it clear which beta was tested. After stable approval release 1.1.0 separately. Test package upgrades and actual SURFACE deployment upgrades as separate operations.

## References

- [SURFACE GitHub releases](https://github.com/NMS-Belize/surface-cdms/releases)
- [Python distribution packaging](https://packaging.python.org/en/latest/tutorials/packaging-projects/)
- [Python version specification](https://packaging.python.org/en/latest/specifications/version-specifiers/)
- [Build isolation](https://build.pypa.io/en/stable/reference/cli.html)
- [GitHub release management](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)
- [TestPyPI](https://packaging.python.org/en/latest/guides/using-testpypi/)
