"""Shared configuration for system and custom capture grids."""
from django.db import transaction
from django.db.models import Prefetch
from .models import CaptureForm, CaptureFormVariable, Variable


class RevisionConflict(Exception):
    pass


def columns(slug):
    return CaptureFormVariable.objects.filter(
        form__slug=slug
    ).select_related('variable').order_by('order')


def editor_context():
    # Read the revision before its rows. A concurrent commit can only leave
    # a stale token, never an old layout paired with a newer save token.
    layouts = {}
    # The parent query runs before prefetch, so a stale layout can never
    # acquire a newer revision by reading the parent last.
    with_variables = Prefetch('columns', queryset=CaptureFormVariable.objects.select_related('variable'))
    for form in CaptureForm.objects.order_by('-is_system', 'name').prefetch_related(with_variables):
        slug = form.slug
        layouts[slug] = dict(**metadata(form), variables=[
            dict(variable_id=c.variable_id, name=c.variable.name, symbol=c.variable.symbol,
                 order=c.order, custom_heading=c.custom_heading) for c in form.columns.all()
        ])
    return dict(layouts=layouts, catalogue=[
        dict(variable_id=v.pk, symbol=v.symbol, name=v.name,
             label=f'{v.name} ({v.symbol})', custom_heading='',
             kind=v.variable_type, code=v.synoptic_code_form or '',
             unit=v.unit.symbol if v.unit_id is not None else '')
        for v in Variable.objects.select_related('unit').only(
            'symbol', 'name', 'variable_type', 'synoptic_code_form', 'unit__symbol'
        ).order_by('name')
    ])


def metadata(form):
    return dict(name=form.name, description=form.description, slug=form.slug,
                revision=form.revision, active=form.is_active, system=form.is_system,
                kind=form.form_type, schedule=form.schedule_type,
                minutes=form.interval_seconds // 60,
                start=form.start_time.strftime('%H:%M') if form.start_time else '',
                end=form.end_time.strftime('%H:%M') if form.end_time else '')


def configure(form, data):
    from datetime import datetime
    if not isinstance(data, dict) or type(data.get('active')) is not bool:
        raise ValueError('Missing settings.')
    kind = data['kind']
    if form.pk and kind != form.form_type:
        raise ValueError('Duplicate the form to change its type.')
    if not all(isinstance(data[k], str) for k in ('name', 'description', 'kind', 'schedule')):
        raise ValueError('Invalid settings.')
    form.name = data['name'].strip()
    form.description = data['description'].strip()
    form.is_active = data['active']
    form.form_type = kind
    form.start_time = form.end_time = None
    if kind == 'daily':
        form.interval_seconds, form.schedule_type = 86400, ''
    else:
        if type(data['minutes']) is not int or not 1 <= data['minutes'] < 1440:
            raise ValueError('Use a whole number of minutes under one day.')
        form.interval_seconds = data['minutes'] * 60
        form.schedule_type = data['schedule']
        if form.schedule_type == 'range':
            form.start_time, form.end_time = [
                datetime.strptime(data[key], '%H:%M').time() for key in ('start', 'end')]
    form.full_clean()


@transaction.atomic
def save_layout(slug, revision, rows, settings=None):
    from uuid import uuid4
    if not isinstance(slug, str) or type(revision) is not int:
        raise ValueError('Invalid revision.')
    if slug == '' and revision == 0:
        form = CaptureForm(slug='custom-' + uuid4().hex)
    else:
        form = CaptureForm.objects.select_for_update().filter(slug=slug).first()
        if not form or form.revision != revision:
            raise RevisionConflict
        form.revision += 1
    if not form.is_system:
        configure(form, settings)
    form.save()
    if not isinstance(rows, list) or not rows:
        raise ValueError('Keep at least one variable.')
    ids, pending = set(), []
    for position, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise ValueError('Invalid column.')
        pk = row.get('variable_id')
        heading = row.get('custom_heading', '')
        if type(pk) is not int or not 0 <= pk <= 2147483647 or pk in ids:
            raise ValueError('Invalid or duplicate variable.')
        if not isinstance(heading, str) or len(heading) > 100 or '\x00' in heading:
            raise ValueError('Invalid column heading.')
        ids.add(pk)
        pending.append(CaptureFormVariable(form=form, variable_id=pk,
                                           order=position, custom_heading=heading.strip()))
    if Variable.objects.filter(pk__in=ids).count() != len(ids):
        raise ValueError('Unknown variable. Reload the catalogue.')
    form.columns.all().delete()
    CaptureFormVariable.objects.bulk_create(pending)
    return metadata(form)


def check_builtin_columns(slug, ids):
    """Call inside atomic. A compatible revision can still submit its original subset."""
    from django.db import connection
    with connection.cursor() as cursor:
        cursor.execute('SELECT id FROM wx_captureform WHERE slug=%s AND is_system AND is_active FOR SHARE', [slug])
        row = cursor.fetchone()
        if not row:
            raise RevisionConflict
        allowed = set(CaptureFormVariable.objects.filter(form_id=row[0]).values_list('variable_id', flat=True))
    if not set(ids).issubset(allowed):
        raise RevisionConflict


def builtin_capture(slug, operation):
    from functools import wraps
    from django.http import JsonResponse

    def decorate(view):
        @wraps(view)
        def checked(request, *args, **kwargs):
            try:
                data = request.data
                if operation == 'save':
                    ignored = {'remarks', 'remarks_by_variable', 'observer', 'action'}
                    if slug == 'monthly':
                        ignored.add('day')
                    ids = [int(k) for row in data['table'].values() for k in row if k not in ignored]
                elif operation == 'clear':
                    ids = [int(k) for group in data['empty_cols_data'].values() for k in group]
                else:
                    ids = [int(k) for k in data['variable_ids']]
            except (TypeError, ValueError, KeyError, AttributeError, OverflowError):
                return JsonResponse({'message': 'Invalid variable selection.'}, status=400)
            with transaction.atomic():
                try:
                    check_builtin_columns(slug, ids)
                except RevisionConflict:
                    return JsonResponse({'message':'A variable was removed. Preserve edits and reload the form.'}, status=409)
                return view(request, *args, **kwargs)
        return checked
    return decorate
