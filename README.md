# SURFACE CDMS

SURFACE CDMS is a weather and climate data management system.

This repository contains the SURFACE CDMS installer and management CLI, along with the SURFACE application source.

THE SURFACE-CDMS user manual can be downloaded [HERE](https://drive.google.com/file/d/1yXNMtJANoSxN-3roaM9hh5OzoR3vKAC9/view?usp=drive_link)

## Testing the 1.1 beta

This checkout contains a local prerelease. The last stable release in this project history is 1.0.0. Use the local wheel to test the beta. The public installation instructions below concern published versions.

- [Developer handbook and release instructions](docs/development/developer-workflow.md)
- [CLI and recovery](installer/README.md)

Supported installer hosts are Ubuntu 22.04 and 24.04 LTS on AMD64.

This repository contains:

- The `surface-cdms` installer package
- The `surface` command-line tool
- The SURFACE application source under `surface/`
- A build process for packaging the SURFACE app into the installer wheel
- CLI commands for installing, managing, inspecting, and uninstalling SURFACE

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

## Recommended Installation Method

The recommended way to install the SURFACE CDMS CLI is with `pipx`.

`pipx` installs Python CLI tools in isolated environments, which helps avoid dependency conflicts with other Python software on the system.

```bash
pipx install surface-cdms
```

After installation, check that the command is available:

```bash
surface --version
surface info
surface doctor
```

Then start the installer:

```bash
surface install
```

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

This command can be executed with escalated priviledges using the `--sudo` flag.

### View logs

```bash
surface logs --tail 50
surface logs api --tail 50
surface logs api --follow
```

This command can be executed with escalated priviledges using the `--sudo` flag.

### Start services

```bash
surface up
```

This command can be executed with escalated priviledges using the `--sudo` flag.

### Stop services

```bash
surface down
```

This command can be executed with escalated priviledges using the `--sudo` flag.

### Restart services

```bash
surface restart
```

This command can be executed with escalated priviledges using the `--sudo` flag.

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

