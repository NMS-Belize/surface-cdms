"""SURFACE System Management - Backups API views (Django 3.2).

This module is designed to be placed in the Django app that already contains
BackupTask, BackupLog, and FTPServer. Update the relative imports to match your
project layout before using it. See BACKUP_ENDPOINTS_SETUP.md.

Authorisation deliberately reuses SURFACE's existing feature-permission filter
rather than creating an is_superuser-only gate.
"""

import json
import re
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.contrib.auth.decorators import login_required

from wx.models import BackupTask, BackupLog, FTPServer
from wx.backup_scheduling import (
    backup_schedule_preview, backup_task_as_dict, validate_backup_cron,
)
from wx.templatetags.wx_filters import has_any_feature_permission
from wx.decorators import wx_permission_required, wx_mapped_permission_required
from wx.tasks import run_backup_task_now


# The currently supplied SURFACE permission filter already understands this
# "feature:action" string (as used by the existing Configuration Settings page).
def _authorize(request, action):
    if not has_any_feature_permission(request, 'backup-management:' + action):
        return JsonResponse({'message': 'You do not have permission to perform this action.'}, status=403)
    return None


def _json_body(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError('The request body must be valid JSON.')
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    return data


def _bad_request(error):
    if isinstance(error, ValidationError):
        message = '; '.join(error.messages)
    else:
        message = str(error)
    return JsonResponse({'message': message}, status=400)


def _task_payload(data):
    """Validate incoming fields; never accept arbitrary model fields from clients."""
    name = str(data.get('name') or '').strip()
    file_name = str(data.get('file_name') or '').strip()
    cron_schedule = str(data.get('cron_schedule') or '').strip()
    remote_folder = str(data.get('remote_folder') or '').strip()
    ftp_server_id = data.get('ftp_server')
    is_active = data.get('is_active')

    if not name or len(name) > 1024:
        raise ValueError('Task name is required (maximum 1024 characters).')
    # Linux filenames generally have a 255-byte component limit. The existing
    # backend adds a timestamp and .tar.gz: keep the user prefix well below it.
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,160}', file_name):
        raise ValueError('Filename prefix must contain 1–160 letters, numbers, _ or -.')
    validate_backup_cron(cron_schedule)
    try:
        retention = int(data.get('retention'))
    except (TypeError, ValueError):
        raise ValueError('Retention must be a positive whole number.')
    if retention < 1 or str(data.get('retention')).strip() != str(retention):
        raise ValueError('Retention must be a positive whole number.')
    if not isinstance(is_active, bool):
        raise ValueError('is_active must be true or false.')
    ftp_server = None
    if ftp_server_id not in (None, ''):
        try:
            ftp_pk = int(ftp_server_id)
        except (ValueError, TypeError):
            raise ValueError('Invalid FTP server.')
        ftp_server = FTPServer.objects.filter(pk=ftp_pk).first()
        if not ftp_server:
            raise ValueError('Selected FTP server does not exist.')
        if not remote_folder:
            raise ValueError('Remote folder is required when FTP is enabled.')
    else:
        remote_folder = ''
    if len(remote_folder) > 1024:
        raise ValueError('Remote folder must be at most 1024 characters.')
    return {
        'name': name,
        'file_name': file_name,
        'cron_schedule': cron_schedule,
        'retention': retention,
        'ftp_server': ftp_server,
        'remote_folder': remote_folder,
        'is_active': is_active,
    }


def _save_task(task, data):
    validated = _task_payload(data)
    for name, value in validated.items():
        setattr(task, name, value)
    # remote_folder is not blank=True in the user's current model, but it is
    # irrelevant for a local-only backup. The database accepts empty strings.
    exclude = ['remote_folder'] if task.ftp_server_id is None else []
    task.full_clean(exclude=exclude)
    task.save()
    return task


@login_required
@require_http_methods(['GET', 'POST'])
@wx_mapped_permission_required
def backup_tasks(request):
    if request.method == 'POST':
        try:
            task = _save_task(BackupTask(), _json_body(request))
        except (ValueError, ValidationError) as exc:
            return _bad_request(exc)
        return JsonResponse({'task': backup_task_as_dict(task)}, status=201)

    tasks = BackupTask.objects.all().order_by('name', 'id')
    ftp_options = [{'id': server.pk, 'name': str(server)} for server in FTPServer.objects.all().order_by('pk')]
    # These are presentation hints only. The endpoints above enforce permissions.
    can_write = bool(has_any_feature_permission(request, 'backup-management:write'))
    return JsonResponse({
        'timezone_name': settings.TIMEZONE_NAME,
        'permissions': {'can_write': can_write, 'can_run': can_write},
        'ftp_servers': ftp_options,
        'tasks': [backup_task_as_dict(task) for task in tasks],
    })


@login_required
@require_http_methods(['GET'])
@wx_mapped_permission_required
def backup_preview(request):
    try:
        return JsonResponse(backup_schedule_preview(request.GET.get('cron_schedule', '')))
    except ValidationError as exc:
        return _bad_request(exc)


@login_required
@require_http_methods(['PUT', 'PATCH'])
@wx_mapped_permission_required
def backup_task_detail(request, task_id):
    task = get_object_or_404(BackupTask, pk=task_id)

    try:
        body = _json_body(request)
        if request.method == 'PATCH':
            if set(body) != {'is_active'} or not isinstance(body['is_active'], bool):
                return _bad_request('Only the boolean is_active field can be patched.')
            task.is_active = body['is_active']
            task.save(update_fields=['is_active'])
        else:
            _save_task(task, body)
        return JsonResponse({'task': backup_task_as_dict(task)})
    except (ValidationError, ValueError) as exc:
        return _bad_request(exc)


@login_required
@require_http_methods(['POST'])
@wx_mapped_permission_required
def backup_run_now(request, task_id):
    # Maps Run Now to the already-established write capability for this initial
    # feature. A separate explicit run permission can be added to permissions_map.

    task = get_object_or_404(BackupTask, pk=task_id)
    result = run_backup_task_now.apply_async(args=[task.pk], queue='maintenance')
    # Queue acceptance is NOT backup success. The worker and BackupLog determine
    # actual execution result. The selected task is allowed even if inactive.
    return JsonResponse({'queued': True, 'celery_task_id': result.id}, status=202)


STATUSES = {
    'success': ['SUCCESS'],
    'failed': ['FTP ERROR', 'BACKUP ERROR', 'INTERRUPTED'],
    'running': ['RUNNING'],
    'queued': ['QUEUED', 'PENDING'],
    'skipped': ['SKIPPED'],
}


def _log_dict(log):
    return {
        'id': log.pk,
        'backup_task': log.backup_task_id,
        'backup_task_name': log.backup_task.name,
        'started_at': log.started_at.isoformat() if log.started_at else None,
        'finished_at': log.finished_at.isoformat() if log.finished_at else None,
        'status': log.status,
        'message': log.message,
        'file_path': log.file_path,
        'file_size': log.file_size,  # stored in MB
    }


@login_required
@require_http_methods(['GET'])
@wx_mapped_permission_required
def backup_logs(request):
    try:
        page = max(1, int(request.GET.get('page', 1)))
        page_size = min(50, max(1, int(request.GET.get('page_size', 10))))
        days = request.GET.get('days', '')
        days = None if not days else int(days)
        if days is not None and days < 1:
            raise ValueError('Days must be positive.')
    except (TypeError, ValueError):
        return _bad_request('Invalid page, page size, or date-range filter.')

    records = BackupLog.objects.select_related('backup_task')
    status = (request.GET.get('status') or '').lower().strip()
    if status:
        if status not in STATUSES:
            return _bad_request('Unknown status filter.')
        records = records.filter(status__in=STATUSES[status])
    task_id = (request.GET.get('task_id') or '').strip()
    if task_id:
        if not task_id.isdigit():
            return _bad_request('Invalid backup task ID.')
        records = records.filter(backup_task_id=int(task_id))
    search = (request.GET.get('search') or '').strip()[:120]
    if search:
        records = records.filter(
            Q(backup_task__name__icontains=search) |
            Q(message__icontains=search) |
            Q(file_path__icontains=search)
        )
    if days is not None:
        records = records.filter(started_at__gte=timezone.now() - timedelta(days=days))
    order = 'started_at' if request.GET.get('ordering') == 'started_at' else '-started_at'
    records = records.order_by(order, '-pk')
    count = records.count()
    offset = (page - 1) * page_size
    selected = records[offset:offset + page_size]
    return JsonResponse({
        'timezone_name': settings.TIMEZONE_NAME,
        'count': count,
        'results': [_log_dict(log) for log in selected],
        'tasks': list(BackupTask.objects.order_by('name').values('id', 'name')),
    })
