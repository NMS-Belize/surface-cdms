"""Check and migrate the extracted database in a temporary API container."""


def inspect_database(connection):
    """Permit normal forward gaps. Stop on unknown history, missing dependencies or reverse steps."""
    from django.db.migrations.exceptions import InconsistentMigrationHistory
    from django.db.migrations.executor import MigrationExecutor
    from django.db.migrations.recorder import MigrationRecorder

    executor = MigrationExecutor(connection)
    loader = executor.loader
    applied = set(MigrationRecorder(connection).applied_migrations())
    if not any(app == "wx" for app, name in applied) or applied.difference(loader.disk_migrations):
        raise SystemExit("Unknown SURFACE migration history")
    try:
        loader.check_consistent_history(connection)
    except InconsistentMigrationHistory:
        raise SystemExit("Inconsistent migration history") from None
    if loader.detect_conflicts():
        raise SystemExit("Conflicting migration branches")
    steps = executor.migration_plan(loader.graph.leaf_nodes())
    if any(backwards for migration, backwards in steps):
        raise SystemExit("Reverse migration blocked")
    return bool(steps)


def restore(connection, command):
    if inspect_database(connection):
        import io
        import re
        import sys
        progress = io.StringIO()
        try:
            command("migrate", interactive=False, stdout=progress)
        except Exception as exc:
            # Never emit a traceback or SQL containing restored data.
            step = re.search(r"Applying wx\.([0-9]{4})\w*\.\.\.\s*$", progress.getvalue())
            if step:
                print("Failed step wx." + step[1], file=sys.stderr)
            if "pending trigger events" in str(exc).lower():
                print("Pending trigger events", file=sys.stderr)
            raise SystemExit("Database migration failed") from None
        if inspect_database(connection):
            raise SystemExit("Pending migrations remain")


if __name__ == "__main__":
    from django.core.management import call_command
    from django.db import connection
    restore(connection, call_command)
