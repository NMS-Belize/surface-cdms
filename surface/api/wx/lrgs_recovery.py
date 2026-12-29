"""Reconcile only running LRGS runs whose exclusive DCP lock is free."""
import logging

from django.utils import timezone

from wx.lrgs_services import dcp_advisory_lock, new_report
from wx.models import LRGSIngestionRun

logger = logging.getLogger(__name__)


def recover_interrupted_runs(run_id=None, *, apply=False):
    """Return IDs found in preview mode or actually changed in apply mode.

    The worker takes this same session lock BEFORE claiming 'running' and
    releases it AFTER writing its final status. Use a separate scheduler or
    management session. Never call from within a DCP lock (it is reentrant).
    """
    rows = LRGSIngestionRun.objects.filter(status='running')
    if run_id is not None:
        rows = rows.filter(pk=run_id)
    candidates = list(rows.order_by('pk').values_list('pk', 'noaa_dcp_id'))
    recovered = []
    for pk, dcp_id in candidates:
        with dcp_advisory_lock(dcp_id) as acquired:
            if not acquired:
                continue
            # A worker may have finished between enumeration and lock acquisition.
            current = rows.filter(pk=pk, noaa_dcp_id=dcp_id)
            run = current.only('report', 'messages_received', 'station_deliveries').first()
            if not run:
                continue
            if not apply:
                recovered.append(pk)
                continue

            report = new_report()
            report.update(messages=run.messages_received, deliveries=run.station_deliveries)
            report.update(run.report or {})
            message = (
                'Worker connection lost before completion. Counts reflect the last checkpoint. '
                'Earlier saves are retained. Retry the interrupted and remaining windows '
                'with override off to keep existing observations.'
            )
            report.update(aborted=True, interrupted=True, outcome='Interrupted')
            report['errors'] += 1
            report['issues'][message] = 1
            status = 'partial' if (report['windows'] or report['attempted']
                                   or report['inserted'] or report['updated']) else 'failed'
            if current.update(status=status, finished_at=timezone.now(),
                              error_message=message, report=report):
                recovered.append(pk)
                logger.warning('Interrupted LRGS run %s for DCP %s marked %s', pk, dcp_id, status)
    return recovered
