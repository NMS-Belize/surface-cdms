"""Exercise automatic restore migrations on a disposable SQLite backup."""
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

import django
import yaml
from django.conf import settings

root = Path(__file__).resolve().parents[1]
project = root / "src/surface_cdms/wx_config/ansible/surface_app/project"
sys.path.insert(0, str(project))
import restore_gate as gate

with tempfile.TemporaryDirectory() as temp:
    sys.path.insert(0, temp)
    app = Path(temp) / "wx"
    migrations = app / "migrations"
    migrations.mkdir(parents=True)
    for package in (app, migrations):
        (package / "__init__.py").touch()
    for i in range(1, 5):
        deps = [('wx', f'{i-1:04d}')] if i > 1 else []
        sql = ("CREATE TABLE station (name TEXT)" if i == 1 else
               f"ALTER TABLE station ADD COLUMN reading{i} INTEGER DEFAULT {i}")
        (migrations / f'{i:04d}.py').write_text(
            "from django.db import migrations\nclass Migration(migrations.Migration):\n"
            f"    dependencies = {deps!r}\n    operations = [migrations.RunSQL({sql!r})]\n")
    db = Path(temp) / 'copy.sqlite3'
    settings.configure(INSTALLED_APPS=["wx"], SECRET_KEY="isolated",
                       DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(db)}})
    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.recorder import MigrationRecorder
    recorder = MigrationRecorder(connection)

    def blocked(reason, command=call_command):
        before = set(recorder.applied_migrations())
        try:
            gate.restore(connection, command)
        except SystemExit as exc:
            assert str(exc) == reason, exc
        else:
            raise AssertionError("Expected refusal")
        assert before == set(recorder.applied_migrations())

    blocked("Unknown SURFACE migration history")
    call_command("migrate", "wx", "0001", verbosity=0)
    with connection.cursor() as cursor:
        cursor.execute("INSERT INTO station VALUES ('Belize')")
    connection.close()
    backup = db.rename(Path(temp) / "backup.sqlite3")
    original = backup.read_bytes()
    shutil.copyfile(backup, db)
    recorder.record_applied("wx", "0003")
    blocked("Inconsistent migration history")
    recorder.record_unapplied("wx", "0003")
    recorder.record_applied("wx", "0005")
    blocked("Unknown SURFACE migration history")
    recorder.record_unapplied("wx", "0005")
    blocked("Pending migrations remain", lambda *args, **kwargs: None)

    def fail(*args, **kwargs):
        raise RuntimeError("Simulated failure")

    blocked("Database migration failed", fail)
    with patch("django.db.migrations.loader.MigrationLoader.detect_conflicts", return_value={"wx": ["a", "b"]}):
        blocked("Conflicting migration branches")
    with patch("django.db.migrations.executor.MigrationExecutor.migration_plan", return_value=[(None, True)]):
        blocked("Reverse migration blocked")

    play = yaml.safe_load((project / "install_surface.yml").read_text())[0]
    tasks = {task["name"]: task for group in play["tasks"] for task in group.get("block", [])}
    restore = tasks["Check restored history and apply forward migrations"]
    assert restore["when"] == 'with_data == "yes"'
    for name in ["Initialise fresh database with migrations and fixtures", "Add fixtures unique to the country"]:
        assert tasks[name]["when"] == 'with_data == "no"'
    with (project / "restore_gate.py").open() as script, patch("sys.stdin", script):
        call_command("shell", command=restore["ansible.builtin.command"]["argv"][-1])
    assert set(recorder.applied_migrations()) == {("wx", f"{i:04d}") for i in range(1, 5)}
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM station")
        assert cursor.fetchall() == [('Belize', 2, 3, 4)]
    gate.restore(connection, lambda *a, **kw: sys.exit("Unexpected write"))
    connection.close()
    assert backup.read_bytes() == original
    print("Three automatic migrations passed. Original data and backup preserved.")
    print("Current history, unsafe histories, failed migration and fixture conditions passed.")
