"""Called by the CLI after migrations under the installation lock."""
from django.core.management.base import BaseCommand
from surface_app.tasks import recover_locked


class Command(BaseCommand):
    def handle(self, **options):
        recover_locked()
