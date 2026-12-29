#!/usr/bin/env bash

set -euo pipefail

# ------------------------------------------------------------
# Build SURFACE application release artifact
# ------------------------------------------------------------
#
# This script packages the top-level surface/ directory into a
# versioned tar.gz artifact.
#
# Example output:
#
#   dist/surface-app-v0.2.0-alpha.3.tar.gz
#
# It also copies the artifact into:
#
#   installer/src/surface_cdms/artifacts/
#
# so the Python wheel can include the matching SURFACE app artifact.
# ------------------------------------------------------------

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VERSION_FILE="${REPO_ROOT}/VERSION"
SURFACE_DIR="${REPO_ROOT}/surface"
DIST_DIR="${REPO_ROOT}/dist"
PACKAGE_ARTIFACTS_DIR="${REPO_ROOT}/installer/src/surface_cdms/artifacts"

# Validate both spellings before using the version in a path.
"${PYTHON:-python}" "$REPO_ROOT/scripts/version.py"
VERSION="$(tr -d '[:space:]' < "$VERSION_FILE")"

if [ ! -d "${SURFACE_DIR}" ]; then
    echo "ERROR: surface/ directory not found at ${SURFACE_DIR}"
    exit 1
fi

mkdir -p "${DIST_DIR}"
mkdir -p "${PACKAGE_ARTIFACTS_DIR}"

ARTIFACT_NAME="surface-app-v${VERSION}.tar.gz"
ARTIFACT_PATH="${DIST_DIR}/${ARTIFACT_NAME}"
PACKAGE_ARTIFACT_PATH="${PACKAGE_ARTIFACTS_DIR}/${ARTIFACT_NAME}"

echo "Building SURFACE app artifact..."
echo "Version: ${VERSION}"
echo "Source:  ${SURFACE_DIR}"
echo "Output:  ${ARTIFACT_PATH}"

# Prepare a complete archive before replacing any previous build. A failed
# tar invocation leaves the existing installer package usable.
work="$(mktemp -d "$DIST_DIR/.artifact.XXXXXXXX")"
trap 'rm -rf -- "$work"' EXIT
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime=@0 \
    --exclude='*.env' --exclude='*.sqlite3*' --exclude='*.log' \
    --exclude='*.pem' --exclude='*.key' --exclude='*.dump' \
    --exclude="surface/.git" \
    --exclude="surface/.gitignore" \
    --exclude="surface/data" \
    --exclude="surface/data/*" \
    --exclude="surface/backup_restore_dumps" \
    --exclude="surface/backup_restore_dumps/*" \
    --exclude="surface/api/production.env" \
    --exclude="surface/api/.env" \
    --exclude="surface/.env" \
    --exclude="surface/**/*.env" \
    --exclude="surface/**/__pycache__" \
    --exclude="surface/**/*.pyc" \
    --exclude="surface/**/*.pyo" \
    --exclude="surface/**/.DS_Store" \
    --exclude="surface/**/db.sqlite3" \
    --exclude="surface/**/db.sqlite3-journal" \
    --exclude="surface/**/*.log" \
    --exclude="surface/api/static/admin" \
    --exclude="surface/api/static/colorfield" \
    --exclude="surface/api/static/gis" \
    --exclude="surface/api/static/import_export" \
    --exclude="surface/api/static/material" \
    --exclude="surface/api/static/rest_framework" \
    --exclude="surface/api/static/ckeditor" \
    --exclude="surface/api/staticfiles" \
    --exclude="surface/api/productionfiles" \
    -czf "$work/$ARTIFACT_NAME" \
    -C "$REPO_ROOT" surface

# The installer verifies the basename and bytes. Always regenerate this
# manifest, including when application code changed without a version bump.
(cd "$work" && sha256sum "$ARTIFACT_NAME" > SHA256SUMS)
mv "$work/$ARTIFACT_NAME" "$ARTIFACT_PATH"
cp "$work/SHA256SUMS" "$ARTIFACT_PATH.sha256"
cp "$ARTIFACT_PATH" "$PACKAGE_ARTIFACT_PATH"
cp "$work/SHA256SUMS" "$PACKAGE_ARTIFACTS_DIR/SHA256SUMS"
(cd "$PACKAGE_ARTIFACTS_DIR" && sha256sum -c SHA256SUMS)

# Keep earlier versions in root dist, never in the installer wheel.
for old in "$PACKAGE_ARTIFACTS_DIR"/surface-app-v*.tar.gz; do
    if [[ -f "$old" && "$old" != "$PACKAGE_ARTIFACT_PATH" ]]; then
        if [[ ! -e "$DIST_DIR/${old##*/}" ]]; then cp "$old" "$DIST_DIR/"; fi
        rm -- "$old"
    fi
done

echo "Embedded application: $PACKAGE_ARTIFACT_PATH"
echo "Verified checksum: $PACKAGE_ARTIFACTS_DIR/SHA256SUMS"
echo "No manual copy needed. Run make release from the repository root for GitHub assets."
