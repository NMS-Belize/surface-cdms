"""Fail before running tests or replacing generated files if build tools are missing."""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
missing = []
for name, minimum in (("packaging", 23), ("build", 1), ("setuptools", 77), ("wheel", 0), ("twine", 5)):
    try:
        if int(version(name).split(".")[0]) < minimum:
            missing.append(name)
    except PackageNotFoundError:
        missing.append(name)
if missing:
    raise SystemExit(f"Missing or outdated build tools in {sys.executable}: {', '.join(missing)}\n"
                     "From installer/ run python -m pip install -r requirements_dev.txt")
from surface_cdms import runtime
if runtime.PACKAGE.resolve() != root / "src/surface_cdms":
    raise SystemExit("Install this checkout first. From installer/ run python -m pip install -r requirements_dev.txt")
