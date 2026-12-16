"""Custom capture uses the existing QC preparers and one transaction per submission."""
import calendar
import hashlib
import json
import math
from datetime import datetime, time, timedelta, timezone

from django.conf import settings
from django.core import signing
from django.db import connection, transaction
from psycopg2.extras import execute_values

from .capture_schedule import observation_times
from .capture_stations import lock_eligible
from .models import CaptureForm, Station, StationVariable, WMOCodeValue


class CaptureConflict(ValueError):
    pass


def require(condition, message='Invalid observation request.'):
    if not condition:
        raise CaptureConflict(message)


def schedule(form):
    return [form.form_type, form.schedule_type, form.interval_seconds,
            str(form.start_time), str(form.end_time)]


def context(cursor, slug, station, period):
    require(isinstance(slug, str) and type(station) is int and isinstance(period, str))
    cursor.execute('SELECT id FROM wx_captureform WHERE slug=%s AND is_active AND NOT is_system FOR SHARE', [slug])
    item = cursor.fetchone()
    require(item, 'This custom form is no longer active.')
    form = CaptureForm.objects.get(pk=item[0])
    daily = form.form_type == 'daily'
    offset = Station.objects.filter(pk=station).values_list('utc_offset_minutes', flat=True).first()
    require(offset is not None and lock_eligible(cursor, station, offset, synoptic=not daily),
            'Select an active manual station of the required type.')
    zone = timezone(timedelta(minutes=offset))
    start = datetime.strptime(period, '%Y-%m' if daily else '%Y-%m-%d').replace(tzinfo=zone)
    days = calendar.monthrange(start.year, start.month)[1] if daily else 1
    stamps = ([start + timedelta(days=i) for i in range(days)] if daily else
              [datetime.combine(start.date(), t, zone) for t in observation_times(form)])
    columns = list(form.columns.select_related('variable').order_by('order'))
    require(columns, 'This form has no columns.')
    tables = {c.variable.code_table_id for c in columns if c.variable.code_table_id is not None}
    codes = {}
    for table, value in WMOCodeValue.objects.filter(code_table_id__in=tables).order_by('value').values_list('code_table_id', 'value'):
        codes.setdefault(table, []).append(value)
    fields = {c.variable_id: dict(id=c.variable_id, title=c.custom_heading or c.variable.name,
              min=c.variable.range_min, max=c.variable.range_max,
              name=c.variable.name, symbol=c.variable.symbol, kind=c.variable.variable_type.lower(),
              codes=codes.get(c.variable.code_table_id, []) if c.variable.variable_type.lower() == 'code' else [])
              for c in columns}
    return form, fields, stamps, offset


def readings(cursor, station, stamps, fields, daily, locking=False):
    # Scan the bounded period once, including hidden validated fields for row locks.
    start = stamps[0].replace(hour=0, minute=0)
    stop = stamps[-1].replace(hour=0, minute=0) + timedelta(days=1)
    cursor.execute("""
        SELECT datetime, variable_id, is_daily, is_validated, measured, consisted,
               code, remarks, observer, updated_at
        FROM raw_data WHERE station_id=%s AND datetime >= %s AND datetime < %s
          AND (variable_id=ANY(%s) OR is_validated IS TRUE)
        ORDER BY datetime, variable_id
    """ + (' FOR UPDATE' if locking else ''), [station, start, stop, list(fields)])
    slots = {t:i for i,t in enumerate(stamps)}
    rows = [dict(label=t.strftime('%d' if daily else '%H:%M'), cells={}, locked=False) for t in stamps]
    for row in cursor.fetchall():
        stamp, pk, is_daily, validated, measured, consisted, code, note, observer, updated = row
        local = stamp.astimezone(start.tzinfo)
        i = slots.get(local.replace(hour=0, minute=0, second=0, microsecond=0) if daily else local)
        if i is None:
            continue
        if validated:
            rows[i]['locked'] = True
        if pk not in fields:
            continue
        key = str(pk)
        cells = rows[i]['cells']
        if is_daily != daily or stamp != stamps[i] or key in cells:
            # Never collapse historic off-midnight values into a new daily cell.
            cells[key] = dict(blocked=True, value='', note='', observer='', version='blocked')
            rows[i]['locked'] = True
            continue
        value = (consisted if validated and consisted is not None else measured) if fields[pk]['kind']=='numeric' else code
        version = hashlib.sha256(json.dumps(row, default=str).encode()).hexdigest()
        cells[key] = dict(value='' if value is None else str(value), note=note or '',
                          observer=observer or '', validated=bool(validated), version=version)
    return rows


@transaction.atomic
def load_grid(slug, station, period):
    with connection.cursor() as cursor:
        form, fields, stamps, offset = context(cursor, slug, station, period)
        token = signing.dumps(dict(slug=slug, station=station, period=period, offset=offset,
                                   revision=form.revision, schedule=schedule(form), ids=list(fields)),
                              salt='wx.custom.capture')
        from .capture_form_configuration import metadata
        return dict(token=token, form=metadata(form), columns=list(fields.values()),
                    rows=readings(cursor, station, stamps, fields, form.form_type=='daily'))


def decode(payload):
    try:
        return signing.loads(payload['token'], salt='wx.custom.capture')
    except (signing.BadSignature, KeyError, TypeError, AttributeError, ValueError):
        raise CaptureConflict('Reload the form before continuing.')


def prepare(payload, observer, deleting, state, form, fields, stamps, offset, rows, note_updates=None):
    from .observation_remarks import same_value
    require(schedule(form)==state['schedule'] and state['offset']==offset,
            'The schedule or station offset changed. Reload before continuing.')
    daily = form.form_type == 'daily'
    changes = payload.get('changes')
    require(isinstance(changes, list) and 0 < len(changes) <= len(fields)*len(stamps))
    edits, clears, seen = [], [], set()
    allowed = set(state['ids']).intersection(fields)
    latest = datetime.now(timezone.utc) + timedelta(minutes=0 if daily else 15)
    for change in changes:
        require(isinstance(change, dict))
        i, pk = change.get('index'), change.get('id')
        require(type(i) is int and 0 <= i < len(stamps) and type(pk) is int and pk in allowed,
                'The selected column or time is no longer available.')
        require((i, pk) not in seen)
        seen.add((i, pk))
        stamp = stamps[i]
        cell = rows[i]['cells'].get(str(pk), {})
        require(not cell.get('blocked') and not cell.get('validated'), 'This reading is protected.')
        require(change.get('version') == cell.get('version'), 'A reading changed. Reload before saving.')
        value = change.get('value')
        require(not deleting or (value is None and not rows[i]['locked']), 'This row cannot be deleted.')
        if value is None:
            require(bool(cell), 'Only existing observations can be cleared.')
            clears.append((pk, stamp))
            continue
        require(stamp <= latest, 'Future observations cannot be saved yet.')
        require(isinstance(value, str) and value.strip() and len(value)<=60 and '\x00' not in value)
        value = value.strip()
        field = fields[pk]
        note = change.get('note', cell.get('note', ''))
        require(isinstance(note, str) and len(note)<=1000 and '\x00' not in note)
        if cell and same_value(cell['value'], value, field['kind']=='numeric'):
            if note != cell['note']:
                require(note_updates is not None)
                note_updates.append((pk, stamp, note))
            continue
        measured = settings.MISSING_VALUE
        if field['kind'] == 'numeric':
            try:
                measured = float(value)
            except ValueError:
                raise CaptureConflict('Enter a number for ' + field['name'])
            require(math.isfinite(measured), 'Enter a finite number.')
            # Match the manual global thresholds used by Daily Capture and SYNOP.
            # Re-read both bounds at submission and inside the Celery transaction.
            low, high = field['min'], field['max']
            require(high is not None and math.isfinite(high),
                    f"{field['name']} has no global maximum.")
            require(low is not None and math.isfinite(low),
                    f"{field['name']} has no global minimum.")
            require(low <= measured <= high,
                    f"{field['name']} must be between {low} and {high}.")
        elif field['codes']:
            require(value in field['codes'], 'Choose a listed code for ' + field['name'])
        edits.append((state['station'], pk, form.interval_seconds, stamp, measured, 1,
                      None, None, None, None, None, None, None, None, daily, note or None, observer, value))
    return edits, clears


def write(cursor, station, daily, offset, edits, clears, existing):
    if edits:
        if daily:
            from .decoders.insert_raw_data_daily import get_data, insert_columns
        else:
            from .decoders.insert_raw_data_synop import get_data, insert_columns
        prepared = get_data(edits, utc_offset_minutes=offset)
        wanted = {(r[0],r[1],r[3]) for r in edits}
        require(len(prepared)==len(wanted) and {tuple(r[:3]) for r in prepared}==wanted
                and all(bool(r[13])==daily for r in prepared), 'QC changed the requested cells.')
        # Column names come from the installed decoder, never the request.
        sql = 'INSERT INTO raw_data (' + ','.join(insert_columns) + ''') VALUES %s
            ON CONFLICT (station_id, variable_id, datetime) DO UPDATE SET
            measured=excluded.measured, code=excluded.code, quality_flag=excluded.quality_flag,
            qc_range_quality_flag=excluded.qc_range_quality_flag, qc_range_description=excluded.qc_range_description,
            qc_step_quality_flag=excluded.qc_step_quality_flag, qc_step_description=excluded.qc_step_description,
            qc_persist_quality_flag=excluded.qc_persist_quality_flag, qc_persist_description=excluded.qc_persist_description,
            manual_flag=NULL, consisted=NULL, is_validated=false, validated_flag=NULL,
            validated_remarks=NULL, proposed_value=NULL, remarks=excluded.remarks,
            observer=excluded.observer, updated_at=now()
            WHERE raw_data.is_validated IS NOT TRUE AND raw_data.is_daily=excluded.is_daily
            RETURNING variable_id'''
        # A different writer can insert an absent key after our SELECT. Never
        # upsert a new observation over that concurrent insert.
        fresh = [r for r in prepared if (r[1], r[2]) not in existing]
        prior = [r for r in prepared if (r[1], r[2]) in existing]
        insert = sql.split('ON CONFLICT', 1)[0] + 'ON CONFLICT DO NOTHING RETURNING variable_id'
        for statement, group in ((insert, fresh), (sql, prior)):
            if group:
                require(len(execute_values(cursor, statement, group, fetch=True)) == len(group),
                        'Another writer changed a reading. Reload before saving.')
    if clears:
        cursor.execute("""DELETE FROM raw_data r USING unnest(%s::int[],%s::timestamptz[]) c(id,dt)
            WHERE r.station_id=%s AND r.variable_id=c.id AND r.datetime=c.dt
              AND r.is_daily=%s AND r.is_validated IS NOT TRUE RETURNING r.variable_id""",
            [[v for v,t in clears], [t for v,t in clears], station, daily])
        require(len(cursor.fetchall())==len(clears), 'A reading changed during deletion.')
    targets = clears + [(r[1],r[3]) for r in edits]
    if not daily:
        hours = sorted({t.astimezone(timezone.utc).replace(minute=0,second=0,microsecond=0) for v,t in targets})
        execute_values(cursor, """INSERT INTO wx_hourlysummarytask(station_id,datetime,created_at,updated_at)
            VALUES %s ON CONFLICT DO NOTHING""", [(station,h) for h in hours], template='(%s,%s,now(),now())')
    execute_values(cursor, """INSERT INTO wx_dailysummarytask(station_id,date,created_at,updated_at)
        VALUES %s ON CONFLICT DO NOTHING""", [(station,d) for d in sorted({t.date() for v,t in targets})],
        template='(%s,%s,now(),now())')
    ids = sorted({v for v,t in targets})
    StationVariable.objects.bulk_create([StationVariable(station_id=station, variable_id=v)
                                         for v in sorted({r[1] for r in edits})], ignore_conflicts=True)
    cursor.execute("""SELECT id FROM wx_stationvariable WHERE station_id=%s AND variable_id=ANY(%s)
                      ORDER BY variable_id FOR UPDATE""", [station, ids])
    cursor.execute("""UPDATE wx_stationvariable sv SET
        (last_data_datetime,last_data_value,last_data_code) = (
            SELECT datetime,measured,code FROM raw_data
            WHERE station_id=sv.station_id AND variable_id=sv.variable_id ORDER BY datetime DESC LIMIT 1)
        WHERE station_id=%s AND variable_id=ANY(%s)""", [station, ids])


@transaction.atomic
def apply_changes(payload, observer, deleting=False, preview=False):
    state = decode(payload)
    station = state['station']
    with connection.cursor() as cursor:
        form, fields, stamps, offset = context(cursor, state['slug'], station, state['period'])
        daily = form.form_type=='daily'
        if not preview:
            cursor.execute('SELECT pg_advisory_xact_lock(742016,%s)', [station])
        rows = readings(cursor, station, stamps, fields, daily, locking=not preview)
        note_updates = []
        edits, clears = prepare(payload, observer, deleting, state, form, fields, stamps, offset, rows, note_updates)
        if not preview:
            existing = {(int(pk), stamps[i]) for i,row in enumerate(rows) for pk in row['cells']}
            if note_updates:
                from .observation_remarks import write_notes
                write_notes(cursor, station, daily, note_updates)
            if edits or clears:
                write(cursor, station, daily, offset, edits, clears, existing)
        return dict(saved=len(edits)+len(note_updates), cleared=len(clears))
