"""Synchronize the two version spellings without committing or tagging."""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "installer/pyproject.toml"
VERSION = ROOT / "VERSION"
NUMBER = r"(?:0|[1-9][0-9]*)"
FORMAT = re.compile(rf"({NUMBER}\.{NUMBER}\.{NUMBER})(?:-(alpha|beta|rc)\.([1-9][0-9]*))?")
FIELD = re.compile(r'(?m)^version = "([^"]+)"$')


def python_version(value):
    match = FORMAT.fullmatch(value)
    if not match:
        raise SystemExit("Use X.Y.Z, X.Y.Z-alpha.N, X.Y.Z-beta.N or X.Y.Z-rc.N without a leading v.")
    base, stage, number = match.groups()
    return base if not stage else base + {"alpha":"a", "beta":"b", "rc":"rc"}[stage] + number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--set", metavar="LABEL", help="Set VERSION and installer/pyproject.toml together")
    args = parser.parse_args()
    value = args.set if args.set is not None else VERSION.read_text().strip()
    target = python_version(value)
    source = PROJECT.read_text()
    fields = FIELD.findall(source)
    if len(fields) != 1:
        raise SystemExit("Expected one project version field.")
    if args.set is not None:
        PROJECT.write_text(FIELD.sub(f'version = "{target}"',source))
        VERSION.write_text(value+"\n")
    elif fields[0] != target:
        raise SystemExit(f"Version mismatch. Run python scripts/version.py --set {value} from the repository root.")
    print(f"Repository {value} | Python {target} | Git tag v{value}")


if __name__ == "__main__":
    main()
