# SURFACE CDMS

**Version 1.1.0** · Ubuntu 22.04 and 24.04 LTS (AMD64)

SURFACE CDMS manages weather and climate observations. This repository includes the application, the installation wizard and the `surface` command-line tool.

- [User manual](https://drive.google.com/file/d/1yXNMtJANoSxN-3roaM9hh5OzoR3vKAC9/view?usp=drive_link)
- [Installation and recovery](installer/README.md)
- [Developer handbook and release instructions](docs/development/developer-workflow.md)
- [Changelog](CHANGELOG.md)

## Install SURFACE CDMS 1.1.0

Use a regular account with sudo access. If you are replacing an installation, first save an independent database backup and a copy of your environment settings.

### 1. Prepare Ubuntu

```bash
sudo apt update
sudo apt install -y pipx curl
pipx ensurepath
```

Open a new terminal so the shell can find commands installed by pipx.

### 2. Install the command-line tool

Once the [1.1.0 release](https://github.com/NMS-Belize/surface-cdms/releases/tag/v1.1.0) is published, download the wheel and verify its checksum.

```bash
mkdir -p ~/surface-1.1.0 && cd ~/surface-1.1.0
base=https://github.com/NMS-Belize/surface-cdms/releases/download/v1.1.0
wheel=surface_cdms-1.1.0-py3-none-any.whl
curl -fL -o "$wheel" "$base/$wheel" &&
curl -fL -o SHA256SUMS "$base/SHA256SUMS" &&
grep -F "$wheel" SHA256SUMS | sha256sum -c - &&
pipx install "./$wheel"
```

Check that the wheel filename is followed by `OK`. If verification fails, stop and download both files again.

Alternatively, once version 1.1.0 is available on PyPI, install it directly with `pipx install surface-cdms==1.1.0`.

### 3. Verify the package and launch the wizard

```bash
surface --version
surface verify-package
surface install
```

Confirm the version is `1.1.0` and the package check passes before starting the installation. Follow the wizard to set up a new installation, restore a backup or try the demo.

<img width="696" height="388" alt="SURFACE installation wizard" src="https://github.com/user-attachments/assets/89106300-8eac-43ca-a599-169b7a919708" />

When restoring a database, the installer applies compatible migrations and skips the initial and country-specific fixtures. Review any additional reference data separately.

## What is included?

The installer provides the `surface` command:

```bash
surface --version
surface info
surface status
surface history
surface verify-package
surface doctor
surface install
surface up
surface down
surface restart
surface logs
surface containers
surface uninstall
```

The installer uses a packaged same-version SURFACE app artifact instead of cloning the SURFACE application from a separate repository.

## Basic Usage

### Start the installer

```bash
surface install
```

This starts the SURFACE CDMS installation/configuration process.

The installer asks for the sudo password and validates it before continuing.

### Show version

```bash
surface --version
```

### Show installer and installation information

```bash
surface info
```

This displays useful information such as:

- Installer version
- Python executable
- Python version
- Operating system
- Installer package path
- Install status
- Installed SURFACE path
- Docker Compose file
- Install duration, when available

### Check installer and installation health

```bash
surface doctor
```

This checks whether the installer environment appears healthy, including required Python packages, bundled installer assets, Docker availability, Docker Compose availability, and installation metadata when available.

### Show containers

```bash
surface containers
```

This shows the Docker Compose containers for the installed SURFACE deployment.

Use the `--sudo` flag if Docker requires elevated privileges.

### View logs

```bash
surface logs --tail 50
surface logs api --tail 50
surface logs api --follow
```

Use the `--sudo` flag if Docker requires elevated privileges.

### Start services

```bash
surface up
```

Use the `--sudo` flag if Docker requires elevated privileges.

### Stop services

```bash
surface down
```

Use the `--sudo` flag if Docker requires elevated privileges.

### Restart services

```bash
surface restart
```

Use the `--sudo` flag if Docker requires elevated privileges.

### Uninstall SURFACE CDMS

```bash
surface uninstall
```

This stops SURFACE containers, removes Docker resources used by the installation, deletes the installed SURFACE directory, and removes local install metadata.

This command is destructive and requires explicit confirmation.

To keep Docker images during uninstall:

```bash
surface uninstall --keep-images
```

## License

SURFACE CDMS is licensed under the GNU General Public License v3.0.

See `LICENSE` for details.