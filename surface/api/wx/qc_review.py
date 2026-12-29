"""Shared rules for the SURFACE observation review page."""
import math
from datetime import datetime, timezone
from decimal import Decimal

MANUAL = {"manual_flag", "proposed_value", "remarks"}
FINAL = {"validated_flag", "consisted", "validated_remarks", "is_validated"}
# Both reads use alias value. Include original QC and measurement changes
# even when another ingestion path doesn't advance updated_at.
VERSION_SQL = """md5(jsonb_build_array(
    value.measured, value.quality_flag, value.is_daily,
    value.manual_flag, value.proposed_value, value.remarks,
    value.validated_flag, value.consisted, value.validated_remarks,
    value.is_validated, extract(epoch from value.updated_at),
    value.qc_range_quality_flag, value.qc_step_quality_flag,
    value.qc_persist_quality_flag
)::text)"""


def instant(text):
    if not isinstance(text, str):
        raise ValueError("Each observation requires its UTC timestamp.")
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            raise ValueError
        return dt.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise ValueError("Invalid observation timestamp.")


def check_fields(changes, *, can_review, can_validate):
    if MANUAL.intersection(changes) and not can_review:
        raise PermissionError("Manual review write permission required.")
    if FINAL.intersection(changes) and not can_validate:
        raise PermissionError("Climatologist read and write permissions required.")


def check_request(rows, single, can_validate, flags, *, can_review=False):
    if not isinstance(rows, list) or not rows:
        raise ValueError("Select at least one observation.")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"datetime", "version", "changes"}:
            raise ValueError("Reload observations before saving.")
        dt = instant(row["datetime"])
        if dt in seen:
            raise ValueError("Duplicate timestamp in request.")
        seen.add(dt)
        if not isinstance(row["version"], str) or len(row["version"]) != 32:
            raise ValueError("Reload to obtain the observation version.")
        changes = row["changes"]
        if not isinstance(changes, dict) or not changes or changes.keys() - MANUAL - FINAL:
            raise ValueError("Invalid review fields.")
        check_fields(changes, can_review=can_review, can_validate=can_validate)
        if single:
            if len(rows) != 1 or set(changes) != {"is_validated"} or changes["is_validated"] is not False:
                raise ValueError("Only an individual unvalidation is allowed here.")
        elif "is_validated" in changes and changes["is_validated"] is not True:
            raise ValueError("Unvalidate individually.")
        for key, value in changes.items():
            if value is None:
                continue
            if key in ("manual_flag", "validated_flag"):
                allowed = flags if key == "manual_flag" else {1, 4, 5}
                if type(value) is not int or value not in allowed:
                    raise ValueError("Invalid quality flag.")
            if key in ("remarks", "validated_remarks"):
                if not isinstance(value, str) or len(value) > 120:
                    raise ValueError("Remarks must contain at most 120 characters.")
            if key in ("proposed_value", "consisted"):
                if type(value) not in (int, float) or not math.isfinite(value):
                    raise ValueError("Enter a finite number or leave the value blank.")


def prepare(current, request, missing, single=False, can_validate=False, *, can_review=False):
    """Run against locked database state. ValueError identifies a skipped row."""
    delta = request["changes"].copy()
    check_fields(delta, can_review=can_review, can_validate=can_validate)
    if current["is_validated"] and not single:
        raise ValueError("Already validated")
    if request["version"] != current["version"]:
        raise ValueError("Changed since loading. Reload before retrying.")
    if single:
        if not current["is_validated"] or set(delta) != {"is_validated"} or delta["is_validated"] is not False:
            raise ValueError("Only a locked observation can be unvalidated.")
        return delta
    if delta.get("is_validated", True) is not True:
        raise ValueError("Unvalidate individually")
    if {"manual_flag", "proposed_value"}.intersection(delta):
        flag = delta.get("manual_flag", current["manual_flag"])
        if flag == 4:
            # Use the locked observation, including a real zero rainfall reading.
            measured = current["measured"]
            if (measured is None or not math.isfinite(measured)
                    or Decimal(str(measured)) == Decimal(str(missing))):
                raise ValueError("Good requires a usable measured value.")
            proposed = delta.get("proposed_value")
            if proposed is not None and Decimal(str(proposed)) != Decimal(str(measured)):
                raise ValueError("Good requires the proposed value to match the measurement.")
            delta["proposed_value"] = measured
        elif flag in (None, 1):
            if delta.get("proposed_value") is not None:
                raise ValueError("This manual flag cannot have a proposal")
            delta["proposed_value"] = None
        elif current["manual_flag"] == 4:
            # Drop the automatic copy unless the officer supplied a new correction.
            delta.setdefault("proposed_value", None)
    if FINAL.intersection(delta):
        flag = delta.get("validated_flag", current["validated_flag"])
        value = delta.get("consisted", current["consisted"])
        if flag == 5:
            delta["consisted"] = float(missing)
        else:
            if delta.get("is_validated"):
                if flag != 4:
                    raise ValueError("Choose Good or Missing")
                if value is None:
                    value = current["measured"]
                    if value is None or not math.isfinite(value):
                        raise ValueError("No usable measured value")
                    delta["consisted"] = value
            if value is not None and Decimal(str(value)) == Decimal(str(missing)):
                raise ValueError("The missing value requires the Missing flag")
    return delta
