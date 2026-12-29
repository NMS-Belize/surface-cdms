"""Keep repository labels and Python distribution versions interchangeable."""
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import re

# Match whole strings. A substring test for "a" also matches the end of "beta".
_PYTHON = re.compile(r"(\d+\.\d+\.\d+)(a|b|rc)(\d+)")
_LABEL = {"a": "alpha", "b": "beta", "rc": "rc"}


def normalize_surface_version(value: str) -> str:
    """Return a SURFACE label. Repeated conversion leaves it unchanged."""
    match = _PYTHON.fullmatch(value)
    if not match:
        return value
    base, stage, number = match.groups()
    return f"{base}-{_LABEL[stage]}.{number}"


def get_surface_version() -> str:
    """Read the checkout's VERSION only in the expected monorepo layout.

    Wheels can be installed inside a different checkout's virtual environment.
    Never use an unrelated ancestor's VERSION to choose their embedded archive.
    """
    package = Path(__file__).resolve().parent
    if package.parent.name == "src" and package.parents[1].name == "installer":
        path = package.parents[2] / "VERSION"
        if path.is_file():
            return normalize_surface_version(path.read_text(encoding="utf-8").strip())
    try:
        return normalize_surface_version(version("surface-cdms"))
    except PackageNotFoundError:
        return "unknown"
