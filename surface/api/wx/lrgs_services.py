"""LRGS retrieval helpers. No Celery imports here, so services are unit-testable."""

import contextlib
import hashlib
import datetime as dt
import ipaddress
import logging
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import pytz
from django.conf import settings
from django.db import connection
from django.db.models import Q
from django.utils import timezone

from wx.lrgs_decode import CODES, DECODER_MAP, ConfigurationError, profile
from wx.models import LRGSConfiguration, NoaaDcpsStation

log = logging.getLogger(__name__)
UTC = pytz.UTC
HEADER_RE = re.compile(rb"^[0-9a-fA-F]{8}[0-9]{11}.{13}[0-9]{5}$", re.DOTALL)
DCP_RE = re.compile(r"^[0-9a-fA-F]{8}$")
# Limit the size of one LRGS subprocess result so a large backfill cannot exhaust
# the Celery worker. Adjust for the actual operational message volume if needed.
MAX_RESPONSE_BYTES = 64 * 1024 * 1024


@dataclass(frozen=True)
class LRGSSettings:
    host: str
    port: int
    username: str
    password: str
    max_interval_hours: int


def get_lrgs_settings():
    """Read settings from DB each call so Celery workers need no restart.

    Initially use the existing settings / environment variables. A saved singleton
    overrides *all* fields; a partially populated configuration is not allowed.
    """
    item = LRGSConfiguration.objects.filter(pk=1).first()
    if item:
        return LRGSSettings(item.server_host, item.server_port, item.username,
                            item.password, item.max_interval_hours)
    return LRGSSettings(
        host=str(settings.LRGS_SERVER_HOST),
        port=int(settings.LRGS_SERVER_PORT),
        username=str(settings.LRGS_USER),
        password=str(settings.LRGS_PASSWORD),
        max_interval_hours=int(settings.LRGS_MAX_INTERVAL),
    )


def lrgs_abs_time(value):
    """The LRGS absolute GMT format is YYYY/DDD HH:MM:SS (DDD=day-of-year)."""
    value = value.astimezone(UTC)
    return value.strftime("%Y/%j %H:%M:%S")


def search_criteria(dcp_address, start, end, first_channel=None):
    """Build a bounded UTC query with validated DCP/channel parameters."""
    if not DCP_RE.fullmatch(dcp_address):
        raise ValueError("DCP address must contain exactly eight hexadecimal characters.")
    if not (timezone.is_aware(start) and timezone.is_aware(end) and start < end):
        raise ValueError("Invalid UTC retrieval window.")
    lines = [f"DRS_SINCE: {lrgs_abs_time(start)}",
             f"DRS_UNTIL: {lrgs_abs_time(end)}",
             f"DCP_ADDRESS: {dcp_address.upper()}"]
    if first_channel is not None:
        channel = int(first_channel)
        if channel < 0 or channel > 999:
            raise ValueError("Invalid DCP receive channel.")
        # Match the channel syntax already used by SURFACE; if you find that
        # a specific LRGS version expects only 'CHANNEL: 123', adjust here.
        lines.append(f"CHANNEL: |{channel}")
    return "\n".join(lines) + "\n"


def iter_utc_windows(start, end, max_hours):
    """Small windows keep memory/response sizes bounded for historical pulls."""
    chunk = dt.timedelta(hours=min(max(1, int(max_hours)), 24))
    while start < end:
        next_end = min(start + chunk, end)
        yield start, next_end
        start = next_end


@dataclass(frozen=True)
class ReceivedMessage:
    timestamp: dt.datetime
    raw: bytes


def split_lrgs_messages(output: bytes) -> Iterator[ReceivedMessage]:
    """Decode LRGS 37-byte headers + length-delimited payloads.

    The default getDcpMessages output consists of consecutive messages. Each
    header carries a five-digit byte length at positions 32..36. Do not guess
    a boundary by splitting on newlines: payloads may contain newlines.

    Fail CLOSED if the output is malformed instead of sending unfiltered data
    to station decoders; doing otherwise could violate association date rules.
    Confirm against sample output from the deployed LRGS client before rollout.
    """
    pos = 0
    while pos < len(output):
        # A CR/LF separator is allowed between records, but never removed
        # from within a payload because we skip only at a header boundary.
        while pos < len(output) and output[pos:pos+1] in (b"\n", b"\r"):
            pos += 1
        if pos == len(output):
            break
        header = output[pos:pos+37]
        if len(header) != 37 or not HEADER_RE.fullmatch(header):
            raise ValueError(f"Invalid LRGS message header at byte {pos}.")
        try:
            received = UTC.localize(dt.datetime.strptime(
                header[8:19].decode("ascii"), "%y%j%H%M%S"))
        except (UnicodeError, ValueError) as exc:
            raise ValueError("Invalid received timestamp in LRGS header.") from exc
        length = int(header[32:37])
        payload_end = pos + 37 + length
        if payload_end > len(output):
            raise ValueError("Truncated LRGS payload; refusing partial routing.")
        yield ReceivedMessage(timestamp=received, raw=output[pos:payload_end])
        pos = payload_end


def applicable_associations(dcp, received):
    """Route by *message receive time* rather than worker execution time."""
    from django.db.models import Q
    return list(NoaaDcpsStation.objects.select_related("station", "decoder").filter(
        noaa_dcp=dcp, start_date__lte=received
    ).filter(Q(end_date__isnull=True) | Q(end_date__gt=received)))


@contextlib.contextmanager
def dcp_advisory_lock(dcp_id):
    """Session-level PostgreSQL lock excludes concurrent scheduled/manual pulls.

    Do not hold a DB transaction open during the network call. The lock uses a
    reserved integer namespace and is always released before a worker exits.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", [82611, dcp_id])
        locked = cursor.fetchone()[0]
    try:
        yield bool(locked)
    finally:
        if locked:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [82611, dcp_id])


class PullError(RuntimeError):
    """Messages safe to show to operators."""


def retrieve_raw_messages(dcp, start, end):
    """Use an isolated .sc file; never share LRGS_CS_FILE_PATH across tasks.

    The password is a command-line argument because that is how the existing
    LRGS client is invoked. Never log argv, stdout/stderr or the password.
    Operators should restrict who can inspect process command lines.
    """
    config = get_lrgs_settings()
    criteria = search_criteria(dcp.dcp_address, start, end, dcp.first_channel)
    exe = str(settings.LRGS_EXECUTABLE_PATH)
    timeout_seconds = int(getattr(settings, "LRGS_PULL_TIMEOUT_SECONDS", 180))

    with tempfile.TemporaryDirectory(prefix="surface_lrgs_") as directory:
        criteria_file = Path(directory) / "request.sc"
        criteria_file.write_text(criteria, encoding="ascii")
        # Sensitive downloaded data is stored on disk only for this request.
        output_file = Path(directory) / "output.bin"
        args = [exe, "-h", config.host, "-p", str(config.port), "-u",
                config.username, "-P", config.password, "-f", str(criteria_file)]
        try:
            with output_file.open("wb") as out:
                result = subprocess.run(args, shell=False, stdout=out,
                                        stderr=subprocess.PIPE,
                                        timeout=timeout_seconds, check=False)
        except subprocess.TimeoutExpired as exc:
            raise PullError("LRGS timed out. Check connectivity or request a shorter period.") from exc
        except OSError as exc:
            raise PullError("LRGS client executable could not be started.") from exc
        if result.returncode != 0:
            # Do not show raw stderr: the external program may echo credentials.
            raise PullError(f"LRGS client exited with code {result.returncode}. Check server access, credentials and search criteria.")
        if output_file.stat().st_size > MAX_RESPONSE_BYTES:
            raise PullError("Response exceeded 64 MB. Request a shorter period.")
        return output_file.read_bytes()


def decoder_profile(name):
    from wx.models import VariableFormat
    if name not in DECODER_MAP:
        raise ConfigurationError('Select a registered decoder for this association.')
    return profile(name, VariableFormat.objects.filter(
        format_id=DECODER_MAP[name].LRGS_FORMAT_ID
    ).values_list('lookup_key', 'interval_id', 'interval__seconds'))


def archive(message, dcp):
    from django.db import transaction
    from wx.models import DcpMessages, LRGSFrame
    raw = message.raw
    digest = hashlib.sha256(str(dcp.pk).encode('ascii') + b':' + raw).hexdigest()
    if LRGSFrame.objects.filter(digest=digest, message__noaa_dcp=dcp).exists():
        return False
    # Text is for display. Keep byte-exact originals, including non-ASCII and NULs.
    body = raw[37:].decode('ascii', errors='replace').replace('\x00', '\ufffd')
    with transaction.atomic():
        try:
            header = raw[:37].decode('ascii')
            if not header.isprintable():
                raise ValueError
        except (ValueError, UnicodeError) as exc:
            raise PullError('Invalid characters in LRGS header. Check the client output.') from exc
        obj = DcpMessages.create(dcp.dcp_address + header[8:], body)
        defaults = {field.attname: getattr(obj, field.attname)
                    for field in DcpMessages._meta.fields
                    if not field.primary_key and field.name not in
                    ('noaa_dcp', 'datetime', 'created_at', 'updated_at')}
        row, created = DcpMessages.objects.get_or_create(
            noaa_dcp=dcp, datetime=message.timestamp, defaults=defaults)
        variant = not created and row.lrgs_frames.exists()
        LRGSFrame.objects.get_or_create(digest=digest, defaults={'message': row, 'raw': raw})
        return variant


def new_report():
    return dict(windows=0, total=0, messages=0, data=0, notices=0, unknown=0,
                unmatched=0, deliveries=0, decoded=0, attempted=0, inserted=0, updated=0, override_data_on_conflict=False,
                conflicts=0, errors=0, warnings=0, issues={}, codes={})


def issue(report, text, count=1, warning=False):
    report['warnings' if warning else 'errors'] += count
    issues = report['issues']
    if len(issues) >= 40 and text not in issues:
        text = 'Additional issues'
    issues[text] = issues.get(text, 0) + count


def process_window(dcp, messages, associations, profiles, report, insert):
    batches = {}
    for message in messages:
        if message.raw[:8].decode('ascii').upper() != dcp.dcp_address.upper():
            raise PullError('An unexpected DCP address was returned. Check the LRGS search criteria.')
    for msg in messages:
        report['messages'] += 1
        if archive(msg, dcp):
            issue(report, 'Multiple versions at one receive time. The archive retains each version.', warning=True)
        code = chr(msg.raw[19])
        codes = report['codes']
        codes[code] = codes.get(code, 0) + 1
        if code not in ('G', '?'):
            if code in CODES:
                report['notices'] += 1
                issue(report, CODES[code] + ' (' + code + '). Notice archived without decoding.', warning=True)
            else:
                report['unknown'] += 1
                issue(report, 'Unrecognized transmission code. Inspect the archived message.')
            continue
        report['data'] += 1
        if code == '?':
            issue(report, 'Parity error. Check measurements against the original transmission.', warning=True)
        matched = False
        for a in associations:
            if msg.timestamp < a.start_date or (a.end_date and msg.timestamp >= a.end_date):
                continue
            matched = True
            name = a.decoder.name
            if name not in profiles:
                try:
                    profiles[name] = decoder_profile(name)
                except ConfigurationError as exc:
                    profiles[name] = str(exc)
            config = profiles[name]
            label = getattr(a.station, 'name', None) or str(a.station)
            code = getattr(a.station, 'code', None)
            prefix = (f'{label} ({code})' if code else label) + ' · '
            if isinstance(config, str):
                issue(report, prefix + config)
                continue
            # Each association selects its own decoder, even on a shared DCP.
            try:
                rows, problems = DECODER_MAP[name].decode_message(
                    station_id=a.station_id,
                    header_date=msg.timestamp,
                    payload=msg.raw[37:],
                    interval_lookup_table=config.interval_lookup_table,
                )
            except Exception as exc:
                log.error('LRGS association %s decoder error (%s)', a.pk, type(exc).__name__)
                issue(report, prefix + f'{name} failed. Check the archived payload and mapping.')
                continue
            for reason, count in problems.items():
                issue(report, prefix + reason, count)
            if rows:
                report['deliveries'] += 1
                report['decoded'] += len(rows)
                batches.setdefault(a.pk, (a.station_id, []))[1].extend(rows)
        if not matched:
            report['unmatched'] += 1
            issue(report, 'No station assignment at reception. Check association dates.')

    for station, rows in batches.values():
        committed = False

        def record_counts(attempted, inserted, updated=0):
            nonlocal committed
            committed = True
            report['attempted'] += attempted
            report['inserted'] += inserted
            report['updated'] += updated
            report['conflicts'] += attempted - inserted - updated
            if attempted < len(rows):
                issue(report, f'Station {station} · Observations omitted during QC preparation',
                      len(rows) - attempted)
        try:
            if report['override_data_on_conflict']:
                insert(rows, override_data_on_conflict=True, on_commit_counts=record_counts)
            else:
                insert(rows, on_commit_counts=record_counts)
            if not committed:
                raise PullError('Insertion counts unavailable. Check the installed insert_lrgs_raw_data module.')
        except PullError:
            raise
        except Exception as exc:
            log.error('LRGS station %s write stage failed (%s)', station, type(exc).__name__)
            reason = ('Observations committed but station metadata refresh failed.' if committed else
                      'QC or database write failed. Verify station variables and database availability.')
            issue(report, f'Station {station} · {reason}')


def outcome(r, aborted=False):
    if aborted or r['errors']:
        if r['attempted']:
            return 'partial', 'Partially completed'
        if not aborted and r['data'] and r['unmatched'] == r['data']:
            return 'failed', 'No matching station'
        return 'failed', 'Processing failed'
    if not r['messages']:
        return 'success', 'No messages'
    if not r['data']:
        return 'success', 'Notices only'
    if r['warnings']:
        return 'success', 'Completed with warnings'
    if r['updated']:
        return 'success', 'Completed' if r['inserted'] else 'Updated'
    if r['conflicts'] and not r['inserted']:
        return 'success', 'No new rows'
    return 'success', 'Completed'


def run_retrieval_for_dcp(dcp, since_utc, until_utc, report, checkpoint):
    from wx.decoders.insert_lrgs_raw_data import insert
    # The session which owns the DCP lock must survive the network call.
    # Stop before a station write if the worker reconnected or lost its session.
    lock_session = connection.connection

    def guarded_insert(*args, **kwargs):
        if connection.connection is not lock_session or not connection.is_usable():
            raise PullError('Lost the LRGS database session. Check earlier saves before retrying.')
        return insert(*args, **kwargs)

    profiles = {}
    associations = list(NoaaDcpsStation.objects.select_related('decoder', 'station').filter(
        noaa_dcp=dcp, start_date__lt=until_utc
    ).filter(Q(end_date__isnull=True) | Q(end_date__gt=since_utc)))
    windows = list(iter_utc_windows(since_utc, until_utc, get_lrgs_settings().max_interval_hours))
    report['total'] = len(windows)
    for start, end in windows:
        report['window_start'] = start.isoformat()
        report['window_end'] = end.isoformat()
        checkpoint()
        try:
            raw = retrieve_raw_messages(dcp, start, end)
            messages = list(split_lrgs_messages(raw))
        except ValueError as exc:
            # Only allow known parser messages to cross the API boundary.
            safe = str(exc) if str(exc).startswith(('Invalid LRGS message header at byte ',
                'Invalid received timestamp', 'Truncated LRGS payload', 'DCP address must',
                'Invalid DCP receive channel')) else 'Invalid LRGS configuration or response.'
            raise PullError(safe + ' Check the DCP and retry this window.') from exc
        process_window(dcp, messages, associations, profiles, report, guarded_insert)
        report['windows'] += 1
        checkpoint()
        del messages, raw
