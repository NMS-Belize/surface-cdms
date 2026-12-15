"""Backup log heartbeat and interruption recovery for SURFACE (Django 3.2).

Place this alongside tasks.py and backup_scheduling.py. Import this module
from tasks.py, which makes the decorated Celery task discoverable.

Requires BackupLog.last_heartbeat_at = models.DateTimeField(null=True, blank=True).

A heartbeat represents *worker liveness*, not proof that pg_basebackup is
progressing or that the resulting archive is valid.
"""

import logging
import threading
from datetime import timedelta

from celery import shared_task
from django.conf import settings
from django.db import connections
from django.db.models import Q

from wx.backup_scheduling import backup_now_utc
from wx.models import BackupLog

logger = logging.getLogger(__name__)

BACKUP_HEARTBEAT_INTERVAL_SECONDS = int(
    getattr(settings, 'BACKUP_HEARTBEAT_INTERVAL_SECONDS', 60)
)
BACKUP_HEARTBEAT_STALE_MINUTES = int(
    getattr(settings, 'BACKUP_HEARTBEAT_STALE_MINUTES', 20)
)


class BackupLogHeartbeat:
    """Keep a RUNNING log fresh while a synchronous base backup is executing.

    Runs in a daemon thread because backup_create() blocks during pg_basebackup
    and tar compression. The thread owns/closes its own Django DB connection.
    """

    def __init__(self, log_id):
        self.log_id = log_id
        self.stop_event = threading.Event()
        self.thread = None

    def __enter__(self):
        self.thread = threading.Thread(
            target=self._heartbeat_loop,
            name=f'backup-log-heartbeat-{self.log_id}',
            daemon=True,
        )
        self.thread.start()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.stop_event.set()
        # Normally immediate; bounded in case the DB is slow/unavailable.
        if self.thread is not None:
            self.thread.join(timeout=10)
        return False  # Never swallow backup_create/FTP exceptions.

    def _heartbeat_loop(self):
        try:
            while not self.stop_event.wait(BACKUP_HEARTBEAT_INTERVAL_SECONDS):
                try:
                    # A short-lived fresh connection avoids reusing a socket
                    # that was broken when PostgreSQL restarted.
                    connections.close_all()
                    updated = BackupLog.objects.filter(
                        pk=self.log_id,
                        status='RUNNING',
                    ).update(last_heartbeat_at=backup_now_utc())
                    if not updated:
                        # The log has been completed/reconciled/deleted.
                        return
                except Exception:
                    # Backup creation should continue when only the
                    # heartbeat update temporarily fails.
                    logger.exception(
                        'Could not update heartbeat for BackupLog %s',
                        self.log_id,
                    )
                finally:
                    connections.close_all()
        finally:
            connections.close_all()


def find_stale_running_logs(now=None):
    """Return stale RUNNING logs, including legacy rows without a heartbeat.

    Old logs without a heartbeat are compared using their original started_at.
    This does NOT depend on the 12-hour backup cache lock.
    """
    now = now or backup_now_utc()
    cutoff = now - timedelta(minutes=BACKUP_HEARTBEAT_STALE_MINUTES)
    queryset = BackupLog.objects.filter(status='RUNNING').filter(
        Q(last_heartbeat_at__lt=cutoff) |
        Q(last_heartbeat_at__isnull=True, started_at__lt=cutoff)
    )
    return queryset, cutoff


@shared_task(name='surface.reconcile_stale_backup_logs')
def reconcile_stale_backup_logs():
    """Mark abandoned logs as INTERRUPTED after a conservative grace period.

    Schedule via Celery Beat every 5 minutes on the maintenance queue.
    A missing heartbeat means *outcome unknown*, not proof the backup failed.
    This task must remain separate from the long-running backup lock.
    """
    now = backup_now_utc()
    queryset, cutoff = find_stale_running_logs(now)
    stale_ids = list(queryset.order_by('started_at').values_list('pk', flat=True)[:200])

    recovered = 0
    for log_id in stale_ids:
        # Recheck the cutoff in UPDATE in case the worker heartbeated since
        # the original SELECT. This narrows the race with healthy workers.
        still_stale, _ = find_stale_running_logs(now)
        updated = still_stale.filter(pk=log_id).update(
            status='INTERRUPTED',
            message=(
                'Backup execution stopped reporting progress. '
                'The worker may have been interrupted or the database '
                'connection may have failed. Completion is unverified; '
                'inspect the archive before relying on it. '
                f'Detected at {now.isoformat()}.'
            ),
            # Do not invent finished_at. The actual stop time is unknown.
        )
        recovered += updated

    if recovered:
        logger.warning(
            'Reconciled %s stale RUNNING backup logs (older than %s).',
            recovered,
            cutoff.isoformat(),
        )
    return {'interrupted': recovered, 'checked': len(stale_ids)}
