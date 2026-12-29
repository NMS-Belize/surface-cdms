"""LRGS-only insertion and QC. Other decoders keep their existing shared writer."""

from contextlib import closing
import datetime
import logging
import time

import pandas as pd
import psycopg2
import pytz
from django.utils import timezone
from psycopg2.extras import execute_values

from tempestas_api import settings
from wx.models import StationVariable, Variable, Station
from wx.quality_control.qc_check import build_qc_context, evaluate_qc_row
from wx.quality_control.helpers import get_prev_measured_bulk

logger = logging.getLogger("surface")


# This list must match the shape/order of the tuples produced by the decoders.
# Example: TOA5 builds tuples like:
# (station_id, variable_id, seconds, datetime, measured, quality_flag, ...)
columns = [
    "station_id",
    "variable_id",
    "seconds",
    "datetime",
    "measured",
    "quality_flag",
    "qc_range_quality_flag",
    "qc_range_description",
    "qc_step_quality_flag",
    "qc_step_description",
    "qc_persist_quality_flag",
    "qc_persist_description",
    "manual_flag",
    "consisted",
    "is_daily",
]


# These are the columns that will actually be inserted into raw_data.
# The order here must match the INSERT statement in insert_query().
insert_columns = [
    "station_id",
    "variable_id",
    "datetime",
    "measured",
    "quality_flag",
    "qc_range_quality_flag",
    "qc_range_description",
    "qc_step_quality_flag",
    "qc_step_description",
    "qc_persist_quality_flag",
    "qc_persist_description",
    "manual_flag",
    "consisted",
    "is_daily",
    "updated_at",
    "created_at",
]


# These are the QC result columns returned by evaluate_qc_row().
# evaluate_qc_row() returns values in this exact order.
qc_columns = [
    "qc_step_quality_flag",
    "qc_step_description",
    "qc_range_quality_flag",
    "qc_range_description",
    "qc_persist_quality_flag",
    "qc_persist_description",
    "quality_flag",
]


##########################  Functions ##########################
def get_data(raw_data_list):
    """
    Convert decoded raw tuples into rows ready for bulk insertion.
    Main optimization:
    - Older code called qc_thresholds(...) for every row.
    - That caused repeated threshold lookups, station offset lookups, and previous-value lookups.
    - This version groups the data first, then builds QC context once per group.
    A group is:
        station_id + variable_id + seconds + month
    This matters because QC thresholds and previous-value context are normally the same
    for all rows in one group.
    Additional optimization:
    - Use pandas groupby() once and reuse the grouped DataFrames.
    - This avoids repeatedly scanning/filtering the full DataFrame for each group.
    """
    start_total = time.perf_counter()
    now = timezone.now()
    df = pd.DataFrame(raw_data_list, columns=columns)
    logger.info(
        "insert_lrgs_raw_data get_data input | raw_data_list=%s | df_rows=%s",
        len(raw_data_list),
        len(df),
    )
    if df.empty:
        logger.warning("insert_lrgs_raw_data get_data received empty dataframe.")
        return []

    # Some decoders may pass station_id / variable_id as strings.
    # We normalize them once here so all later comparisons are int-to-int.
    df["station_id"] = pd.to_numeric(df["station_id"]).astype(int)
    df["variable_id"] = pd.to_numeric(df["variable_id"]).astype(int)
    df["seconds"] = pd.to_numeric(df["seconds"]).astype(int)

    # Add insertion timestamps; QC month is calculated after loading station offsets.
    df["created_at"] = now
    df["updated_at"] = now
    after_df_setup = time.perf_counter()
    reads = []

    # Timing buckets. These logs help us see exactly where time is being spent.
    total_prev_bulk_lookup = 0
    total_station_offset_lookup = 0
    total_month_calculation = 0
    total_variable_lookup = 0
    total_data_batch = 0
    total_build_context = 0
    total_apply_qc = 0
    total_extend_reads = 0

    # Fetch offsets before grouping so QC months follow each station's local calendar.
    t0 = time.perf_counter()
    station_ids = {int(station_id) for station_id in df["station_id"].unique()}
    station_offsets = dict(
        Station.objects.filter(id__in=station_ids).values_list(
            "id", "utc_offset_minutes"
        )
    )
    total_station_offset_lookup += time.perf_counter() - t0

    missing_station_ids = station_ids - station_offsets.keys()
    if missing_station_ids:
        raise ValueError(
            "Missing station or utc_offset_minutes for station_id values: "
            f"{sorted(missing_station_ids)}"
        )

    logger.info(
        "insert_lrgs_raw_data station offsets | station_ids=%s | offsets_loaded=%s",
        len(station_ids),
        len(station_offsets),
    )

    # Cache each station's timezone rather than reconstructing it for every row.
    station_timezones = {
        station_id: pytz.FixedOffset(offset)
        for station_id, offset in station_offsets.items()
    }

    def get_station_local_month(station_id, observation_dt):
        dt = pd.Timestamp(observation_dt)
        if pd.isna(dt):
            raise ValueError("Observation datetime cannot be null.")

        # Naive decoder dates are already local; aware dates need local conversion.
        if dt.tzinfo is None:
            return dt.month
        return dt.tz_convert(station_timezones[int(station_id)]).month

    t0 = time.perf_counter()
    df["month"] = [
        get_station_local_month(station_id, observation_dt)
        for station_id, observation_dt in zip(df["station_id"], df["datetime"])
    ]
    total_month_calculation += time.perf_counter() - t0

    # Build grouped data once and reuse it.
    #
    # This replaces the older pattern where we created a grouped/drop_duplicates
    # dataframe and then repeatedly filtered the full dataframe for each group.
    grouped_data = list(
        df.groupby(
            ["station_id", "variable_id", "seconds", "month"],
            sort=False,
        )
    )
    logger.info(
        "insert_lrgs_raw_data grouped | grouped_rows=%s",
        len(grouped_data),
    )
    if not grouped_data:
        logger.warning("insert_lrgs_raw_data get_data produced no grouped rows.")
        return []

    # Load all numeric variable IDs in one query.
    # Only numeric variables go through QC.
    t0 = time.perf_counter()
    variable_ids = {
        int(variable_id)
        for (station_id, variable_id, seconds, month), df_group in grouped_data
    }

    # Safety check:
    # Every decoder must produce variable_id values that exist in wx_variable.
    # If a decoder sends a hardcoded/invalid variable_id, fail here with a clear error
    # instead of later failing with a confusing database constraint error.
    existing_variable_ids = set(
        Variable.objects.filter(
            id__in=variable_ids,
        ).values_list("id", flat=True)
    )
    missing_variable_ids = variable_ids - existing_variable_ids
    if missing_variable_ids:
        raise ValueError(
            "insert_lrgs_raw_data received variable_id values that do not exist in wx_variable: "
            f"{sorted(missing_variable_ids)}"
        )
    numeric_variable_ids = set(
        Variable.objects.filter(
            id__in=variable_ids,
            variable_type="Numeric",
        ).values_list("id", flat=True)
    )
    total_variable_lookup += time.perf_counter() - t0
    logger.info(
        "insert_lrgs_raw_data numeric vars | all_variable_ids=%s | numeric_variable_ids=%s",
        len(variable_ids),
        len(numeric_variable_ids),
    )

    # STEP QC needs the previous valid measured value before the first row in each group.
    # Instead of querying raw_data per row/group, we collect all requests and fetch them in bulk.
    t0 = time.perf_counter()
    prev_requests = []
    for (station_id, variable_id, seconds, month), df_group in grouped_data:
        station_id = int(station_id)
        variable_id = int(variable_id)
        seconds = int(seconds)
        month = int(month)
        if variable_id not in numeric_variable_ids:
            continue
        if df_group.empty:
            continue
        # We only need the previous DB value before the earliest record in this batch.
        first_datetime = df_group["datetime"].min()
        group_key = f"{station_id}|{variable_id}|{seconds}|{month}"
        prev_requests.append({
            "key": group_key,
            "station_id": station_id,
            "variable_id": variable_id,
            "before_datetime": first_datetime,
        })
    logger.info(
        "insert_lrgs_raw_data prev_requests | count=%s",
        len(prev_requests),
    )

    # The bulk STEP lookup searches up to 30 days before each group's
    # first observation. A result of (None, None) means no valid measured
    # value was found within that 30-day window. Do not fall back to one
    # database query per observation, because that can become extremely slow
    # when the database is under load. Note the default is 7
    previous_measured_lookup = get_prev_measured_bulk(
        prev_requests,
        lookback_days=30,
    )
    total_prev_bulk_lookup += time.perf_counter() - t0
    logger.info(
        "insert_lrgs_raw_data prev_lookup results | requested=%s | returned=%s",
        len(prev_requests),
        len(previous_measured_lookup),
    )

    # Process each group and build insert-ready rows.
    for (station_id, variable_id, seconds, month), df_group in grouped_data:
        station_id = int(station_id)
        variable_id = int(variable_id)
        seconds = int(seconds)
        month = int(month)
        group_key = f"{station_id}|{variable_id}|{seconds}|{month}"
        previous_db_record = previous_measured_lookup.get(group_key)
        # Important:
        # df_group is already the subset for this station/variable/seconds/month.
        # So we do not need to filter df again.
        df1 = df_group.copy()
        # Sorting is important because STEP and persistence checks depend on time order.
        df1.sort_values(by="datetime", inplace=True)
        count = len(df1)
        if count == 0:
            logger.debug(
                "Skipping station_id=%s, variable_id=%s, seconds=%s, month=%s because found 0 records.",
                station_id,
                variable_id,
                seconds,
                month,
            )
            continue
        logger.debug(
            "Processing station_id=%s, variable_id=%s, seconds=%s, month=%s, records=%s.",
            station_id,
            variable_id,
            seconds,
            month,
            count,
        )
        process_qc = variable_id in numeric_variable_ids
        if process_qc:
            station_offset = station_offsets.get(station_id)
            if station_offset is None:
                raise ValueError(
                    f"Missing utc_offset_minutes for station_id={station_id}"
                )
            # data_batch is the current batch for this specific station/variable/month.
            # It is used by STEP and persistence QC to compare against nearby rows.
            t0 = time.perf_counter()
            data_batch = df1[["datetime", "measured"]].to_dict(orient="records")
            total_data_batch += time.perf_counter() - t0
            # Build reusable QC context once for the whole group.
            t0 = time.perf_counter()
            qc_context = build_qc_context(
                station_id=station_id,
                variable_id=variable_id,
                month=month,
                data_batch=data_batch,
                station_offset=station_offset,
                previous_db_record=previous_db_record,
            )
            total_build_context += time.perf_counter() - t0
            # Apply QC to each row, but reuse the context instead of rebuilding it.
            t0 = time.perf_counter()
            df1[qc_columns] = df1.apply(
                lambda row: evaluate_qc_row(
                    row=row,
                    station_id=station_id,
                    variable_id=variable_id,
                    qc_context=qc_context,
                ),
                axis=1,
                result_type="expand",
            )
            total_apply_qc += time.perf_counter() - t0
            # .replace(...) must be assigned back; otherwise pandas does not update df1.
            df1["qc_step_description"] = df1["qc_step_description"].replace("", None)
            df1["qc_range_description"] = df1["qc_range_description"].replace("", None)
            df1["qc_persist_description"] = df1["qc_persist_description"].replace("", None)
        else:
            # Non-numeric variables keep their code in other decoders, but this insert_lrgs_raw_data
            # format does not include a code column, so measured is set to MISSING_VALUE.
            for qc_column in qc_columns:
                if qc_column not in df1.columns:
                    df1[qc_column] = None
            df1 = df1.assign(measured=settings.MISSING_VALUE)
        # raw_data.quality_flag is NOT NULL.
        # If QC did not run, or a decoder left the overall quality flag empty,
        # mark the row as "Not checked".
        #
        # QualityFlag:
        # 1 = Not checked
        # 2 = Suspicious
        # 3 = Bad
        # 4 = Good
        df1["quality_flag"] = df1["quality_flag"].fillna(1)
        # Convert the dataframe group into rows matching insert_columns.
        t0 = time.perf_counter()
        prepared_rows = df1[insert_columns].values.tolist()
        reads.extend(prepared_rows)
        total_extend_reads += time.perf_counter() - t0
        logger.debug(
            "insert_lrgs_raw_data prepared group | station_id=%s | variable_id=%s | rows=%s | prepared_rows=%s | process_qc=%s",
            station_id,
            variable_id,
            len(df1),
            len(prepared_rows),
            process_qc,
        )
    end_total = time.perf_counter()
    logger.info(
        "insert_lrgs_raw_data get_data output | reads=%s",
        len(reads),
    )
    logger.info(
        "insert_lrgs_raw_data get_data timing | df_setup: %.2fs | variable_lookup: %.2fs | "
        "station_offset_lookup: %.2fs | month_calc: %.2fs | prev_bulk_lookup: %.2fs | "
        "data_batch: %.2fs | build_context: %.2fs | apply_qc: %.2fs | "
        "extend_reads: %.2fs | total: %.2fs",
        after_df_setup - start_total,
        total_variable_lookup,
        total_station_offset_lookup,
        total_month_calculation,
        total_prev_bulk_lookup,
        total_data_batch,
        total_build_context,
        total_apply_qc,
        total_extend_reads,
        end_total - start_total,
    )
    return reads



def insert_query(reads, override_data_on_conflict, is_manually_reviewed, page_size=100, *, saved_rows=None):
    """
    Bulk insert prepared rows into raw_data.

    This is already efficient because it uses psycopg2 execute_values().
    The expensive part was previously QC preparation, not this insert.
    """

    start = time.perf_counter()
    if type(page_size) is not int or page_size <= 0:
        raise ValueError("page_size must be a positive integer.")

    raw_page_size = page_size
    if page_size != 100:
        seen = set()
        for row in reads:
            key = (row[0], row[1], row[2])
            if key in seen:
                # Preserve the original statement boundaries for duplicate keys.
                # Larger upsert pages can otherwise update one row twice.
                raw_page_size = 100
                logger.info("Duplicate input keys: retaining raw_data page_size=100.")
                break
            seen.add(key)

    raw_seconds = hourly_seconds = daily_seconds = summary_prepare_seconds = 0.0
    connect_start = time.perf_counter()
    with closing(psycopg2.connect(settings.SURFACE_CONNECTION_STRING)) as conn, conn:
        connect_seconds = time.perf_counter() - connect_start
        with conn.cursor() as cursor:

            logger.info(f"Inserting into database #{len(reads)} records.")

            # Only applies to new rows.
            if is_manually_reviewed:
                manual_flag_index = insert_columns.index("manual_flag")

                for row in reads:
                    row[manual_flag_index] = 4

            # Keep the same insert-only SQL for both modes. A separate guarded
            # UPDATE inside this transaction supplies an exact update count.
            on_conflict_sql = " ON CONFLICT DO NOTHING "
            updated_rows = []
            if override_data_on_conflict is True:
                # Multiple samples for a key must not race each other within
                # this batch. Prefer the first sample, as in insert-only mode.
                candidates = {}
                for row in reads:
                    candidates.setdefault(tuple(row[:3]), row)
                reads = list(candidates.values())
                cursor.execute("""
                    CREATE TEMP TABLE lrgs_candidates ON COMMIT DROP AS
                    SELECT station_id, variable_id, datetime, measured, quality_flag,
                           qc_range_quality_flag, qc_range_description,
                           qc_step_quality_flag, qc_step_description,
                           qc_persist_quality_flag, qc_persist_description
                    FROM raw_data WITH NO DATA
                """)
                execute_values(cursor, "INSERT INTO lrgs_candidates VALUES %s",
                               [row[:11] for row in reads], page_size=raw_page_size)
                # Reprocess identical values too. The validation guard is checked
                # by PostgreSQL when it writes, before clearing pending reviews.
                cursor.execute("""
                    UPDATE raw_data AS r
                    SET measured = c.measured,
                        quality_flag = c.quality_flag,
                        qc_range_quality_flag = c.qc_range_quality_flag,
                        qc_range_description = c.qc_range_description,
                        qc_step_quality_flag = c.qc_step_quality_flag,
                        qc_step_description = c.qc_step_description,
                        qc_persist_quality_flag = c.qc_persist_quality_flag,
                        qc_persist_description = c.qc_persist_description,
                        manual_flag = NULL,
                        consisted = NULL,
                        remarks = NULL,
                        proposed_value = NULL,
                        is_validated = FALSE,
                        validated_flag = NULL,
                        validated_remarks = NULL,
                        updated_at = now()
                    FROM lrgs_candidates AS c
                    WHERE r.station_id = c.station_id
                      AND r.variable_id = c.variable_id
                      AND r.datetime = c.datetime
                      AND r.datetime >= %s AND r.datetime <= %s
                      AND r.is_validated IS NOT TRUE
                    RETURNING r.station_id, date_trunc('hour', r.datetime),
                              now(), now(), r.is_daily, r.variable_id, r.datetime, r.measured
                """, (min(row[2] for row in reads), max(row[2] for row in reads)))
                updated_rows = cursor.fetchall()

            query_start = time.perf_counter()
            # Only LRGS requests actual saved values for StationVariable metadata.
            extra_columns = ", variable_id, datetime, measured" if saved_rows is not None else ""
            inserted_raw_data = execute_values(cursor, f"""
                INSERT INTO raw_data (
                    station_id,
                    variable_id,
                    datetime,
                    measured,
                    quality_flag,
                    qc_range_quality_flag,
                    qc_range_description,
                    qc_step_quality_flag,
                    qc_step_description,
                    qc_persist_quality_flag,
                    qc_persist_description,
                    manual_flag,
                    consisted,
                    is_daily,
                    updated_at,
                    created_at
                )
                VALUES %s
                {on_conflict_sql}
                RETURNING station_id, date_trunc('hour', datetime), now(), now(), is_daily{extra_columns}
            """, reads, fetch=True, page_size=raw_page_size)
            created_count = len(inserted_raw_data)
            inserted_raw_data.extend(updated_rows)
            raw_seconds = time.perf_counter() - query_start
            summary_start = time.perf_counter()

            if inserted_raw_data:
                distinct_raw_data = {row[:5] for row in inserted_raw_data}

                # Hourly summary task only needs station + hour.
                filtered_raw_data = set(
                    map(
                        lambda raw_data: (
                            raw_data[0],
                            raw_data[1],
                            raw_data[2],
                            raw_data[3],
                        ),
                        distinct_raw_data,
                    )
                )

                if filtered_raw_data:
                    summary_prepare_seconds += time.perf_counter() - summary_start
                    query_start = time.perf_counter()
                    execute_values(cursor, """
                        INSERT INTO wx_hourlysummarytask (
                            station_id,
                            datetime,
                            updated_at,
                            created_at
                        )
                        VALUES %s
                        ON CONFLICT DO NOTHING
                    """, filtered_raw_data, page_size=page_size)
                    hourly_seconds = time.perf_counter() - query_start
                    summary_start = time.perf_counter()

                    # Daily summary dates must be based on station local time.
                    station_id = reads[0][0]
                    station_fixed_offset = pytz.FixedOffset(
                        Station.objects.get(pk=station_id).utc_offset_minutes
                    )

                    filtered_raw_data = map(
                        lambda raw_data: (
                            raw_data[0],
                            raw_data[1].astimezone(station_fixed_offset).date(),
                            raw_data[2],
                            raw_data[3],
                        ),
                        filtered_raw_data,
                    )

                    filtered_raw_data = set(filtered_raw_data)

                    summary_prepare_seconds += time.perf_counter() - summary_start
                    query_start = time.perf_counter()
                    execute_values(cursor, """
                        INSERT INTO wx_dailysummarytask (
                            station_id,
                            date,
                            updated_at,
                            created_at
                        )
                        VALUES %s
                        ON CONFLICT DO NOTHING
                    """, filtered_raw_data, page_size=page_size)
                    daily_seconds = time.perf_counter() - query_start

        commit_start = time.perf_counter()
        conn.commit()
        commit_seconds = time.perf_counter() - commit_start

    logger.info(
        "insert_lrgs_raw_data insert_query breakdown | raw_page_size=%s | "
        "summary_page_size=%s | affected_rows=%s | connect=%.3fs | raw=%.3fs | "
        "summary_prepare=%.3fs | hourly_tasks=%.3fs | daily_tasks=%.3fs | commit=%.3fs",
        raw_page_size, page_size, len(inserted_raw_data), connect_seconds,
        raw_seconds, summary_prepare_seconds, hourly_seconds, daily_seconds,
        commit_seconds,
    )

    logger.info(
        "insert_lrgs_raw_data insert_query timing | records=%s | total=%.2fs",
        len(reads),
        time.perf_counter() - start,
    )

    if saved_rows is not None:
        saved_rows.extend((r[0], r[5], r[6], r[7]) for r in inserted_raw_data)
    return created_count, len(updated_rows)


def update_stationvariable(reads):
    """
    Update StationVariable.last_data_* with the latest value in this batch.

    Optimized version:
    - Reduces reads to one latest observation per station/variable.
    - Fetches existing StationVariable rows in bulk.
    - Creates missing StationVariable rows in bulk.
    - Updates changed StationVariable rows in bulk.

    This avoids doing get_or_create() and save() once per variable.
    """

    start = time.perf_counter()

    # First reduce the batch to one latest observation per station/variable.
    update_station_variable = {}

    for read in reads:
        station_id = read[0]
        variable_id = read[1]
        observation_datetime = read[2]
        observation_value = read[3]

        key = (station_id, variable_id)

        if key not in update_station_variable:
            update_station_variable[key] = {
                "station_id": station_id,
                "variable_id": variable_id,
                "datetime": observation_datetime,
                "value": observation_value,
            }
        else:
            previous = update_station_variable[key]

            if previous["datetime"] < observation_datetime:
                update_station_variable[key] = {
                    "station_id": station_id,
                    "variable_id": variable_id,
                    "datetime": observation_datetime,
                    "value": observation_value,
                }

    if not update_station_variable:
        logger.info(
            "insert_lrgs_raw_data update_stationvariable timing | station_variables=0 | total=%.2fs",
            time.perf_counter() - start,
        )
        return

    keys = list(update_station_variable.keys())

    station_ids = {station_id for station_id, variable_id in keys}
    variable_ids = {variable_id for station_id, variable_id in keys}

    # Fetch existing StationVariable rows in one query.
    existing_station_variables = StationVariable.objects.filter(
        station_id__in=station_ids,
        variable_id__in=variable_ids,
    )

    station_variable_by_key = {
        (sv.station_id, sv.variable_id): sv
        for sv in existing_station_variables
    }

    station_variables_to_create = []

    # Prepare missing StationVariable rows.
    for key, latest in update_station_variable.items():
        if key not in station_variable_by_key:
            station_variables_to_create.append(
                StationVariable(
                    station_id=latest["station_id"],
                    variable_id=latest["variable_id"],
                    last_data_datetime=latest["datetime"],
                    last_data_value=latest["value"],
                    last_data_code=None,
                )
            )

    if station_variables_to_create:
        StationVariable.objects.bulk_create(
            station_variables_to_create,
            ignore_conflicts=True,
        )

        # Re-fetch after bulk_create because ignore_conflicts=True does not populate
        # IDs reliably across databases, and another worker may have created the same
        # row at the same time.
        existing_station_variables = StationVariable.objects.filter(
            station_id__in=station_ids,
            variable_id__in=variable_ids,
        )

        station_variable_by_key = {
            (sv.station_id, sv.variable_id): sv
            for sv in existing_station_variables
        }

    station_variables_to_update = []

    # Prepare updates for existing rows.
    for key, latest in update_station_variable.items():
        station_variable = station_variable_by_key.get(key)

        if station_variable is None:
            continue

        if (
            station_variable.last_data_datetime is None
            or latest["datetime"] >= station_variable.last_data_datetime
        ):
            station_variable.last_data_datetime = latest["datetime"]
            station_variable.last_data_value = latest["value"]
            station_variable.last_data_code = None

            station_variables_to_update.append(station_variable)

    if station_variables_to_update:
        StationVariable.objects.bulk_update(
            station_variables_to_update,
            [
                "last_data_datetime",
                "last_data_value",
                "last_data_code",
            ],
        )

    logger.info(
        "insert_lrgs_raw_data update_stationvariable timing | station_variables=%s | created=%s | updated=%s | total=%.2fs",
        len(update_station_variable),
        len(station_variables_to_create),
        len(station_variables_to_update),
        time.perf_counter() - start,
    )


############################# Main #############################

def insert(raw_data_list, override_data_on_conflict=False, is_manually_reviewed=False, insert_page_size=100, *, on_commit_counts=None):
    """
    Entry point for manual and scheduled LRGS runs.

    Flow:
    1. Convert decoded tuples into insert-ready rows.
    2. Bulk insert/update raw_data.
    3. Update StationVariable.last_data_*.
    """

    start = time.perf_counter()

    reads = get_data(raw_data_list)
    after_get_data = time.perf_counter()

    if not reads:
        logger.warning(
            "insert_lrgs_raw_data produced 0 reads | raw_data_list=%s",
            len(raw_data_list),
        )
        if on_commit_counts:
            on_commit_counts(0, 0)
        return

    saved_rows = []
    inserted, updated = insert_query(
        reads, override_data_on_conflict, is_manually_reviewed,
        page_size=insert_page_size, saved_rows=saved_rows,
    )
    after_insert = time.perf_counter()

    # The raw transaction has committed. Metadata work may still fail separately.
    if on_commit_counts:
        if override_data_on_conflict is True:
            on_commit_counts(len(reads), inserted, updated)
        else:
            on_commit_counts(len(reads), inserted)
    if saved_rows:
        update_stationvariable(saved_rows)
    after_stationvariable = time.perf_counter()

    logger.info(
        "insert_lrgs_raw_data total timing | get_data/QC: %.2fs | insert_query: %.2fs | "
        "update_stationvariable: %.2fs | total: %.2fs",
        after_get_data - start,
        after_insert - after_get_data,
        after_stationvariable - after_insert,
        after_stationvariable - start,
    )