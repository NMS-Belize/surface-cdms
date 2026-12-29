"""Run isolated installer checks without Docker, sudo or a public listener."""
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
for suite in ("cli", "access", "preflight", "migration", "recovery", "restore", "country", "previous", "worker"):
    subprocess.run([sys.executable, str(root / "tests" / (suite + "_smoke.py"))], cwd=root, check=True)
subprocess.run([sys.executable, str(root / "tests/dev_wizard.py")], cwd=root, check=True)
