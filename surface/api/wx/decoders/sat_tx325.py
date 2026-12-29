# SAT_TX325

import logging
from collections import Counter

from wx.decoders.lrgs_common import numeric_record, observation_lines, observation_time
from datetime import datetime, timedelta

import pytz
from django.db import IntegrityError

from wx.decoders.insert_raw_data import insert
from wx.models import VariableFormat, DcpMessages

tz_utc = pytz.timezone("UTC")
tz_bz = pytz.timezone("Etc/GMT+6")

LRGS_FORMAT_ID = 7

ELEMENTS = {
    "BATTERY VOLTAGE": 200,
    "ENC_RH": 4007,
    "RAIN_TOTAL": 0,
    "TEMP_MAX": 16,
    "TEMP_MIN": 14,
    "RH": 30,
    "AVG_WIND_SPEED": 51,
    "AVG_WIND_DIRECTION": 56,
    "WIND_SPEED_MAX": 53,
    "STATION_PRESSURE": 60,
    "SOLAR_RADIATION": 72,
    "SOIL_TEMP": 21,
}


# Function to parse a string to float, returning None if parsing fails
def parse_float(value):
    try:
        return float(value)
    except ValueError as e:
        logging.error(f"Error while parsing float: {e}")
        return None

# Function to parse the values from the 'fields' list
def parse_message(fields):
    parsed_values = []

    # removing the first element in the fields list, the time
    fields = fields[1:]

    try:
        # Parse the first and second elements in the 'fields' list
        for value in fields[0:2]:
            parsed = parse_float(value)
            
            parsed_values.append(parsed)

        # Parse the rest of the elements in the 'fields' list
        for value in fields[2:]:
            if value[-1] in {'G', 'B'}:
                # If the value ends with 'G' or 'B', remove the suffix and try parsing
                parsed = parse_float(value[:-1])

                if parsed is not None:
                    parsed_values.append(parsed / 10)
                else:
                    parsed_values.append(parsed)
            else:
                # If not ending with 'G' or 'B', simply try parsing
                parsed = parse_float(value)
                
                if parsed is not None:
                    parsed_values.append(parsed / 10)
                else:
                    parsed_values.append(parsed)

    except Exception as e:
        logging.error(f"Error while parsing message: {e}")

    return parsed_values


def parse_line(station_id, header_date, line, interval_lookup_table, records):

    logging.info(f"Header_date: {header_date}")

    logging.info(f"Interval_lookup_table: {interval_lookup_table}")

    # taking the message and splitting (by blank spaces) into an array
    fields = line.split(",")

    # removing the last value in fields
    fields = fields[:-1]

    # extracting the hour from the first item in the array
    line_hour = int(fields[0][1:3])

    # extrationg the minute from the first item in the array
    line_minute = int(fields[0][3:5])

    line_date = datetime(header_date.year, header_date.month, header_date.day, line_hour, line_minute)

    # if hour of measurement is bigger than the transmission hour it is from the previous day
    if line_hour > header_date.hour:
        line_date = line_date - timedelta(days=1)

    line_date = tz_utc.localize(line_date)
    # line_date = line_date.astimezone(tz_bz)

    # values = [parse_float(f) for f in fields[1:]]
    values = parse_message(fields)

    # removing the last element from values as it won't be added to surface yet
    values.pop()

    logging.info(f"Values being ingested: {values}")

    for idx, (k, v) in enumerate(list(zip(list(ELEMENTS.values())[:len(values)], values)), 1):
        try:
            if v is not None:
                columns = [
                    station_id,                         # station
                    k,                                  # element
                    interval_lookup_table[str(idx)],    # interval seconds
                    line_date,                          # datetime
                    v,                                  # value
                    None,                               # "quality_flag"
                    None,                               # "qc_range_quality_flag"
                    None,                               # "qc_range_description"
                    None,                               # "qc_step_quality_flag"
                    None,                               # "qc_step_description"
                    None,                               # "qc_persist_quality_flag"
                    None,                               # "qc_persist_description"
                    None,                               # "manual_flag"
                    None,                               # "consisted"
                    False                               # "is_daily"
                ]
                records.append(columns)

        except Exception as ex:
            logging.error(f"Error inside ingestion loop: {ex}")


def read_data(station_id, dcp_address, config_file, response, err_message):
    print(f'Inside SAT_TX325 decoder - read_data(station_id={station_id}, dcp_address={dcp_address})')

    transmissions = response.split(dcp_address)

    records = []

    dcp_format = 7

    interval_lookup_table = {
        lookup_key: seconds for (lookup_key, seconds) in VariableFormat.objects.filter(
            format_id=dcp_format
        ).values_list('lookup_key', 'interval__seconds')
    }

    for transmission in transmissions[1:]:
        header, *lines = transmission.split("\r\n")

        # removing blank space in the lines list
        lines.pop()

        print("Header:")
        print(header)

        print("Lines:")
        print(lines)

        # code can't decode errors like missing transmission spot, so skip error messages
        try:
            header_date = datetime.strptime(header[:11], '%y%j%H%M%S')
            dcp_message = DcpMessages.create(f"{dcp_address}{header}", "\n".join(lines))

            try:
                dcp_message.save()
            except IntegrityError:
                logging.info(f"dcp_message already saved in the database: {header}")

            for line in lines:
                parse_line(station_id, header_date, line, interval_lookup_table, records)

        except Exception as ex:
            _lines = "\n".join(lines)
            logging.error(f"SAT_TX325/CDP Message: Error on decode message for station_id={station_id} "
                          f"dcp_address={dcp_address}\nheader={header}\n"
                          f"lines={_lines}\nerror message: {ex}")

    if records:
        print('Inside SAT_TX325 decoder - {0} records downloaded.'.format(len(records)))
        insert(records)
    else:
        print('SAT_TX325 DECODER - NO DATA FOUND - ' + err_message.decode('ascii'))


def decode_message(station_id, header_date, payload, interval_lookup_table):
    """Decode one archived LRGS payload without writing to the database."""
    records, issues = [], Counter()
    # Some SAT_TX325 bodies start with a standalone quote before THHMM.
    # Ignore only that first line, never embedded quotes or malformed rows.
    first = True
    for text in observation_lines(payload, issues):
        if first:
            first = False
            if text == '"':
                continue
        fields = [field.strip() for field in text.split(',')]
        if fields[-1] == '':
            fields.pop()
        # Some loggers append a thirteenth, unmapped field.
        if len(fields) == len(ELEMENTS) + 2:
            fields.pop()
        if len(fields) != len(ELEMENTS) + 1:
            issues[f'SAT_TX325 expected {len(ELEMENTS)} measurements, received {len(fields) - 1}. Check the archived message.'] += 1
            continue
        try:
            if not fields[0].startswith('T'):
                raise ValueError('Expected THHMM')
            stamp = observation_time(header_date, fields[0][1:])
        except ValueError:
            issues['Invalid observation time'] += 1
            continue

        for position, variable in enumerate(ELEMENTS.values(), 1):
            token = fields[position]
            # Preserve existing scaling. G/B remain available in the archive.
            if position > 2 and token.endswith(('G', 'B')):
                token = token[:-1]
            record = numeric_record(
                station_id, variable, interval_lookup_table[str(position)],
                stamp, token, issues,
                divisor=10 if position > 2 else 1,
            )
            if record is not None:
                records.append(record)
    if not records and not issues:
        issues['No observations after the opening quote'] += 1
    return records, issues
