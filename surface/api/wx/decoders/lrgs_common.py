"""Optional helpers for decoders with UTC HHMM readings and numeric fields."""
import math
import re
from datetime import timedelta


def observation_lines(payload, issues):
    found = False
    for line in re.split(rb'\r\n?|\n', payload):
        if not line.strip():
            continue
        found = True
        try:
            text = line.decode('ascii').strip()
        except UnicodeDecodeError:
            issues['Non-ASCII observation line'] += 1
            continue
        yield text
    if not found:
        issues['Empty transmission payload'] += 1


def observation_time(header_date, hhmm):
    if not re.fullmatch('[0-9]{4}', hhmm):
        raise ValueError('Expected HHMM')
    stamp = header_date.replace(hour=int(hhmm[:2]), minute=int(hhmm[2:]), second=0, microsecond=0)
    if stamp.hour > header_date.hour:
        stamp -= timedelta(days=1)
    return stamp


def numeric_record(station_id, variable, seconds, stamp, token, issues, divisor=1):
    try:
        value = float(token) / divisor
        if not math.isfinite(value):
            raise ValueError
    except ValueError:
        issues[f'Missing or invalid value for variable {variable}'] += 1
        return None
    # QC fields are populated by the LRGS writer.
    return [station_id, variable, seconds, stamp, value] + [None] * 9 + [False]
