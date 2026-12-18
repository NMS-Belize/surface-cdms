"""Read-only CLI checks under a temporary HOME. No real sudo or Docker."""
import os
import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from click.testing import CliRunner

with TemporaryDirectory() as folder:
    os.environ["HOME"] = folder
    from surface_cdms.cli import main
    from surface_cdms import runtime as rt
    assert rt.ROOT.parent == Path(folder)
    runner = CliRunner()

    def run(*args, expected=0):
        result = runner.invoke(main, args)
        assert result.exit_code == expected, (args, result.output, result.exception)
        return result.output

    # Check both the checkout spelling and the canonical wheel spelling.
    from surface_cdms.version import normalize_surface_version as label
    for raw, expected in [("1.1.0a1","1.1.0-alpha.1"),("1.1.0b1","1.1.0-beta.1"),
                          ("1.1.0rc2","1.1.0-rc.2"),("1.1.0","1.1.0")]:
        assert label(raw) == expected == label(expected)
    assert not json.loads(run("status","--json"))["runs"]
    assert not rt.ROOT.exists()
    assert json.loads(run("verify-package","--json"))["countries"] > 0
    run("history","--limit","0",expected=2)
    run("doctor","--port","65536",expected=2)
    with patch("surface_cdms.cli.validate_sudo_password",return_value=False):
        for name in ("up","down","restart","containers","logs"):
            run(name,"--sudo","dummy",expected=1)
    rt.initialize()
    rt.save(rt.META,dict(install_status="installed",application_port=8080,secret="NEVER_PRINT"))
    with sqlite3.connect(rt.DATABASE) as db:
        db.execute("""CREATE TABLE surface_app_ansiblerun (
            id INTEGER PRIMARY KEY, task_id TEXT, status TEXT, started_at TEXT,
            finished_at TEXT, current_task TEXT, port INTEGER, output TEXT)""")
        for key,status in [("one","SUCCESS"), ("two","FAILURE")]:
            db.execute("INSERT INTO surface_app_ansiblerun VALUES(NULL,?,?,datetime('now'),NULL,'Demo',8080,'NEVER_PRINT')",(key,status))
    for name in ("status","history"):
        for flags in ([],["--json"]):
            assert "NEVER_PRINT" not in run(name,*flags)
    assert json.loads(run("status","--json"))["deployment"]=="installed"
    assert [r["task_id"] for r in json.loads(run("history","--json"))["runs"]]==["two","one"]
    assert len(json.loads(run("history","--json","--limit","1"))["runs"])==1
    rt.META.write_text("{")
    run("status",expected=1)
    print("Package checks, status, history, redaction, invalid options and failed credentials passed.")
