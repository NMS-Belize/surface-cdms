"""Monthly capture only. Other users of the daily decoder keep their existing writer."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from dateutil.parser import isoparse
from django.db import connection, transaction
from psycopg2.extras import execute_values

from wx.decoders.insert_raw_data_daily import get_data, insert_columns
from wx.models import StationVariable
from wx import capture_stations


def _normalize(records, station_id, month, zone):
    cells = {}
    for record in records:
        row = list(record)
        if len(row) != 18 or int(row[0]) != station_id or row[14] is not True:
            raise ValueError("Expected one station and daily capture rows.")
        stamp = isoparse(row[3]) if isinstance(row[3], str) else row[3]
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=zone)
        stamp = stamp.astimezone(zone)
        if stamp.strftime("%Y-%m") != month or stamp.time() != datetime.min.time():
            raise ValueError("Expected station-local midnight in the selected month.")
        row[0], row[1], row[3] = station_id, int(row[1]), stamp
        key = (stamp.date(), row[1])
        if key in cells or row[1] < 0:
            raise ValueError("Duplicate or invalid monthly cell.")
        cells[key] = tuple(row)
    return cells


def _locked_cells(cursor, station_id, cells, zone):
    # Serialize monthly workers even for days with no existing observations.
    cursor.execute("SELECT pg_advisory_xact_lock(742016, %s)", [station_id])
    groups = defaultdict(list)
    for day, variable in sorted(cells):
        groups[day].append(variable)
    protected = set()
    existing = defaultdict(list)
    for day, ids in groups.items():
        start = datetime.combine(day, datetime.min.time(), tzinfo=zone)
        end = start + timedelta(days=1)
        # Include ALL frequencies. A protected intraday value locks the entire cell.
        cursor.execute("""
            SELECT variable_id, datetime, is_validated
            FROM raw_data
            WHERE station_id=%s AND variable_id=ANY(%s)
              AND datetime >= %s AND datetime < %s
            ORDER BY datetime, variable_id FOR UPDATE
        """, [station_id, ids, start, end])
        for variable, stamp, validated in cursor.fetchall():
            key = (day, variable)
            existing[key].append(stamp)
            if validated:
                protected.add(key)
    return protected, existing


def _replace(cursor, station_id, eligible, existing, offset):
    # Abort before deleting if the existing QC pipeline drops or changes a key.
    prepared = get_data([eligible[k] for k in sorted(eligible)], utc_offset_minutes=offset)
    wanted = {(station_id, v, row[3]) for (_, v), row in eligible.items()}
    if (len(prepared) != len(wanted) or
            {(r[0], r[1], r[2]) for r in prepared} != wanted or
            any(not r[13] for r in prepared)):
        raise ValueError("QC did not prepare exactly the requested daily cells.")

    old = [(key[1], stamp) for key in sorted(eligible) for stamp in existing[key]]
    if old:
        # Only remove keys actually inspected and locked above.
        cursor.execute("""
            DELETE FROM raw_data AS r
            USING unnest(%s::int[], %s::timestamptz[]) AS old(variable_id, dt)
            WHERE r.station_id=%s AND r.variable_id=old.variable_id AND r.datetime=old.dt
              AND r.datetime BETWEEN %s AND %s AND r.is_validated IS NOT TRUE
            RETURNING r.variable_id, r.datetime
        """, [[v for v, _ in old], [stamp for _, stamp in old], station_id,
              min(t for _, t in old), max(t for _, t in old)])
        if set(cursor.fetchall()) != set(old):
            raise RuntimeError("Stored data changed during replacement. Reload and retry.")

    # Columns come exclusively from the installed daily decoder. No user identifiers.
    saved = execute_values(cursor, """
        INSERT INTO raw_data (""" + ", ".join(insert_columns) + """)
        VALUES %s
        ON CONFLICT (station_id, variable_id, datetime) DO NOTHING
        RETURNING station_id, variable_id, datetime
    """, prepared, fetch=True)
    if len(saved) != len(wanted) or set(saved) != wanted:
        raise RuntimeError("Daily replacement was incomplete. Transaction rolled back.")

    days = sorted({day for day, _ in eligible})
    cursor.execute("""
        INSERT INTO wx_dailysummarytask (station_id, date, created_at, updated_at)
        SELECT %s, day, NOW(), NOW() FROM unnest(%s::date[]) AS t(day)
        ORDER BY day ON CONFLICT DO NOTHING
    """, [station_id, days])

    # A deleted test reading can be later than its new midnight replacement.
    # Refresh from actual remaining history, including any later dates.
    ids = sorted({v for _, v in eligible})
    cursor.execute("""
        SELECT variable_id FROM wx_stationvariable
        WHERE station_id=%s AND variable_id=ANY(%s)
        ORDER BY variable_id FOR UPDATE
    """, [station_id, ids])
    known = {row[0] for row in cursor.fetchall()}
    for variable in sorted(set(ids) - known):
        StationVariable.objects.using(connection.alias).get_or_create(
            station_id=station_id, variable_id=variable)
    cursor.execute("""
        WITH latest AS (
            SELECT v.id, r.datetime, r.measured, r.code
            FROM unnest(%s::int[]) AS v(id)
            CROSS JOIN LATERAL (
                SELECT datetime, measured, code FROM raw_data
                WHERE station_id=%s AND variable_id=v.id
                ORDER BY datetime DESC LIMIT 1
            ) AS r
        )
        UPDATE wx_stationvariable AS sv
        SET last_data_datetime=latest.datetime, last_data_value=latest.measured,
            last_data_code=latest.code
        FROM latest WHERE sv.station_id=%s AND sv.variable_id=latest.id
        RETURNING sv.variable_id
    """, [ids, station_id, station_id])
    if {r[0] for r in cursor.fetchall()} != set(ids):
        raise RuntimeError("Could not refresh station metadata.")
    return len(saved), len(old)


def replace_monthly_cells(records, first_day, station_id, utc_offset_minutes):
    station_id = int(station_id)
    offset = int(utc_offset_minutes)
    zone = timezone(timedelta(minutes=offset))
    month = datetime.strptime(str(first_day)[:7], "%Y-%m").strftime("%Y-%m")
    cells = _normalize(records, station_id, month, zone)
    saved = deleted = 0
    protected = set()
    if cells:
        with transaction.atomic(using=connection.alias), connection.cursor() as cursor:
            if not capture_stations.lock_eligible(cursor, station_id, offset, synoptic=False):
                raise ValueError("Daily station eligibility or UTC offset changed. Reload before saving.")
            protected, existing = _locked_cells(cursor, station_id, cells, zone)
            eligible = {k: row for k, row in cells.items() if k not in protected}
            if eligible:
                saved, deleted = _replace(cursor, station_id, eligible, existing, offset)

    return {
        "requested": len(cells), "inserted": saved, "saved": saved,
        "deleted_rows": deleted, "skipped_validated": len(protected),
        "protected": [{"day": d.day, "variable_id": v} for d, v in sorted(protected)],
        "message": f"{saved} saved. {len(protected)} skipped due to validation.",
    }
