"""Update remarks while holding row locks without replacing data or invoking QC."""
from datetime import datetime, timedelta, timezone
from math import isfinite

from django.db import connection

from wx import capture_stations
from wx.capture_form_configuration import check_builtin_columns


def valid_note(value):
    return value is None or (isinstance(value, str) and len(value) <= 1000 and '\x00' not in value)


def same_value(current, original, numeric):
    if current is None or original is None:
        return False
    if numeric:
        try:
            return isfinite(float(original)) and float(current) == float(original)
        except (TypeError, ValueError, OverflowError):
            return False
    return str(current) == str(original)


def write_notes(cursor, station, daily, updates):
    """Caller holds observation row locks and owns the transaction."""
    if not updates:
        return
    cursor.execute("""
        UPDATE raw_data AS r SET remarks = n.note, updated_at = now()
        FROM unnest(%s::int[], %s::timestamptz[], %s::text[]) AS n(id, stamp, note)
        WHERE r.station_id = %s AND r.variable_id = n.id AND r.datetime = n.stamp
          AND r.is_daily = %s AND r.is_validated IS NOT TRUE
          AND r.datetime BETWEEN %s AND %s
        RETURNING r.variable_id
    """, [[v for v,t,n in updates], [t for v,t,n in updates], [n or None for v,t,n in updates],
          station, daily, min(t for v,t,n in updates), max(t for v,t,n in updates)])
    if len(cursor.fetchall()) != len(updates):
        raise ValueError('A reading changed. Reload before saving remarks.')


def targets(slug, period, offset, edits, records):
    daily = slug == 'monthly'
    zone = timezone(timedelta(minutes=int(offset)))
    base = datetime.strptime(period, '%Y-%m' if daily else '%Y-%m-%d').replace(tzinfo=zone)
    occupied = set()
    for record in records:
        when = record[3]
        if isinstance(when, str):
            when = datetime.fromisoformat(when.replace('Z', '+00:00'))
        occupied.add((int(record[1]), when))
    if not isinstance(edits, list):
        raise ValueError('Invalid remark batch.')
    result = {}
    for edit in edits:
        if not isinstance(edit, dict):
            raise ValueError('Invalid remark.')
        pk, slot = edit['id'], edit['slot']
        if (type(pk) is not int or type(slot) is not int or not valid_note(edit['note'])
                or not isinstance(edit['oldNote'], str) or not isinstance(edit['value'], str)
                or not edit['value'].strip()):
            raise ValueError('Invalid remark target.')
        stamp = base.replace(day=slot) if daily else base.replace(hour=slot)
        key = pk, stamp
        if key in occupied or key in result:
            raise ValueError('Duplicate remark target.')
        result[key] = edit
    return result


def apply_builtin(slug, station, period, offset, edits, records, *, preview=False):
    """Check in the request, then check and write in the Celery transaction."""
    wanted = targets(slug, period, offset, edits, records)
    if not wanted:
        return
    daily = slug == 'monthly'
    ids = sorted({pk for pk,stamp in wanted})
    check_builtin_columns(slug, ids)
    start = min(stamp for pk,stamp in wanted)
    stop = max(stamp for pk,stamp in wanted) + (timedelta(days=1) if daily else timedelta(seconds=1))
    with connection.cursor() as cursor:
        if not capture_stations.lock_eligible(cursor, station, offset, synoptic=not daily):
            raise ValueError('Station eligibility or offset changed.')
        if daily and not preview:
            cursor.execute('SELECT pg_advisory_xact_lock(742016, %s)', [int(station)])
        query = """
            SELECT r.variable_id, r.datetime, r.is_daily, r.is_validated,
                   v.variable_type, r.measured, r.code, r.remarks
              FROM raw_data r JOIN wx_variable v ON v.id=r.variable_id
              JOIN unnest(%s::int[], %s::timestamptz[]) AS wanted(id, stamp)
                ON wanted.id=r.variable_id AND r.datetime >= wanted.stamp
               AND r.datetime < wanted.stamp + %s::interval
             WHERE r.station_id=%s AND r.variable_id=ANY(%s)
               AND r.datetime >= %s AND r.datetime < %s
             ORDER BY r.datetime, r.variable_id
        """
        cursor.execute(query + ('' if preview else ' FOR UPDATE OF r'), [
            [k[0] for k in wanted], [k[1] for k in wanted],
            '24 hours' if daily else '1 microsecond', station, ids, start, stop])
        found = {}
        for pk, stamp, is_daily, locked, kind, measured, code, old in cursor.fetchall():
            local = stamp.astimezone(start.tzinfo)
            key = pk, local.replace(hour=0,minute=0,second=0,microsecond=0) if daily else local
            if key not in wanted or (not daily and is_daily is not False):
                continue
            if locked:
                raise ValueError('A reading was validated. Reload before editing.')
            if is_daily == daily:
                # Daily Capture displays the latest daily row for each local date.
                found[key] = (stamp, kind, measured, code, old)
        updates = []
        for key, edit in wanted.items():
            if key not in found:
                raise ValueError('A reading was removed. Reload before editing.')
            stamp, kind, measured, code, old = found[key]
            numeric = kind.lower() == 'numeric'
            if ((old or '') != edit['oldNote'] or
                    not same_value(measured if numeric else code, edit['value'], numeric)):
                raise ValueError('A reading or remark changed. Reload before editing.')
            updates.append((key[0], stamp, edit['note']))
        if not preview:
            write_notes(cursor, station, daily, updates)
