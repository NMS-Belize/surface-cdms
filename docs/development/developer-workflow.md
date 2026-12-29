# SURFACE CDMS developer workflow

Use this guide to change the installer or application, build the Python package and share a tested release. Run Bash commands from the **repository root** unless a step says otherwise. The examples use the 1.1 release cycle.

| I want to… | Start here |
| --- | --- |
| Adjust the wizard or add a country | [Develop locally](#2-develop-locally) |
| Push my changes to GitHub for review | [Submit a pull request](#4-submit-a-pull-request) |
| Build a new beta, RC or stable version | [Choose a version](#5-choose-a-version) |
| Test the actual wheel | [Test the package](#7-test-the-package) |
| Rehearse an upload | [TestPyPI](#9-rehearse-on-testpypi) |
| Share a tagged release | [GitHub Releases](#10-publish-a-github-release) |
| Make the package available through pip | [PyPI](#11-publish-to-pypi) |
| Clean up after publication | [Remove the build worktree](#remove-the-build-worktree) |

**Preparing Beta 2 on `release/1.1`?** Go to [Review the Beta 2 changes](#review-the-beta-2-changes) if your version files are already updated. Build in section 6 and test in section 7. For a GitHub-only beta, continue to section 10 and then [save the assets and remove the worktree](#remove-the-build-worktree).

**Releasing Beta 1 from a branch you already pushed?** Start at [Create the release branch once](#create-the-release-branch-once). Then follow sections 6, 7 and 10. Skip sections 8, 9 and 11 for a GitHub-only first beta. Finish with [worktree cleanup](#remove-the-build-worktree).

### Quick command reference

From the repository root, create the virtual environment once with `python3 -m venv installer/.venv` and activate it with `source installer/.venv/bin/activate`.

| Goal | Command |
| --- | --- |
| Install the editable CLI and build tools | `make -C installer dev` |
| Refresh the embedded application for local tests | `make -C installer artifact` |
| Edit the wizard | `surface install --dev` |
| Run smoke tests | `make -C installer test` |
| Check version labels | `python scripts/version.py` |
| Set the next version when ready | `python scripts/version.py --set 1.1.0-beta.2` then `make -C installer dev` |
| Create GitHub release files | `make -C installer release` then `(cd installer/dist && sha256sum -c SHA256SUMS)` |
| Remove generated installer distributions and build metadata | `make -C installer clean` |

The build is local. Push reviewed commits using section 4, tag the tested commit and attach the printed files using section 10. Publishing to a Python index is separate.

## 1. Understand the repository

| Path | Purpose |
| --- | --- |
| `surface/` | Deployed application, including the Django API, templates, decoders, workers, Docker Compose and nginx |
| `installer/src/surface_cdms/` | Python CLI, local wizard, installation worker, preflight checks and deployment management |
| `installer/src/surface_cdms/wx_config/` | Wizard templates, static files, country assets, Django apps and Ansible deployment playbooks |
| `scripts/build_surface_artifact.sh` | Makes a compressed snapshot of the application and refreshes its checksum |
| `scripts/build_installer_wheel.sh` | Runs the full installer release target |
| `scripts/version.py` | Keeps the root `VERSION` and `installer/pyproject.toml` in sync |
| `installer/Makefile`, `installer/scripts/` | Developer setup, smoke tests, build checks and Python packaging |
| `installer/MANIFEST.in`, `installer/pyproject.toml` | Distribution contents, Python requirements, metadata and CLI entry point |

The Python project is called `surface-cdms`. Its import package is `surface_cdms`, and its terminal command is `surface`. The wheel carries a snapshot of the application inside it. Installing the wheel gives you the CLI. Running `surface install` opens the separate deployment workflow.

### Follow a wizard request

Paths below start at `installer/src/surface_cdms/`.

| Question | Where to start | Invariant |
| --- | --- | --- |
| What happens after surface install? | cli.py → install.py → wx_playbook/project/wx_configuration.yml | Bootstrap prepares the wizard database and static assets. |
| How is port 52376 managed? | wizard.py, runtime.py | Validate process ownership before replacing an idle wizard. |
| Where is the form? | wx_config/templates/surface_app/configuration.html and wx_config/static/surface_app/js/ | Follow the script tags for the active assets. Translate new visible text in languages.js. |
| What validates user choices? | wx_config/surface_app/forms.py, backups.py, countries.py | Validate on the server even if the browser has already checked. |
| What protects the existing deployment? | preflight.py and wx_config/surface_app/checks.py | Recheck the approved target before shutdown and reservation. |
| What starts the install? | wx_config/surface_app/views.py → tasks.py → utils.py | A single child owns the lock. Closing the browser leaves it running. |
| What actually deploys SURFACE? | wx_config/ansible/surface_app/project/install_surface.yml | Fresh installs load fixtures. Restores use restore_gate.py and skip fixtures. |
| What supplies progress and history? | tasks.py, models.py, config_complete.html, inspection.py | The status API reads structured events. Changing task names may affect progress, hints and completion notices. |
| What protects retained copies? | previous.py, preflight.py, runtime.py | Record identity before moving a directory. Cleanup is explicit. |

The installer uses Django with its own SQLite history. The application uses PostgreSQL. The wizard bootstrap migration command only changes the installer database. Application migrations run in the API image. Never use the installer SQLite database to test application migrations against production.

## 2. Develop locally

### Start or resume a branch

For a new checkout, use Git to preserve executable permissions. The example starts from stable `main`. Once `release/1.1` exists, base 1.1 work on that branch using the commands in section 5.

```bash
git clone https://github.com/NMS-Belize/surface-cdms.git
cd surface-cdms
git switch main
git pull --ff-only origin main
git switch -c feature/installer-polish
```

If you are already on `feature/installer-redesign-update`, stay there and check `git status -sb`. Use focused branch names such as `fix/backup-picker`, `docs/release-guide` or `test/country-assets`.

### Set up the editable installer

Use Python 3.10 or newer, venv, Git, GNU Make and Bash. The supported deployment targets are Ubuntu 22.04 and 24.04 LTS on AMD64. On a new machine install missing prerequisites first.

```bash
sudo apt update
sudo apt install git git-lfs make python3 python3-venv
git lfs install
git lfs pull
```

Create the development environment once. In later terminals, activate the existing environment.

```bash
python3 -m venv installer/.venv
source installer/.venv/bin/activate
make -C installer dev
python -m pip check
python scripts/version.py
make -C installer artifact
surface --version
surface info
surface doctor
surface verify-package
```

`make -C installer dev` uses the installer Makefile. It installs `requirements_dev.txt`, including the editable package and build tools. An editable install reads Python code from the checkout. Restart long-running processes to pick up changes. Rerun the dev target when package metadata or dependencies change.

### Choose the shortest useful test

| Change | Local workflow |
| --- | --- |
| CLI command or validation | Edit the relevant module, rerun the command and test invalid input |
| Wizard CSS, Vue, templates or translations | Use `surface install --dev` and reload the browser. Check English, Spanish and French, then hard-refresh the browser |
| Countries and logos | Follow the country checklist below and run the country smoke test |
| Application code under `surface/` | Test in a development Docker deployment, then rebuild the embedded archive |
| Anything shared with testers | Run the full build in section 6 and test the resulting wheel |

### Installer UI and host options

Use the editable CLI as your ordinary Linux account. The installer asks for sudo separately. Two switches on **Installation** start off. Check the account and settings again on **Summary**. Changing either switch invalidates the previous system checks. The installer never takes these options from an imported environment file or a retry draft.

| Setting | Effect | Default |
| --- | --- | --- |
| Allow Docker without sudo | After successful deployment, add the account running the installer to the local `docker` group and preserve its other groups. Works with new and existing Docker installations. | Leave membership unchanged |
| Application debug mode | Write `SURFACE_DJANGO_DEBUG=True` to the installed `surface/api/production.env` for Django in the API container. | Write `SURFACE_DJANGO_DEBUG=False` |

**Use a disposable development machine for debug mode.** Detailed Django error pages can disclose local variables, source and settings. Keep debug disabled on production or shared installations. The separate `surface install --dev` flag enables live editing of the installer UI only. Either option works independently of the other.

From the installed `surface/` directory, check just the flag and the running Django setting without printing credentials.

```bash
grep '^SURFACE_DJANGO_DEBUG=' api/production.env
sudo docker compose exec -T api python manage.py shell -c 'from django.conf import settings; print(settings.DEBUG)'
```

To disable debug on a development deployment, edit that one assignment to `False` in the installed file. Recreate the services that consume the file during a planned maintenance window and verify the setting again. A process restart alone can retain old container environment values.

**Docker group membership grants root-level access to the host.** Grant it only to trusted administrators. Sign out and back in to refresh group membership. Check with `id -nG` and `docker ps`. Unchecking the switch, reinstalling or uninstalling SURFACE does not revoke existing access. An administrator can revoke it separately with `sudo gpasswd -d USERNAME docker` and terminate old sessions. Use the actual Linux account in place of USERNAME.

The commands `surface containers`, `surface logs`, `surface up`, `surface down` and `surface restart` check local Docker socket access before running. Permission denial prompts for sudo. An unavailable daemon is reported by Docker. Use the existing `--sudo` option to request a hidden prompt explicitly. Avoid passwords in command arguments. Installation, cleanup and uninstallation retain their privilege checks. See [Docker access](https://docs.docker.com/engine/install/linux-postinstall/) and [Django debug guidance](https://docs.djangoproject.com/en/3.2/howto/deployment/checklist/#debug).

### Maintaining Vue and recovery progress

The welcome, setup and progress screens share `wx_config/templates/base.html`. Vue 2.7.16 and Vuetify 2.7.2 are bundled locally. The compiler build supports the templates directly. Use `[[ ... ]]` for Vue expressions and Django's `json_script` for user data. Never interpolate untrusted strings into a compiled template. The icon subset comes from Material Design Icons 7.4.47. No Node build is required to run the installer.

- `setup.js` controls step navigation, system checks and form submission. Django validates the submitted form and rechecks signed choices. Keep credentials out of preflight, logs and summaries.
- `restore.js` manages the compact browser and credential import. `country-map.js` connects Leaflet to the same form state.
- `progress.js` displays worker status, cancellation, recovery and previous installations. Add labels in `languages.js`. Shared styles live in `css/installer.css`.
- `surface_app/tasks.py` saves the selected playbook's named task counts in wizard SQLite before worker launch. Each `surface install --resume` has an independent plan. Count completed or skipped tasks once per planned occurrence and ignore retries and loop items. Reserve 100% for success. Keep `recovery.py` and its allowlist consistent with any playbook changes.
- Wizard startup applies the installer database migration automatically. An idle older wizard needs a restart. Never replace the wizard during an active installation.

Run `make -C installer test` from the repository root. For browser coverage with Playwright and Chromium installed, run `python installer/tests/twilight_smoke.py` in the editable environment. The browser suite intercepts deployment requests. Verify real Linux group changes and a paused restore separately on a disposable Ubuntu VM.

### Live wizard development

Activate the editable environment and run `surface install --dev`. To switch an existing idle wizard into development mode, use `surface install --override --dev`. Restarting discards any unsubmitted settings. To return to normal mode use `surface install --override`.

| Edit | What happens in development mode |
| --- | --- |
| HTML, CSS, JavaScript or translations | Save, then refresh the browser. Django reads templates from source and WhiteNoise checks static files per request |
| Installer Python files | The idle wizard checks the source every second and restarts in the same process. Wait briefly, then refresh. Avoid submitting a form while saving Python |
| CLI startup, Ansible or package metadata | Restart the wizard explicitly. Rerun `make -C installer dev` for package metadata changes |
| Main application under `surface/` | Follow the application workflow below. Wizard reload has no effect on Docker |

Use a development checkout for this mode. The wizard stays on loopback with Django debug pages disabled. Reloads respect the installation lock, stop after submission and keep the original one-hour credential deadline. If a Python syntax error stops startup, correct the source and start the wizard again. This mode does not refresh browser tabs automatically.

### How normal wizard startup works

Both `make -C installer dev` from the repository root and `python -m pip install -e .` from `installer/` install the CLI in editable mode. The Make target reads `installer/requirements_dev.txt`, whose first line is `-e .`. It also installs the development tools. Choose the Make target for a full development environment.

Editable mode tells Python where to find the source. A new CLI invocation can read a saved edit, while an already running wizard can keep using its earlier code and assets.

| Changed file | Why an open wizard may look unchanged |
| --- | --- |
| Python or Django HTML template | `install.py` launches Django with `--noreload`. The process stays alive and rendered pages may reuse cached templates |
| CSS, JavaScript, translations or images | The startup playbook runs `collectstatic`. WhiteNoise serves the collected copies under `~/.surface-cdms/static/`. A hard refresh alone cannot update those copies |
| Text displayed by Vue | A translation in `languages.js` can supply the visible label even after you edit the HTML |

**In normal mode**, edit the source under `installer/src/surface_cdms/wx_config/templates/` or `installer/src/surface_cdms/wx_config/static/`. Leave the collected copies alone. Save a batch of changes, then follow these steps.

1. Run `surface stop-wizard --check` to verify the listener. Wait for any installation to finish. Restarting an idle wizard discards unsubmitted form settings.
2. If the wizard is already running and idle, run the following command. If it is stopped, use `surface install` instead.

```bash
surface install --override
```

3. Open the URL printed by the CLI and hard-refresh with Ctrl+Shift+R on Linux or Cmd+Shift+R on macOS. Reopen the relevant step and check the selected language.

`--override` is an alias for `--restart-wizard`. It restarts the idle installer and runs the startup steps again. You can leave the deployed application running. There is no need to recreate the virtual environment, reinstall the package or rebuild the wheel for every text change.

If the old text persists, check which checkout the current shell is using.

```bash
command -v surface
python -m pip show surface-cdms
python -c "import surface_cdms; print(surface_cdms.__file__)"
```

Look for the active checkout under `Editable project location` and confirm that the executable belongs to `installer/.venv/bin/`. Check the browser's Network panel for the actual script or stylesheet being served.

### Add a country or replace branding

Work under `installer/src/surface_cdms/wx_config/static/surface_app/`. Use the same three-letter country code throughout.

1. Update `spatial_analysis/countries.json` and `spatial_analysis/spatial_analysis_coords.json`. Check the map bounds, centre, zoom and time zone.
2. Add the basemap and shape image under `spatial_analysis/ISO3_spatial_analysis/` and the matching data under `fixtures/ISO3_fixtures/`. Replace `ISO3` with the country code.
3. Supply `logo.png`, `logo_stripped.png`, `circle_logo_small.png`, `flag.png`, `agency.png` and `org_logo.png` in `branding/ISO3/`. Keep the two permanent footer logos unchanged.
4. Run `(cd installer && python tests/country_smoke.py)`. Preview the map, defaults, logos and browser tab icon. Check that Git includes the new GeoJSON files and PNGs.
5. Confirm a fresh (new) installation copies the selected files directly into `surface/api/static/images/branding/` without an extra country folder. Existing default images should remain intact.

### Develop the main application inside the Git checkout

This workflow lets Git track application files while Docker runs them. Use a dedicated development clone on a test machine. The repository's `.git/` stays in the parent directory, so Git can compare the deployed files with the tracked paths even if the installer recreates the entire `surface/` directory.

| Purpose | Example path |
| --- | --- |
| Repository root and parent directory entered in the wizard | `/home/eltech/surface-cdms` |
| Deployment directory created by the installer | `/home/eltech/surface-cdms/surface` |
| API source edited on the host | `/home/eltech/surface-cdms/surface/api` |
| Same API source inside the API and worker containers | `/surface` |

**First installation in a fresh clone**

1. Complete the editable setup above. Run `make -C installer artifact` **while the original source directory is still present**. The installer needs this snapshot to recreate the application. Confirm `surface verify-package` succeeds.
2. Start `surface install`. Before running the destination checks, open another terminal in the repository root and inspect the original directory.

```bash
git status --short --untracked-files=all -- surface/
git status --short --ignored -- surface/
```

3. Continue only for a clean, freshly cloned source directory. If it contains work in progress, runtime data or a previous live deployment, stop and review it first. Move the original directory outside the checkout to free the destination and keep a recovery copy.

```bash
backup_dir=$(mktemp -d "$HOME/surface-source.XXXXXXXX") &&
  mv -- surface "$backup_dir/surface" &&
  printf 'Original source saved in %s\n' "$backup_dir/surface"
```

4. In the wizard, choose the **repository root** as the parent. The installer appends `surface` automatically. Confirm the proposed destination ends in `surface-cdms/surface`. Entering the child directory would add a second `surface` component.
5. Complete the installation. Git may temporarily report deletions between moving the directory and extracting the archive. Never stage that intermediate state. Keep the original copy until you have verified the result.
6. Before editing, inspect the baseline so you can distinguish files generated by deployment from your changes.

```bash
git status --short --untracked-files=all -- surface/
git diff --stat -- surface/
git diff --summary -- surface/
surface containers
```

The supplied Compose configuration mounts `./api:/surface` into the API and worker containers. Changes to those host files are visible inside the containers. Refresh the browser for frontend changes and restart the affected development services when Python modules or cached templates need reloading. Use `surface restart` if the whole development deployment can be interrupted. The wizard's `--override` option only refreshes the installer.

**Stage changes selectively.** For example, after editing the export template, review the exact hunks and the complete staged diff.

```bash
git diff -- surface/api/wx/templates/wx/data_export.html
git add -p -- surface/api/wx/templates/wx/data_export.html
git diff --cached --stat
git diff --cached
```

For a new file, review its contents and stage its exact path. Avoid `git add .`, `git add -A` and blanket staging of `surface/`. Pay special attention to generated configuration, selected country assets, local credentials, backups, database files and permission changes.

**Protect the development checkout.** Reinstalling can move this directory. Uninstalling can delete it and Docker volumes. Commit or separately back up your work before either operation. Avoid a blanket `git restore -- surface/` on a working deployment as it can discard edits or overwrite generated configuration.

**Build releases from a clean checkout.** Selective Git staging controls what goes into a commit. The artifact builder reads files directly from disk, including some untracked or ignored files. Push the reviewed changes, then use a separate clean clone of the tested commit for section 6. This keeps local runtime files out of the distributable archive. Use a deployment outside the repository for testing the finished wheel.

### Prepare existing data for new constraints

**Whenever we introduce a new database constraint, we should include a data migration that prepares existing production databases for that constraint wherever a safe, deterministic correction exists.**

- Check representative backups for duplicates, NULLs and values outside the new limits. A fresh install can pass even when an upgrade fails.
- Run the correction before the constraint. Use historical models from `apps.get_model` and the database alias from `schema_editor.connection`. Freeze known mappings in the migration. Preserve primary keys, observations and local customisations.
- Keep ambiguous changes out of shared migrations. For example, `wx.0090` corrects known variable labels. Station names and aliases must each be globally unique under `wx.0093`. Review local station conflicts with the operator because manual imports use those labels.
- Test on PostgreSQL with a fresh database, an older backup, already-correct rows and unresolved conflicts. Check rollback, retry and preservation of existing links. Never fake a failed constraint or replay initial fixtures on a restored database.
- Document recovery steps in the pull request. A migration already recorded as applied will not run again. Use a follow-up migration for upgrades that also need to update already-migrated databases.

## 3. Test the affected workflows

### Demo mode and application settings

The wizard writes `SURFACE_IS_DEMO=True` for Demo and `False` for fresh (new) installations and restores. The application reads this flag in `surface/api/tempestas_api/settings.py`. Parse the value as a boolean. Keep `SURFACE_DJANGO_DEBUG` independent. Confirm the effective value for each installation type without printing the full environment file.

- On a disposable host, test Demo with debug off. Confirm the wizard skips country setup, uses the world map and UTC, loads the Demo fixtures and shows the Demo restriction page where intended.
- Test a normal installation with debug on in development. Check that Demo restrictions remain off. Verify restricted API operations separately from page rendering.
- After changing application code, including `settings.py`, rebuild the archive. Editing the installer in place does not refresh the application inside a previously built wheel.

### Installer and deployment checks

The env/production.env.template under the Ansible project is a package input. Use placeholders only. The wizard writes a private runtime production.env per run. Do not log form bodies, Runner payloads or encoded account values. Base64 is reversible. Add only known-safe diagnostic phrases to tasks.py. Never commit a real environment file.

Run `make -C installer test` from the repository root. The SUCCESS, FAILURE, TIMEOUT and CANCELLED cases are intentional. The uninstall test uses a fake deployment in a temporary directory. Run `python installer/tests/wizard_restart.py` separately with port 52376 free. Browser coverage is in `installer/tests/twilight_smoke.py` and needs Playwright plus Chromium. These checks do not prove that a real database can be upgraded. Follow the repository's docs/testing checklists on disposable Ubuntu hosts.

```bash
make -C installer test
```

The smoke tests simulate failures, timeouts, cancellations and uninstall. Check the final exit status. A simulated failure reported as expected is a passing case. Use an isolated test deployment for real lifecycle checks.

| Area | What to verify |
| --- | --- |
| Models and migrations | Review and commit required Django migrations. Test both an empty database and an older supported backup. Check existing records after the migration |
| Backup restore | Check local and FTP selection, imported settings, encrypted data and administrator login. Confirm compatible migrations run and initial and country fixtures are skipped. Review new reference data manually |
| Station metadata and permissions | Create, edit, cancel and test protected operations with different user roles |
| Decoders, QC and summaries | Ingest representative readings, verify flags and inspect hourly and daily totals |
| Exports, backups and WIS2Box | Open generated files, test recovery and check publish and cleanup tasks |
| Installer lifecycle | Check progress after reopening the browser, cancellation, retry, previous installations and explicit cleanup |

The wizard has its own SQLite history and background process. The main application uses PostgreSQL and Celery. For task changes, verify the correct queue, registration, results, error handling and worker logs. Replace the service name with the relevant worker from the deployed Compose file.

```bash
surface containers
surface logs celery_worker_ingest --tail 100
```

Use the [installation lifecycle checklist](../testing/install-lifecycle-smoke-test.md) and [application validation checklist](../testing/surface-application-validation-test.md). Reserve restart, down, uninstall and cleanup tests for disposable deployments. Uninstall can remove the installation directory and Docker volumes even when images are retained.

## 4. Submit a pull request

Write small, focused changes. Use meaningful names and explain non-obvious decisions in comments. Review the diff before staging. Stage new files by their exact paths after checking their contents.

```bash
git status --short
git diff --stat
git diff --summary -- surface/
git add -p -- installer/
git diff --cached --check
git diff --cached
```

The merge example below assumes the release branch already exists. For the original installer branch before Beta 1, use `git merge origin/main` instead and follow section 5 after pushing. The example stages selected edits to tracked installer files. Use `git add -- path/to/new-file` for each reviewed new file, substituting its actual path. Keep credentials, environment files, database dumps, local histories, virtual environments and generated distributions out of the commit.

```bash
git commit -m "Refine installer layout and country selection"
git fetch origin
# Use origin/main for changes targeting stable main.
git merge origin/release/1.1
```

Resolve conflicts, run the relevant checks again and confirm the current branch before pushing.

```bash
git branch --show-current
git push -u origin HEAD
```

Open a pull request into `release/1.1` for 1.1 development. Reserve the release branch’s pull request into `main` for stable approval. Later commits on the same branch can use `git push`. This updates the branch on GitHub. Tags and downloadable releases are separate steps.

### Pull request template

```md
## Summary
Describe the problem and the change.

## Scope
- [ ] Installer or packaging
- [ ] Application or migrations
- [ ] Countries or branding
- [ ] Documentation or tests

## Verification
List commands, tested Ubuntu versions, relevant user roles and outcomes.
Attach screenshots or redacted logs when useful.

## Review notes
Describe migration risks, new dependencies and anything still untested.
```

Reviewers should check correctness, edge cases, readability, security, documentation and packaging impact. Resolve required changes and confirm the checks pass before merging. Delete the feature branch after merging if it is no longer needed.

## 5. Choose a version

Use one number for the application snapshot and installer. GitHub tags take a leading `v`. Python uses [PEP 440](https://packaging.python.org/en/latest/specifications/version-specifiers/) to order prereleases before the corresponding stable release.

| Stage | Root VERSION | GitHub tag | Python version |
| --- | --- | --- | --- |
| Initial beta | 1.1.0-beta.1 | v1.1.0-beta.1 | 1.1.0b1 |
| Countries and application updates | 1.1.0-beta.2 | v1.1.0-beta.2 | 1.1.0b2 |
| Feature-complete candidate | 1.1.0-rc.1 | v1.1.0-rc.1 | 1.1.0rc1 |
| Corrected candidate | 1.1.0-rc.2 | v1.1.0-rc.2 | 1.1.0rc2 |
| Stable | 1.1.0 | v1.1.0 | 1.1.0 |
| Maintenance fix | 1.1.1 | v1.1.1 | 1.1.1 |

Use a new beta while adding features. Move to an RC once the scope is settled. If a shared build changes, issue a new number. For future releases, a compatible feature could become 1.2.0 and a breaking interface change could become 2.0.0.

### Branch policy for 1.1

| Branch | Purpose | Pull request destination |
| --- | --- | --- |
| `feature/installer-redesign-update` | Starting point for Beta 1 | Create `release/1.1` at the reviewed commit |
| `feature/*` and `fix/*` for 1.1 | Country additions, application work and fixes | `release/1.1` |
| `release/1.1` | One integration branch for every 1.1 beta and RC | `main` after approval |
| `main` | Stable releases | Tag the approved stable commit here |

Each tag preserves a single tested commit. The branch advances with development. Beta 1 can be published while `main` stays on the previous stable release. Use a separate clean clone for branch operations if your usual checkout contains a live deployment.

### Create the release branch once

From the repository root, confirm the intended remote and check for an existing branch.

```bash
git remote -v
git fetch origin --tags
git status -sb
git branch -a --list 'release/1.1' 'remotes/origin/release/1.1'
```

If the branch already exists, skip creation. Switch to it with `git switch release/1.1` or, for a remote-only branch, `git switch --track origin/release/1.1`. If Beta 1 was already published, leave its tag alone and move to the next beta.

For the first release only, start with a clean checkout. Inspect the last commit and confirm it includes the latest installer changes.

```bash
git switch feature/installer-redesign-update
git pull --ff-only origin feature/installer-redesign-update
git log -1 --oneline
git switch -c release/1.1
git push -u origin release/1.1
```

Check `VERSION` and `installer/pyproject.toml`. If they already say `1.1.0-beta.1` and `1.1.0b1`, skip the version change. Confirm the changelog is current and **go directly to section 6**. If needed, use the version procedure below with the intended label before building.

### Prepare Beta 2 and later betas

If your changes are already on `release/1.1`, skip the feature branch example. After publishing Beta 1, return to your primary checkout. Start each change from the latest release branch.

```bash
git switch release/1.1
git pull --ff-only origin release/1.1
git switch -c feature/country-branding
```

Develop and test the change, then follow section 4. Set the pull request base to `release/1.1`. Repeat with a separate branch for application changes. Once the planned changes have merged, return to the release branch.

```bash
git switch release/1.1
git pull --ff-only origin release/1.1
source installer/.venv/bin/activate
python scripts/version.py --set 1.1.0-beta.2
make -C installer dev
python scripts/version.py
surface --version
python -m pip show surface-cdms
git diff -- VERSION installer/pyproject.toml
```

If the primary checkout has no virtual environment yet, create it as described in section 2. Expect `Repository 1.1.0-beta.2 | Python 1.1.0b2 | Git tag v1.1.0-beta.2`. Edit `CHANGELOG.md` to describe changes since Beta 1, supported countries, migration notes and limitations. Review the diff before committing.

### Review the Beta 2 changes

If you already updated the version, continue here. Confirm the changelog date before tagging. Any change to the changelog after building requires a new build from the final commit.

```bash
git status -sb
git fetch origin --tags
git log --oneline v1.1.0-beta.1..HEAD
git diff --stat v1.1.0-beta.1..HEAD
git diff --check
git diff -- VERSION installer/pyproject.toml CHANGELOG.md surface/api/tempestas_api/settings.py docs/development/developer-workflow.md
```

The tag comparison covers committed changes. Review local edits separately. Confirm the checkout is on `release/1.1` and has no unexpected remote changes before proceeding. For this beta, include the Demo setting and this guide if changed. Adapt the file list for later releases. Check that the application parses the string `False` as false.

```bash
git add -- VERSION installer/pyproject.toml CHANGELOG.md
git add -- surface/api/tempestas_api/settings.py docs/development/developer-workflow.md
git diff --cached --check
git diff --cached --stat
git diff --cached
git commit -m "Prepare SURFACE CDMS 1.1.0-beta.2"
git push origin release/1.1
```

If branch protection requires review, do the version edit on a short-lived branch and merge its pull request into `release/1.1` first. Repeat sections 6, 7 and 10 for each new beta. Use section 8 to test upgrading the CLI from the previous beta.

### Move from beta to release candidate

When features are complete, freeze the scope and repeat the version procedure on `release/1.1` using `python scripts/version.py --set 1.1.0-rc.1`. Update the commit message and changelog accordingly. Test, tag and publish the RC as a prerelease. Route fixes into the same release branch. If a fix changes a distributed candidate, increment to `1.1.0-rc.2` and repeat. Preserve all previous tags.

### Approve and merge the stable release

1. After candidate approval, reconcile any recent changes from `main` through review. Test the combined code and issue another RC if behaviour changed.
2. On the release line, set `python scripts/version.py --set 1.1.0`, refresh the editable environment with `make -C installer dev`, check `python scripts/version.py`, and finalize the changelog. Commit and push the stable version files using the procedure above.
3. On GitHub, open a pull request with **base** `main` and **compare** `release/1.1`. Include the approved RC tag, test results and upgrade notes. Review any differences from the RC. Merge after checks and review pass.
4. Fetch the merged result. Compare it with the merge result on GitHub, especially if another change landed on `main`.

```bash
git switch main
git pull --ff-only origin main
git log -1 --oneline
python scripts/version.py
```

Build and retest the merged commit using section 6. Confirm `VERSION` is `1.1.0` and the build commit matches the approved result. Tag that tested commit as `v1.1.0`. Leave the prerelease checkbox clear. Publish to PyPI only when approved. Keep the release branch if maintenance work is planned.

## 6. Build the release

### Create a clean build worktree

Use a new Bash terminal in the primary checkout. A detached worktree shares Git history and tags with the original checkout while providing separate files. It keeps ignored runtime configuration and uncommitted changes out of the archive. Check the remote commit before proceeding.

```bash
REPO=$(git rev-parse --show-toplevel)
cd "$REPO"
git fetch origin --tags
SOURCE=origin/release/1.1
git log -1 --oneline "$SOURCE"
git worktree list
```

For **stable only**, set `SOURCE=origin/main` and check `git log -1 --oneline "$SOURCE"` again. If the tip has advanced, select the approved commit by its full hash instead. Confirm you have the expected source before building.

```bash
SOURCE_COMMIT=$(git rev-parse "$SOURCE^{commit}")
BUILD_DIR="$(dirname "$REPO")/surface-beta-build"
git worktree add --detach "$BUILD_DIR" "$SOURCE_COMMIT" &&
  cd "$BUILD_DIR"
git status -sb
git rev-parse HEAD
git ls-files .github/workflows/
```

Stop if the worktree already exists or the printed hash differs from `$SOURCE_COMMIT`. A detached HEAD is expected. Review any tag or release automation before publishing. Do not start a SURFACE deployment inside this temporary worktree.

### Verify the map files

From the build worktree, run the following. Stop if either command fails.

```bash
git lfs pull
git lfs fsck
git status --short
```

Check that the working tree is clean. A clean Git status alone cannot establish that the GeoJSON files contain map data. Check for Git LFS pointers and malformed maps before packaging.

```bash
python - <<'CHECK_MAPS'
import json
from pathlib import Path

base = Path("installer/src/surface_cdms/wx_config/static/surface_app")
maps = sorted(base.rglob("*.geojson"))
if not maps:
    raise SystemExit("No GeoJSON files found")
for path in maps:
    with path.open(encoding="utf-8-sig") as stream:
        if stream.read(64).startswith("version https://git-lfs.github.com/spec/"):
            raise SystemExit(f"Run git lfs pull and recheck {path}")
        stream.seek(0)
        try:
            json.load(stream)
        except ValueError as exc:
            raise SystemExit(f"{path}: {exc}")
print(f"Read {len(maps)} GeoJSON files")
CHECK_MAPS
```

### Build and verify

Stay in the build terminal for sections 6–11. Create a fresh virtual environment here even if the primary checkout already has one.

```bash
python3 -m venv installer/.venv
source installer/.venv/bin/activate
make -C installer dev
python scripts/version.py
make -C installer release
(cd installer/dist && sha256sum -c SHA256SUMS)
```

Stop if any command fails. The release target checks the tools, rebuilds the application archive and checksum, runs smoke tests, builds both Python distributions in temporary staging, compares their contents and runs strict Twine metadata checks.

### Verify the application snapshot

A successful editable installation does not prove the wheel contains your changes. Check the embedded archive against the reviewed application source. Stop on any error or if the Demo setting is absent.

```bash
ART=installer/src/surface_cdms/artifacts
APP="surface-app-v$(cat VERSION).tar.gz"
(cd "$ART" && sha256sum -c SHA256SUMS)
cmp "dist/$APP" "$ART/$APP"
SETTINGS=surface/api/tempestas_api/settings.py
grep -n SURFACE_IS_DEMO "$SETTINGS"
tar -xOzf "$ART/$APP" "$SETTINGS" | cmp - "$SETTINGS"
git status --short
```

The checksum must pass and both `cmp` commands should be silent. The comparison verifies the packaged settings file. Section 7 tests the setting at runtime.

### Finalize the release commit

```bash
git ls-files -- "$ART"
git status --short -- "$ART"
```

If the archive and manifest are already current, or the project deliberately excludes generated files from Git, skip the archive commit. If Git tracks the Beta 1 archive, expect its deletion, the addition of the Beta 2 archive and a changed manifest. Review these paths before continuing. Never stage either `dist/` directory. If the new archive is ignored unexpectedly, stop and check the repository policy.

For the **Beta 1 to Beta 2 transition only**, use a temporary branch in the build worktree so the commit remains reachable. Change the branch name, filenames and version for later releases.

```bash
git switch -c build/1.1.0-beta.2
git add -- "$ART/surface-app-v1.1.0-beta.1.tar.gz" "$ART/$APP" "$ART/SHA256SUMS"
git diff --cached --name-status
git diff --cached --stat
```

If only the expected archive changes are staged, commit and rebuild.

```bash
git commit -m "Bundle the SURFACE 1.1.0-beta.2 application"
make -C installer release
(cd installer/dist && sha256sum -c SHA256SUMS)
git status --short
```

If rebuilding changes tracked files again, stop and investigate. Repeat the snapshot checks above. Once the tree is clean, record the commit for **every** release, even if no archive commit was needed.

```bash
RELEASE_COMMIT=$(git rev-parse HEAD)
git show -s --oneline "$RELEASE_COMMIT"
```

### Choose the build command

| Command from the root | When to use it |
| --- | --- |
| `make -C installer check-build` | Diagnose missing build dependencies |
| `make -C installer artifact` | Refresh the application archive for local development |
| `make -C installer package` | Test and package the existing archive when only the installer changed |
| `make -C installer release` | Rebuild everything for a shared version |

The package target cannot detect application edits made since the last archive. Use the full release target for the final build. Neither command publishes anything.

### What gets copied automatically?

`make -C installer artifact` creates the application archive and its adjacent `.sha256` file under the root `dist/`. It copies the archive to `installer/src/surface_cdms/artifacts/`, writes the same checksum there as `SHA256SUMS` and verifies it. No manual move is required. This step alone creates no Python distributions.

`make -C installer release` includes that step. For GitHub use only the three printed files under `installer/dist/`.

### Identify the files

| Beta 2 output | Use |
| --- | --- |
| `dist/surface-app-v1.1.0-beta.2.tar.gz` | Application snapshot also copied into the installer's artifacts directory |
| `installer/dist/surface_cdms-1.1.0b2-py3-none-any.whl` | Installable Python wheel with the embedded application |
| `installer/dist/surface_cdms-1.1.0b2.tar.gz` | Python source distribution, also called the sdist |
| `installer/dist/SHA256SUMS` | Checksums for the wheel and sdist |

### Select and verify the exact build

Keep the following variables in the same Bash terminal through publication. On a new terminal, restore the recorded commit and paths for the tested release. Run from the repository root. These commands derive both version spellings from the checkout.

```bash
TAG="v$(cat VERSION)"
PYVER=$(sed -n 's/^version = "\(.*\)"$/\1/p' installer/pyproject.toml)
DIST="$PWD/installer/dist"
WHEEL="$DIST/surface_cdms-$PYVER-py3-none-any.whl"
SDIST="$DIST/surface_cdms-$PYVER.tar.gz"
printf '%s\n' "$RELEASE_COMMIT" "$TAG" "$PYVER" "$WHEEL" "$SDIST"
(cd "$DIST" && sha256sum -c SHA256SUMS)
python -m twine check --strict "$WHEEL" "$SDIST"
surface verify-package
```

Confirm both checksum lines show **OK** for the chosen version. Record the full commit hash and keep the two files and their manifest together outside the checkout before building again. The next build replaces the manifest and older distributions can remain in the directory. Avoid wildcard uploads such as `dist/*`.

## 7. Test the package

An editable install can hide missing templates or assets. Test the built wheel in a fresh virtual environment outside the repository. The subshell below leaves your developer environment active when it finishes.

```bash
TEST_DIR=$(mktemp -d)
(
  set -e
  python3 -m venv "$TEST_DIR/venv"
  source "$TEST_DIR/venv/bin/activate"
  cd "$TEST_DIR"
  python -m pip install "$WHEEL"
  python -m pip check
  command -v surface
  surface --version
  surface verify-package
  surface info
)
```

The command path should point inside the test environment. Check the reported version against section 5. A virtual environment isolates Python packages only. It shares the host's Docker services, filesystem and user-level SURFACE history.

### Test a real deployment

On a disposable Ubuntu test host, copy the wheel, sdist and manifest into an empty directory. Run the following there, substituting the actual wheel filename.

```bash
sha256sum -c SHA256SUMS
python3 -m venv .venv
source .venv/bin/activate
python -m pip install ./surface_cdms-1.1.0b2-py3-none-any.whl
surface verify-package
surface doctor --preflight --parent "$HOME" --port 8080
surface install
```

Review the destination and any replacement warnings before approving. Test Fresh, Restore and Demo separately. Check the Demo restrictions and normal access as described in section 3. Check login, country assets, worker status and migration results. Record what was tested on Ubuntu 22.04 and 24.04. A successful Python build alone cannot establish that Docker deployment works.

### Publish the tested commit to the release branch

If `RELEASE_COMMIT` equals `SOURCE_COMMIT`, the worktree used the already pushed source. Otherwise, after tests pass, review the new commit. For a beta or RC with direct push permission, use the build terminal to fast-forward the remote release branch.

```bash
git fetch origin
git log --oneline "$SOURCE_COMMIT..$RELEASE_COMMIT"
git diff --stat "$SOURCE_COMMIT" "$RELEASE_COMMIT"
git rev-parse origin/release/1.1
printf 'Expected starting commit %s\n' "$SOURCE_COMMIT"
```

Only proceed if the two starting hashes match. If the remote moved, review the changes and rebuild from the approved commit. Never force the push.

```bash
git push origin "$RELEASE_COMMIT:refs/heads/release/1.1"
```

For protected branches, push the temporary branch and open a pull request into the release branch. For stable releases, prepare tracked artifacts before merging to `main` and verify them again on the merged commit. If review or merging changes the commit hash, repeat sections 6 and 7 in a new worktree from the approved commit. Later, update the clean primary checkout with `git pull --ff-only` on `release/1.1`.

## 8. Upgrade an existing tester's CLI

In the environment containing beta 1, install the new file after any running installation completes. Close the idle wizard before changing versions.

```bash
python -m pip install --upgrade ./surface_cdms-1.1.0b2-py3-none-any.whl
python -m pip check
surface --version
surface verify-package
```

For an existing pipx installation, use `pipx upgrade surface-cdms` for a published stable upgrade. Check `command -v surface` if multiple installations exist.

The Python upgrade changes the CLI and the embedded application available for the next deployment. The running application and PostgreSQL data remain in place. Plan a separate deployment with verified backups and the matching settings file. Routine package testing never requires `surface uninstall`.

## 9. Rehearse on TestPyPI

TestPyPI is a separate public package index. It has separate accounts, permissions and tokens. The project name may already belong to someone else there. Confirm ownership before uploading. Keep a build local if its contents are private.

### Set up publishing access

1. Sign in to [TestPyPI](https://test.pypi.org/account/login/) and [PyPI](https://pypi.org/account/login/) separately. Verify email, configure two-factor authentication and confirm maintainer access to the relevant project on each service.
2. Create a token under [TestPyPI account settings](https://test.pypi.org/manage/account/token/). Scope it to `surface-cdms` where possible. A first upload to a new project may require an account-wide token. Replace that token with a project-scoped one after creation and revoke the broad token.
3. Store tokens in a password manager. Use the literal username `__token__` and paste the entire matching token, including `pypi-`, at Twine's password prompt. Never put a token in a command, Git commit, screenshot or release note.
4. Check the actual wheel, sdist and embedded archive for credentials, private dumps and local configuration. Review `production.env.template` too. A successful metadata check cannot detect every secret.

### Upload the tested pair

Use the development terminal from section 6. Check that no stale Twine credentials are configured for another account. The explicit URL selects the test service.

```bash
(cd "$DIST" && sha256sum -c SHA256SUMS) &&
python -m twine upload --repository-url https://test.pypi.org/legacy/ \
  --username __token__ "$WHEEL" "$SDIST"
```

Open [the TestPyPI project](https://test.pypi.org/project/surface-cdms/) and check the version, description, filenames and SHA-256 values. Only the two Python distributions go to Twine.

### Verify the download

TestPyPI may lack runtime dependencies. Download only the exact wheel from TestPyPI, compare it byte for byte with the tested file, then install that local download with dependencies from PyPI.

```bash
(
  set -e
  CHECK_DIR=$(mktemp -d)
  python3 -m venv "$CHECK_DIR/venv"
  source "$CHECK_DIR/venv/bin/activate"
  cd "$CHECK_DIR"
  python -m pip download --no-cache-dir --no-deps --only-binary=:all: \
    --index-url https://test.pypi.org/simple/ "surface-cdms==$PYVER"
  DOWNLOADED="$CHECK_DIR/$(basename "$WHEEL")"
  cmp "$WHEEL" "$DOWNLOADED"
  python -m pip install --index-url https://pypi.org/simple/ "$DOWNLOADED"
  python -m pip check
  surface --version
  surface verify-package
)
```

A successful `cmp` is silent. If verification fails, stop and investigate before sharing. TestPyPI does not automatically transfer files to PyPI.

## 10. Publish a GitHub release

A branch push shares commits. A tag identifies a specific commit. A GitHub release adds notes and downloadable files to a tag. Check for an existing tag locally and on GitHub before creating one.

```bash
git fetch origin --tags
git remote -v
git status --short
git show -s --oneline "$RELEASE_COMMIT"
git branch -r --contains "$RELEASE_COMMIT"
git status --short
git rev-parse HEAD
printf 'Tag %s at %s\n' "$TAG" "$RELEASE_COMMIT"
(cd installer/dist && sha256sum -c SHA256SUMS)
git tag --list "$TAG"
git ls-remote --tags origin "refs/tags/$TAG"
```

For Beta 2, expect `v1.1.0-beta.2` and `origin/release/1.1` in the branches containing the commit. For stable, require `origin/main`. Check that HEAD matches the recorded release commit and the working tree is clean. Confirm the remote is the intended repository, the tested commit has been pushed and both tag queries are empty. If a tag already exists, verify where it points. Reuse it only for the same intended release. Never force-move a published tag.

```bash
git tag -a "$TAG" "$RELEASE_COMMIT" -m "SURFACE CDMS $TAG" &&
  git push origin "refs/tags/$TAG"
git rev-parse "$TAG^{commit}"
```

The printed hash should equal the one recorded in section 6. Pushing only the named tag avoids publishing unrelated local tags.

1. Open [SURFACE CDMS releases](https://github.com/NMS-Belize/surface-cdms/releases) and choose **Draft a new release**.
2. Select the existing tag, for example `v1.1.0-beta.2`. Give it a clear title such as **SURFACE CDMS 1.1.0 Beta 2**.
3. Summarize the changes, supported countries, tested systems, install command, restoration behaviour and known issues. Include the tested commit and identify any tests still pending.
4. Attach the exact wheel, Python sdist and `installer/dist/SHA256SUMS`. GitHub's generated source archives are repository snapshots and may omit generated assets.
5. Select **This is a pre-release** for betas and RCs. Keep it off for an approved stable version. Save a draft for review, then publish when ready.
6. Download the three assets into an empty directory and run `sha256sum -c SHA256SUMS`. Confirm the release points to the tested tag.

For a GitHub-only beta, skip section 11 and [clean up the worktree](#remove-the-build-worktree). A GitHub release does not itself publish to PyPI unless repository automation does so.

## 11. Publish to PyPI

Use this step when public Python distribution is approved. Check [the existing project](https://pypi.org/project/surface-cdms/) and any publishing automation first. If a workflow already uploaded this version, verify it instead of uploading again.

For stable publication, use the verified files built from the approved merge on `main`. Renaming an RC wheel leaves the old version in its metadata.

Create a separate project-scoped token in [PyPI account settings](https://pypi.org/manage/account/token/). Use the production token at the prompt. Upload the exact files tested for this version. A beta upload to this endpoint is public even though pip usually prefers stable versions.

```bash
printf '%s\n' "$TAG" "$WHEEL" "$SDIST"
(cd "$DIST" && sha256sum -c SHA256SUMS) &&
python -m twine check --strict "$WHEEL" "$SDIST" &&
python -m twine upload --repository-url https://upload.pypi.org/legacy/ \
  --username __token__ "$WHEEL" "$SDIST"
```

Check the public project page and compare both file hashes to the manifest. Verify a fresh (new) installation from the published index.

```bash
(
  set -e
  PUBLIC_DIR=$(mktemp -d)
  python3 -m venv "$PUBLIC_DIR/venv"
  source "$PUBLIC_DIR/venv/bin/activate"
  cd "$PUBLIC_DIR"
  python -m pip install --no-cache-dir --index-url https://pypi.org/simple/ \
    "surface-cdms==$PYVER"
  python -m pip check
  surface --version
  surface verify-package
)
```

After publication, users can select a release with pip.

| Goal | Command |
| --- | --- |
| Latest compatible stable release | `python -m pip install --upgrade surface-cdms` |
| Specific published beta | `python -m pip install "surface-cdms==1.1.0b2"` |
| Allow prereleases during upgrade | `python -m pip install --upgrade --pre surface-cdms` |
| Pin the approved stable release | `python -m pip install "surface-cdms==1.1.0"` |

Pin the exact version for reproducible tests. The `--pre` flag permits newer candidates too.

## Remove the build worktree

Use these steps after each beta, RC or stable release once you have verified the uploaded assets and finished any planned index uploads. Worktree removal can discard ignored files, including the virtual environment and distributions. Preserve the tested files first.

```bash
ARCHIVE="$HOME/surface-release-assets/$TAG"
mkdir -p "$HOME/surface-release-assets"
mkdir "$ARCHIVE" &&
  cp "$WHEEL" "$SDIST" "$DIST/SHA256SUMS" "$ARCHIVE/" &&
  printf '%s\n' "$RELEASE_COMMIT" > "$ARCHIVE/commit.txt" &&
  (cd "$ARCHIVE" && sha256sum -c SHA256SUMS)
git -C "$BUILD_DIR" status --short --ignored
```

Continue only after both hashes pass. If the archive directory exists, check its contents before choosing a fresh destination. Keep any work you need outside the temporary directory. If the builder changed tracked generated files, review those exact paths with `git diff` and resolve them in the disposable checkout before removal.

```bash
deactivate
cd "$REPO" &&
  git worktree remove "$BUILD_DIR" &&
  git worktree list
```

If removal fails, inspect the reported files and preserve local changes. Avoid forced removal. If you closed the terminal, run `git worktree list` in the original repository, confirm the temporary path and use that path explicitly. Removing the worktree leaves the branch, tags and published assets intact.

## 12. Troubleshooting and recovery

| Symptom | Action |
| --- | --- |
| `No module named build` | Activate `installer/.venv`, run `make -C installer dev` and `make -C installer check-build`. The builder uses `--no-isolation`, so this interpreter needs the build tools |
| Git reports unexpected application changes after a ZIP transfer | Inspect `git diff --summary -- surface/` and `git diff -- surface/`. A change from 100755 to 100644 removes the executable bit. Restore permissions on confirmed files with `chmod +x path/to/file` while preserving content edits |
| Wrong version or stale wizard | Check `command -v surface`, `python -m pip show surface-cdms` and `python scripts/version.py`. Refresh editable metadata and restart only an idle wizard |
| Checksums fail or the wrong files appear | Stop. Check the version and manifest from the same build. Recover the verified files or build and test a fresh version |
| Twine returns 403 | Confirm the destination, token scope, account permissions and project ownership. Use the token issued by that index |
| Upload interrupted or filename already exists | Inspect the index first. If one identical file arrived, upload only the missing file from the verified pair. If contents changed, increment the version and rebuild. Deleting a PyPI file does not free its filename |
| A secret was included | Stop distribution, notify maintainers and revoke or rotate the secret immediately. Coordinate cleanup of Git history, release assets and affected packages |

For a release issue, record the commit, tag, package version, file hashes, operating system and redacted error. Keep tokens and private configuration out of the report.

## References

- [Building Python distributions](https://packaging.python.org/en/latest/tutorials/packaging-projects/)
- [TestPyPI guide](https://packaging.python.org/en/latest/guides/using-testpypi/)
- [Twine upload options](https://twine.readthedocs.io/en/stable/)
- [Managing GitHub releases](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)
- [PyPI publishing with trusted workflows](https://docs.pypi.org/trusted-publishers/)
