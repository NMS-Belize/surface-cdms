"""SURFACE backup scheduling helpers (Django 3.2 / pytz / croniter).

Place this in the relevant SURFACE app (adjust imports accordingly).
The authoritative timezone is settings.TIMEZONE_NAME; no country or offset is
hard-coded. TIMEZONE_OFFSET remains available for other legacy consumers but
must not be applied again to an already timezone-aware datetime.
"""

from datetime import datetime

import pytz
from croniter import croniter
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError


def backup_timezone():
    """Return the configured IANA timezone, or fail loudly if unavailable."""
    name = getattr(settings, 'TIMEZONE_NAME', None)
    if not name:
        raise ImproperlyConfigured('TIMEZONE_NAME must be configured for backup scheduling.')
    try:
        return pytz.timezone(name)
    except pytz.UnknownTimeZoneError as exc:
        raise ImproperlyConfigured(f'Invalid TIMEZONE_NAME: {name}') from exc


def backup_now_utc():
    """UTC-aware current instant, independent of the server's OS timezone."""
    return datetime.now(pytz.UTC)


def validate_backup_cron(cron_schedule):
    """Require a five-field cron matching SURFACE's once-per-minute dispatcher."""
    if not isinstance(cron_schedule, str) or len(cron_schedule.split()) != 5:
        raise ValidationError('Use a five-field cron expression.')
    if not croniter.is_valid(cron_schedule):
        raise ValidationError('Invalid cron schedule.')
    return cron_schedule


def next_backup_datetime(cron_schedule, after_utc=None):
    """Find the next cron match *in SURFACE's configured local time*.

    Return a timezone-aware local datetime. Using an aware base also allows
    croniter to handle timezone transitions where supported by the pinned version.
    """
    validate_backup_cron(cron_schedule)

    now = after_utc if after_utc is not None else backup_now_utc()
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('after_utc must be timezone aware')
    local_now = now.astimezone(backup_timezone())
    return croniter(cron_schedule, local_now).get_next(datetime)


def backup_next_run_display(cron_schedule, is_active=True, after_utc=None):
    """24-hour display for the Backup Tasks table, e.g. 07 Dec 2026, 23:30."""
    if not is_active:
        return None
    return next_backup_datetime(cron_schedule, after_utc).strftime('%d %b %Y, %H:%M')


def backup_schedule_preview(cron_schedule, after_utc=None):
    """Response body for GET /wx/backup/tasks/preview/?cron_schedule=..."""
    next_run = next_backup_datetime(cron_schedule, after_utc)
    return {
        'next_run_display': next_run.strftime('%d %b %Y, %H:%M'),
        'next_run_utc': next_run.astimezone(pytz.UTC).isoformat(),
        'timezone_name': settings.TIMEZONE_NAME,
    }


def backup_task_as_dict(task, after_utc=None):
    """Read-safe task fields for GET /wx/backup/tasks/.

    FTP server secrets are intentionally not included; the API can return a
    separately permission-filtered list of FTP server {id, name} options.
    """
    return {
        'id': task.pk,
        'name': task.name,
        'cron_schedule': task.cron_schedule,
        'file_name': task.file_name,
        'retention': task.retention,
        'ftp_server': task.ftp_server_id,
        'remote_folder': task.remote_folder,
        'is_active': task.is_active,
        'next_run_display': backup_next_run_display(
            task.cron_schedule, task.is_active, after_utc=after_utc
        ),
    }
