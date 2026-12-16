import fcntl
import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from surface_app.models import AnsibleRun
from surface_app.tasks import execute


class Command(BaseCommand):
    help = "Internal wizard worker. Requires the inherited installation lock."

    def add_arguments(self, parser):
        for name in ("task_id", "directory", "playbook"):
            parser.add_argument(name)
        parser.add_argument("fd", type=int)

    def handle(self, task_id, directory, playbook, fd, **options):
        lock = Path.home() / ".surface-cdms" / "installation.lock"
        if not os.path.samestat(os.fstat(fd), lock.stat()):
            raise CommandError("Missing installer lock")
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.set_inheritable(fd, False)
        execute(AnsibleRun.objects.get(task_id=task_id), directory, playbook)
