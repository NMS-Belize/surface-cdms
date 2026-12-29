"""Check the exact version and embedded archive even if older wheels remain."""
import hashlib
from pathlib import Path
from zipfile import ZipFile
from version import ROOT, VERSION, python_version

label = VERSION.read_text().strip()
version = python_version(label)
package = ROOT / "installer/src/surface_cdms/artifacts"
dist = ROOT / "installer/dist"
wheel = f"surface_cdms-{version}-py3-none-any.whl"
archive = f"surface-app-v{label}.tar.gz"


def check(folder, names):
    manifest = folder / "SHA256SUMS"
    if not manifest.is_file():
        raise SystemExit(f"Missing {manifest}. Run make release.")
    expected = []
    for name in names:
        path = folder / name
        if not path.is_file():
            raise SystemExit(f"Missing {path}. Run make release.")
        expected.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {name}")
    if sorted(manifest.read_text().splitlines()) != sorted(expected):
        raise SystemExit(f"Checksum or version mismatch in {manifest}")


check(package, [archive])
check(dist, [wheel, f"surface_cdms-{version}.tar.gz"])
with ZipFile(dist / wheel) as built:
    if built.read("surface_cdms/artifacts/" + archive) != (package / archive).read_bytes():
        raise SystemExit("Application snapshot differs from the wheel. Run make release.")
print(f"Verified v{label} application snapshot, wheel and source distribution.")
