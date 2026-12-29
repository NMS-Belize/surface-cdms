"""Build from a clean staging tree and check the exact packaged files."""
from pathlib import Path
from packaging.version import Version
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import hashlib
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "src/surface_cdms"
DIST = ROOT / "dist"


def digest(path):
    with path.open("rb") as file:
        checksum = hashlib.sha256()
        for chunk in iter(lambda: file.read(1024*1024), b""):
            checksum.update(chunk)
        return checksum.hexdigest()


def build():
    from surface_cdms import runtime, inspection
    if runtime.PACKAGE.resolve() != PACKAGE:
        raise SystemExit("Install this source tree with python -m pip install -e . first.")
    info = inspection.verify()
    print("Verified", info["archive"], flush=True)
    expected = {}
    for path in PACKAGE.rglob("*"):
        rel = path.relative_to(PACKAGE)
        if path.is_symlink():
            raise SystemExit(f"Unexpected link in package: {rel}")
        if path.is_dir() or "__pycache__" in rel.parts or path.suffix in (".pyc", ".pyo") or path.name == ".DS_Store":
            continue
        if (path.name in {"become_password","connection_password","extravars","sudo"} or
                path.suffix in {".sqlite3",".log",".key",".pem"} or
                set(rel.parts) & {"productionfiles",".git",".venv"} or
                ("artifacts" in rel.parts and rel.parts[0] != "artifacts") or
                path.name.lower().endswith(".env")):
            raise SystemExit(f"Remove runtime or private file from build input: {rel}")
        expected[str(rel)] = digest(path)
    # Only copy declared inputs. Never delete the developer's build or dist
    # directories, or let a stale egg-info manifest contaminate a new wheel.
    with TemporaryDirectory() as scratch:
        stage = Path(scratch) / "installer"
        stage.mkdir()
        for item in ROOT.iterdir():
            if item.is_file() and (item.name.startswith("requirements")
                                    or item.name in {"README.md","LICENSE","pyproject.toml","Makefile","tox.ini","MANIFEST.in"}):
                shutil.copy2(item,stage)
        for folder in ("tests","scripts"):
            for item in (ROOT/folder).glob("*.py"):
                (stage/folder).mkdir(exist_ok=True)
                shutil.copy2(item,stage/folder)
        for name in expected:
            dest = stage/"src/surface_cdms"/name
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(PACKAGE/name,dest)
        subprocess.run([sys.executable,"-m","build","--no-isolation"], cwd=stage,check=True)
        wheel, = (stage/"dist").glob("*.whl")
        source, = (stage/"dist").glob("*.tar.gz")
        with ZipFile(wheel) as z:
            files = {name.removeprefix("surface_cdms/"):hashlib.sha256(z.read(name)).hexdigest()
                     for name in z.namelist() if name.startswith("surface_cdms/")}
            if files != expected or z.testzip():
                raise SystemExit("Wheel payload does not match source tree")
            meta, = [name for name in z.namelist() if name.endswith(".dist-info/METADATA")]
            if f"Version: {Version(info['version'])}\n" not in z.read(meta).decode():
                raise SystemExit("Installer and application versions disagree")
        with tarfile.open(source) as tar:
            files = {m.name.split("/src/surface_cdms/",1)[1]:hashlib.sha256(tar.extractfile(m).read()).hexdigest()
                     for m in tar if m.isfile() and "/src/surface_cdms/" in m.name}
            if files != expected:
                raise SystemExit("Source distribution does not match source tree")
        # Check the metadata of these exact two files. SHA256SUMS is not a
        # Python distribution and must never be passed to Twine.
        subprocess.run([sys.executable, "-m", "twine", "check", "--strict", str(wheel), str(source)], check=True)
        DIST.mkdir(exist_ok=True)
        for path in (wheel,source):
            shutil.copy2(path,DIST/path.name)
        (DIST/"SHA256SUMS").write_text("".join(f"{digest(p)}  {p.name}\n" for p in (wheel,source)))
        print(f"Verified {len(expected)} package files in both distributions.")
        print(f"Local build complete for v{info['version']}. GitHub release assets:")
        for path in (wheel, source, DIST / "SHA256SUMS"):
            print(f"  {DIST / path.name}")
        print("Twine takes only the wheel and Python source archive. Nothing was published.")


if __name__ == "__main__":
    build()
