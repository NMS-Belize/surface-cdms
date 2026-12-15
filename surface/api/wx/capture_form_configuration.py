"""Shared configuration for the two built-in capture grids."""
from django.db import transaction
from .models import CaptureForm, CaptureFormVariable, Variable


class RevisionConflict(Exception):
    pass


def columns(slug):
    return CaptureFormVariable.objects.filter(
        form__is_system=True, form__slug=slug
    ).select_related('variable').order_by('order')


def editor_context():
    # Read the revision before its rows. A concurrent commit can only leave
    # a stale token, never an old layout paired with a newer save token.
    layouts = {}
    for slug in ('synop', 'monthly'):
        form = CaptureForm.objects.get(slug=slug, is_system=True)
        layouts[slug] = dict(name=form.name, revision=form.revision, variables=[
            dict(variable_id=c.variable_id, name=c.variable.name, symbol=c.variable.symbol,
                 order=c.order, custom_heading=c.custom_heading) for c in columns(slug)
        ])
    return dict(layouts=layouts, catalogue=[
        dict(variable_id=v.pk, symbol=v.symbol, name=v.name,
             label=f'{v.name} ({v.symbol})', custom_heading='')
        for v in Variable.objects.only('symbol', 'name').order_by('name')
    ])


@transaction.atomic
def save_layout(slug, revision, rows):
    if slug not in ('synop', 'monthly') or type(revision) is not int:
        raise ValueError('Invalid form or revision.')
    form = CaptureForm.objects.select_for_update().get(slug=slug, is_system=True)
    if form.revision != revision:
        raise RevisionConflict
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
    form.revision += 1
    form.save(update_fields=['revision', 'updated_at'])
    return form.revision
