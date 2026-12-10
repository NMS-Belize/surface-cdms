import datetime
import io
import json
import uuid
import logging
import os
import zipfile
import shutil
import random
import pyoscar
import calendar
from collections import defaultdict
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import wx.export_surface_oscar as exso
from datetime import datetime as datetime_constructor
from datetime import timezone, timedelta, date, time as datetime_time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from dateutil.relativedelta import relativedelta
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from itertools import islice

from functools import wraps
import time
from time import perf_counter

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import openpyxl
from openpyxl import Workbook
import tempfile
import psycopg2
import pytz
from django.db.models import Q
from wx.decorators import wx_permission_required, wx_mapped_permission_required
from django.contrib import messages
from django.core.files.base import ContentFile
from django.core.paginator import Paginator
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import Group
from django.contrib.auth import get_user_model
from wx.mixins import WxPermissionRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.cache import cache
from django.shortcuts import get_object_or_404, redirect
from django.core.exceptions import ObjectDoesNotExist
from django.db import connection, transaction, IntegrityError, DatabaseError
from django.utils.dateparse import parse_datetime
from django.http import HttpResponse, JsonResponse, FileResponse, HttpResponseNotAllowed, HttpResponseBadRequest, Http404
from django.utils.http import http_date
from django.template import loader
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views import View
from django.views.generic.base import TemplateView
from django.views.generic.detail import DetailView
from django.views.generic.edit import CreateView, UpdateView, DeleteView
from django.views.generic.list import ListView
from django.db.models.deletion import ProtectedError
from geopandas import geopandas
from material import *
from matplotlib.backends.backend_agg import FigureCanvasAgg as FigureCanvas
from matplotlib.transforms import Bbox
from matplotlib import cm, colors
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from metpy.interpolate import interpolate_to_grid
from pandas import json_normalize
from rest_framework import viewsets, status, generics, views, permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.parsers import FileUploadParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from slugify import slugify
from celery.result import AsyncResult

from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_GET, require_POST
from tempestas_api import settings
from wx import serializers, tasks
from wx.decoders.hobo import read_file as read_file_hobo
from wx.decoders.toa5 import read_file as read_file_toa5
from wx.decoders.weatherlink_json import read_file as read_file_weatherlink_json
from wx.decoders.f2000 import validate_content as f2000_content_check
from wx.decoders.f2000 import validate_structure as f2000_structure_check
from wx.forms import StationForm

from wx.permissions import user_can
from wx.permissions import IsSuperUser

from wx.models import AdministrativeRegion, StationFile, Decoder, QualityFlag, DataFile, DataFileStation, \
    DataFileVariable, StationImage, WMOStationType, WMORegion, WMOProgram, StationCommunication, CombineDataFile, \
    ManualStationDataFile, SynopTableConfiguration
from wx.models import Country, Unit, Station, Variable, DataSource, StationVariable, StationDataFileStatus,\
    StationProfile, Document, Watershed, Interval, CountryISOCode, Wis2BoxPublish, Wis2PublishOffset, LocalWisCredentials, RegionalWisCredentials,  Wis2BoxPublishLogs, Crop, Soil
from wx.utils import get_altitude, get_watershed, get_interpolation_image, parse_float_value, \
    parse_int_value, parse_bool_value, generate_expected_times
from .utils import get_raw_data, get_station_raw_data
from wx.models import MaintenanceReport, VisitType, Technician
from django.views.decorators.http import require_http_methods
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from base64 import b64encode

from wx.models import QualityFlag, WxPermissionPages, WxGroupPageAccess
from wx.models import HighFrequencyData, MeasurementVariable
from wx.tasks import fft_decompose, export_station_to_oscar, export_station_to_oscar_wigos, data_inventory_month_view, save_monthly_form, save_synop_form
import math
import numpy as np

from wx.templatetags.wx_filters import (
    has_any_feature_permission,
    has_any_group_access,
)

from wx.models import Equipment, EquipmentType, EquipmentModel, Manufacturer, FundingSource, StationProfileEquipmentType
from django.core.serializers import serialize
from django.core.serializers.json import DjangoJSONEncoder
from wx.models import MaintenanceReportEquipment
from wx.models import QcRangeThreshold, QcStepThreshold, QcPersistThreshold
from simple_history.utils import update_change_reason
from django.db.models.functions import Cast
from django.db.models import IntegerField, Q, Case, When, IntegerField
from django.utils.timezone import localtime
from django.utils import timezone as dj_timezone


from wx.models import WMOCodeValue
from jinja2 import Environment, FileSystemLoader

from aquacrop import Crop as AquacropCrop
from aquacrop import Soil as AquacropSoil

import tempfile

from aquacrop import AquaCropModel, InitialWaterContent, FieldMngt, GroundWater, IrrigationManagement
from aquacrop.utils import prepare_weather, get_filepath
from supabase import create_client, Client
import requests
import re

logger = logging.getLogger('surface.urls')

# get user models
User = get_user_model()

# CONSTANT to be used in datetime to milliseconds conversion
EPOCH = datetime_constructor(1970, 1, 1, tzinfo=timezone.utc)


def time_monitoring_query(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        start = perf_counter()

        try:
            return func(*args, **kwargs)
        finally:
            duration = perf_counter() - start

            logger.info(
                "MONITORING | %s | %.3fs | args=%s",
                func.__name__,
                duration,
                args
            )

    return wrapper

# ######################################################################################

def parse_export_selection(body, source):
    """Accept new selections and preserve the original flags for older clients."""
    if source not in {"raw_data", "hourly_summary", "daily_summary", "monthly_summary", "yearly_summary"}:
        raise ValueError("Invalid data source.")
    mode = body.get("export_mode")
    if source != "raw_data":
        if mode not in (None, "summary"):
            raise ValueError("Export selection filters are available for raw data only.")
        return "summary", False, False
    if mode is None:
        aqc = body.get("aqc_checks", False)
        mqc = body.get("mqc_checks", False)
        if type(aqc) is not bool or type(mqc) is not bool:
            raise ValueError("Legacy AQC/MQC settings must be booleans.")
        return "legacy", aqc, mqc
    if mode not in ("validated", "qc_good", "all"):
        raise ValueError("Export selection must be validated, qc_good, or all.")
    # MQC remains a legacy manual-flag setting; it is never a validation flag.
    return mode, mode == "qc_good", False


class DataExportView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/data_export.html"

    def get_context_data(self, **kwargs):
        context =  super().get_context_data(**kwargs)

        context['station_list'] = Station.objects.select_related('profile').exclude(is_reference=True)
        context['variable_list'] = Variable.objects.select_related('unit').all()

        context['station_profile_list'] = StationProfile.objects.all()
        context['station_watershed_list'] = Watershed.objects.all()
        context['station_admin_region_list'] = AdministrativeRegion.objects.all()

        interval_list = Interval.objects.filter(seconds__gte=2).order_by('seconds') # exclude 1 second interval
        context['interval_list'] = interval_list

        return context


@api_view(('GET',))
@wx_mapped_permission_required
def DataExportFiles(request):
    """Batch related lookups instead of N+1 queries for every recent file."""
    recent = list(DataFile.objects.order_by('-created_at').values()[:100])
    file_ids = [row['id'] for row in recent]
    links = list(DataFileStation.objects.filter(datafile_id__in=file_ids)
                 .values('datafile_id', 'station_id'))
    var_links = list(DataFileVariable.objects.filter(datafile_id__in=file_ids)
                     .values('datafile_id', 'variable_id'))
    station_names = dict(Station.objects.filter(
        pk__in={link['station_id'] for link in links}, is_reference=False
    ).values_list('id', 'name'))
    variable_names = dict(Variable.objects.filter(
        pk__in={link['variable_id'] for link in var_links}
    ).values_list('id', 'name'))
    stations_by_file = {}
    for link in links:
        stations_by_file.setdefault(link['datafile_id'], link['station_id'])
    variables_by_file = {}
    for link in var_links:
        variables_by_file.setdefault(link['datafile_id'], []).append(
            variable_names.get(link['variable_id'], 'Variable not found'))
    source_values = {'raw data': 0, 'hourly summary': 1,
                     'daily summary': 2, 'monthly summary': 3, 'yearly summary': 4}

    response = []
    for df in recent:
        state = ({'text': 'Ready', 'value': 1} if df['ready'] and df['ready_at'] else
                 {'text': 'Error', 'value': 2} if df['ready_at'] else
                 {'text': 'Processing', 'value': 0})
        response.append({
            'id': df['id'], 'request_date': df['created_at'],
            'ready_date': df['ready_at'],
            'station': station_names.get(stations_by_file.get(df['id']), 'Station not found'),
            'variables': variables_by_file.get(df['id'], []),
            'status': state, 'aqc_checks': df['aqc_checks'], 'mqc_checks': df['mqc_checks'],
            'export_mode': df['export_mode'],
            'export_mode_label': tasks.describe_export_mode(
                df['export_mode'], df['aqc_checks'], df['mqc_checks'], df['source']),
            'initial_date': df['initial_date'], 'final_date': df['final_date'],
            'source': {'text': df['source'],
                       'value': source_values.get(df['source'].lower(), 0)},
            'lines': df['lines'], 'prepared_by': df['prepared_by'],
        })
    return Response(response, status=status.HTTP_200_OK)


def valid_export_identifier(identifier, combined_allowed=False):
    """Accept only known numeric IDs; never derive filesystem paths from raw input."""
    identifier = str(identifier or '')
    if identifier.isdecimal() and int(identifier) > 0:
        return int(identifier), False
    if combined_allowed and identifier.startswith('combine-'):
        number = identifier[len('combine-'):]
        if number.isdecimal() and int(number) > 0:
            return int(number), True
    raise ValueError('Invalid export file identifier.')


@wx_mapped_permission_required
def DownloadDataFile(request):
    try:
        file_id, combined = valid_export_identifier(request.GET.get('id'), True)
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)
    if combined:
        if not CombineDataFile.objects.filter(pk=file_id, ready=True).exists():
            return HttpResponse(status=404)
        basename = f'combine-{file_id}.xlsx'
    else:
        if not DataFile.objects.filter(pk=file_id, ready=True).exists():
            return HttpResponse(status=404)
        basename = f'{file_id}.csv'
    path = os.path.join('/data', 'exported_data', basename)
    if not os.path.isfile(path):
        return HttpResponse(status=404)
    return FileResponse(open(path, 'rb'), as_attachment=True, filename=basename)


@wx_mapped_permission_required
def DownloadDataFileXLSX(request):
    try:
        file_id, _ = valid_export_identifier(request.GET.get('id'))
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)
    if not DataFile.objects.filter(pk=file_id, ready=True).exists():
        return HttpResponse(status=404)
    basename = f'{file_id}.xlsx'
    path = os.path.join('/data', 'exported_data', basename)
    csv_path = os.path.join('/data', 'exported_data', f'{file_id}.csv')
    try:
        if not os.path.exists(path):
            tasks.convert_csv_xlsx(csv_path, file_id, file_id)
        return FileResponse(open(path, 'rb'), as_attachment=True, filename=basename)
    except (OSError, ValueError):
        logger.exception('Unable to prepare XLSX for export %s', file_id)
        return HttpResponse(status=404)


# combine csv files into a .xlsx file and then download them
def validate_export_payload(body):
    """Validate the complete selection before any DataFile is created.

    The frontend filters station type; the API must independently enforce it.
    Do not trust the UI's manual/synoptic toggle or selected source.
    """
    sources = {"raw_data", "hourly_summary", "daily_summary",
               "monthly_summary", "yearly_summary"}
    source = body.get("source")
    if source not in sources:
        raise ValueError("Select a valid data source.")

    def ids(field):
        value = body.get(field)
        if (not isinstance(value, list) or not value or
                any(type(x) is not int or x < 0 for x in value) or
                len(value) != len(set(value))):
            raise ValueError(f"Select valid {field}.")
        return value

    station_ids = ids("stations")
    variable_ids = ids("variables")
    stations = list(Station.objects.filter(pk__in=station_ids)
                    .exclude(is_reference=True))
    if len(stations) != len(station_ids):
        raise ValueError("One or more selected stations are unavailable.")
    if Variable.objects.filter(pk__in=variable_ids).count() != len(variable_ids):
        raise ValueError("One or more selected variables are unavailable.")

    # The manual category is selected as a group. A station's current class
    # must not determine the meaning of its historical raw readings; is_daily
    # is evaluated for EACH raw observation in the export SQL.
    station_types = {(bool(st.is_automatic),
                      bool(st.is_synoptic) if not st.is_automatic else None)
                     for st in stations}
    if len(station_types) != 1:
        raise ValueError("Select stations from one station category at a time.")
    automatic, synoptic = next(iter(station_types))
    if not automatic and not synoptic and source == "hourly_summary":
        raise ValueError("Hourly summaries require automatic or manual synoptic stations.")

    aggregation = body.get("aggregation", [])
    if not isinstance(aggregation, list):
        raise ValueError("Aggregations must be a list.")
    if source == "raw_data":
        if aggregation:
            raise ValueError("Raw Data does not use aggregation.")
    elif (not aggregation or any(a not in ("min", "max", "avg", "sum")
                                 for a in aggregation) or
          len(aggregation) != len(set(aggregation))):
        raise ValueError("Choose at least one valid aggregation (Min, Max, Average or Sum).")

    date_only = body.get("date_only", True)
    if type(date_only) is not bool:
        raise ValueError("Invalid reporting-period mode.")
    if source in ("daily_summary", "monthly_summary", "yearly_summary"):
        date_only = True
    if source == "raw_data" and not automatic and not synoptic and not date_only:
        raise ValueError("Manual non-synoptic raw exports use dates, without times.")
    if type(body.get("displayUTC", False)) is not bool:
        raise ValueError("Invalid time display setting.")

    try:
        interval = int(body.get("data_interval", 300)) if source == "raw_data" else None
    except (TypeError, ValueError):
        raise ValueError("Invalid data interval.")
    if interval is not None and not (1 <= interval <= 86400):
        raise ValueError("Data interval must be between 1 second and 1 day.")

    # Interpret selected dates in a station-local timezone; keep a half-open
    # UTC interval internally. All selected calendar end dates are included.
    start_date = body.get("start_datetime")
    end_date = body.get("end_datetime")
    tasks.parse_export_date_range(
        source, start_date, end_date, date_only=True if source in tasks.CALENDAR_EXPORT_SOURCES else date_only,
        inclusive_end=(not date_only),
        station_offset_minutes=stations[0].utc_offset_minutes,
    )
    export_mode, aqc_checks, mqc_checks = parse_export_selection(body, source)
    return {
        "station_ids": station_ids, "variable_ids": variable_ids,
        "source": source, "aggregation": aggregation,
        "start_date": start_date, "end_date": end_date,
        "date_only": date_only, "inclusive_end": not date_only,
        "sparse_raw": source == "raw_data" and not automatic and not synoptic,
        "displayUTC": body.get("displayUTC", False),
        "interval": interval, "export_mode": export_mode,
        "aqc_checks": aqc_checks, "mqc_checks": mqc_checks,
    }


@wx_mapped_permission_required
def CombineFilesXLSX(request):
    if request.method != 'POST':
        return HttpResponse(status=405)
    try:
        selection = validate_export_payload(json.loads(request.body))
    except (ValueError, TypeError, KeyError) as exc:
        return JsonResponse({"message": str(exc)}, status=400)

    source = selection['source']
    station_ids = selection['station_ids']
    variable_ids = selection['variable_ids']
    aggregation = selection['aggregation']
    start_date = selection['start_date']
    end_date = selection['end_date']
    initial, final = tasks.export_request_metadata(source, start_date, end_date)
    descriptions = {"raw_data": "Raw Data", "hourly_summary": "Hourly Summary",
                    "daily_summary": "Daily Summary", "monthly_summary": "Monthly Summary",
                    "yearly_summary": "Yearly Summary"}
    prepared_by = (f'{request.user.first_name} {request.user.last_name}'
                   if request.user.first_name and request.user.last_name
                   else request.user.username)
    entry = CombineDataFile.objects.create(
        ready=False, initial_date=initial, final_date=final,
        source=descriptions[source], prepared_by=prepared_by,
        stations_ids=''.join(f'{sid}_' for sid in station_ids),
        variable_ids=''.join(f'{vid}_' for vid in variable_ids),
        aggregation='  '.join(aggregation).upper(),
        aqc_checks=selection['aqc_checks'], mqc_checks=selection['mqc_checks'],
        export_mode=selection['export_mode'],
    )
    try:
        tasks.combine_xlsx_files.delay(
            station_ids, source, start_date, end_date, variable_ids,
            aggregation, selection['displayUTC'], selection['interval'],
            prepared_by, descriptions[source], selection['aqc_checks'],
            selection['mqc_checks'], entry.id,
            export_mode=selection['export_mode'],
            date_only=selection['date_only'],
            inclusive_end=selection['inclusive_end'],
            sparse_raw=selection['sparse_raw'],
        )
    except Exception:
        entry.ready_at = datetime.datetime.now(pytz.UTC)
        entry.save(update_fields=['ready_at'])
        logger.exception('Failed to schedule combined export %s', entry.pk)
        return JsonResponse({'message': 'Unable to queue the export.'}, status=503)
    return JsonResponse({'data': entry.id}, status=200)


# get an update on the combine files
@api_view(('GET',))
@wx_mapped_permission_required
def combineDataExportFiles(request):
    """Batch station/variable names across recent combined exports."""
    recent = list(CombineDataFile.objects.order_by('-created_at').values()[:100])
    station_ids = set()
    variable_ids = set()
    for df in recent:
        station_ids.update(int(i) for i in (df['stations_ids'] or '').split('_') if i.isdecimal())
        variable_ids.update(int(i) for i in (df['variable_ids'] or '').split('_') if i.isdecimal())
    station_names = dict(Station.objects.filter(pk__in=station_ids).values_list('id', 'name'))
    variable_names = dict(Variable.objects.filter(pk__in=variable_ids).values_list('id', 'name'))
    source_values = {'raw data': 0, 'hourly summary': 1,
                     'daily summary': 2, 'monthly summary': 3, 'yearly summary': 4}
    files = []
    for df in recent:
        state = ({'text': 'Ready', 'value': 1} if df['ready'] and df['ready_at'] else
                 {'text': 'Error', 'value': 2} if df['ready_at'] else
                 {'text': 'Processing', 'value': 0})
        names = [station_names.get(int(i), 'Station not found')
                 for i in (df['stations_ids'] or '').split('_') if i.isdecimal()]
        vars_ = [variable_names.get(int(i), 'Variable not found')
                 for i in (df['variable_ids'] or '').split('_') if i.isdecimal()]
        files.append({
            'id': df['id'], 'request_date': df['created_at'], 'ready_date': df['ready_at'],
            'station': names, 'variables': vars_,
            'status': state, 'aqc_checks': df['aqc_checks'], 'mqc_checks': df['mqc_checks'],
            'export_mode': df['export_mode'],
            'export_mode_label': tasks.describe_export_mode(
                df['export_mode'], df['aqc_checks'], df['mqc_checks'], df['source']),
            'initial_date': df['initial_date'], 'final_date': df['final_date'],
            'source': {'text': df['source'], 'value': source_values.get(df['source'].lower(), 0)},
            'lines': df['lines'], 'prepared_by': df['prepared_by'],
            'aggregation': df['aggregation'],
        })
    return Response(files, status=status.HTTP_200_OK)


# Deletion is a mutation: POST only, with the existing mapped permission check.
@wx_mapped_permission_required
def DeleteDataFile(request):
    if request.method != 'POST':
        return HttpResponse(status=405)
    try:
        file_id, combined = valid_export_identifier(request.POST.get('id'), True)
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)
    if combined:
        deleted, _ = CombineDataFile.objects.filter(pk=file_id).delete()
        paths = [os.path.join('/data', 'exported_data', f'combine-{file_id}.xlsx')]
    else:
        DataFileStation.objects.filter(datafile_id=file_id).delete()
        DataFileVariable.objects.filter(datafile_id=file_id).delete()
        deleted, _ = DataFile.objects.filter(pk=file_id).delete()
        paths = [os.path.join('/data', 'exported_data', f'{file_id}.{ext}')
                 for ext in ('csv', 'xlsx')]
    if not deleted:
        return HttpResponse(status=404)
    for path in paths:
        try:
            if os.path.isfile(path):
                os.remove(path)
        except OSError:
            logger.exception('Unable to clean up export file %s', path)
    return JsonResponse({}, status=200)


@wx_mapped_permission_required
def ScheduleDataExport(request):
    if request.method != 'POST':
        return HttpResponse(status=405)
    try:
        selection = validate_export_payload(json.loads(request.body))
    except (ValueError, TypeError, KeyError) as exc:
        return JsonResponse({'message': str(exc)}, status=400)

    source = selection['source']
    stations = selection['station_ids']
    variable_ids = selection['variable_ids']
    aggregations = selection['aggregation'] if source != 'raw_data' else [None]
    initial, final = tasks.export_request_metadata(
        source, selection['start_date'], selection['end_date'])
    descriptions = {"raw_data": "Raw Data", "hourly_summary": "Hourly Summary",
                    "daily_summary": "Daily Summary", "monthly_summary": "Monthly Summary",
                    "yearly_summary": "Yearly Summary"}
    prepared_by = (f'{request.user.first_name} {request.user.last_name}'
                   if request.user.first_name and request.user.last_name
                   else request.user.username)
    created = []
    # Resolve the variables once, instead of querying each variable per export.
    variables = list(Variable.objects.filter(pk__in=variable_ids))
    for station_id in stations:
        for agg in aggregations:
            entry = DataFile.objects.create(
                ready=False, initial_date=initial, final_date=final,
                source=descriptions[source], prepared_by=prepared_by,
                interval_in_seconds=selection['interval'],
                aqc_checks=selection['aqc_checks'],
                mqc_checks=selection['mqc_checks'],
                export_mode=selection['export_mode'],
            )
            DataFileStation.objects.create(datafile=entry, station_id=station_id)
            DataFileVariable.objects.bulk_create([
                DataFileVariable(datafile=entry, variable=variable)
                for variable in variables
            ])
            try:
                tasks.export_data.delay(
                    station_id, source, selection['start_date'], selection['end_date'],
                    variable_ids, entry.id, agg,
                    selection['aqc_checks'], selection['mqc_checks'],
                    selection['displayUTC'],
                    export_mode=selection['export_mode'],
                    date_only=selection['date_only'],
                    inclusive_end=selection['inclusive_end'],
                    sparse_raw=selection['sparse_raw'],
                )
                created.append(entry.id)
            except Exception:
                # A queued-file record must never remain Processing on queue error.
                entry.ready_at = datetime.datetime.now(pytz.UTC)
                entry.save(update_fields=['ready_at'])
                logger.exception('Failed to queue export %s', entry.pk)
    return JsonResponse({'data': created}, status=200 if created else 503)

# ######################################################################################
from .spatial_analysis_helpers import (
    clean_custom_points,
    configured_bounds,
    parse_analysis_request,
    validate_image_parameters,
)

# Keep your EXISTING imports of these SURFACE symbols in views.py:
#   WxPermissionRequiredMixin, LoginRequiredMixin,
#   wx_mapped_permission_required, QualityFlag


class SpatialAnalysisView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/spatial_analysis.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["quality_flags"] = QualityFlag.objects.exclude(pk=5) # exculding the 'missing' qc flag which has an id of 5
        return context


def _spatial_bad_request(message):
    return JsonResponse({"message": str(message)}, status=400)


@require_GET
@wx_mapped_permission_required
def GetInterpolationData(request):
    try:
        params = parse_analysis_request(request.GET)
    except ValueError as error:
        return _spatial_bad_request(error)
    task = tasks.fetch_interpolation_data_task.delay(**params)
    return JsonResponse({"task_id": task.id})


@require_GET
@wx_mapped_permission_required
def GetInterpolationImage(request):
    try:
        params = parse_analysis_request(request.GET)
        bounds = configured_bounds()
        image_params = validate_image_parameters(request.GET, bounds=bounds)
    except ValueError as error:
        return _spatial_bad_request(error)

    task_params = dict(params)
    task_params.update(image_params)
    task_params.update({
        "stands_llat": bounds["south"],
        "stands_llon": bounds["west"],
        "stands_ulat": bounds["north"],
        "stands_ulon": bounds["east"],
    })
    task = tasks.fetch_interpolation_img_task.delay(**task_params)
    return JsonResponse({"task_id": task.id})


@require_GET
@wx_mapped_permission_required
def GetColorMapBar(request):
    """Draw only the color scale; raw/hourly timestamps display local time."""
    try:
        params = parse_analysis_request(request.GET)
        image_params = validate_image_parameters(request.GET)
    except ValueError as error:
        return _spatial_bad_request(error)

    with connection.cursor() as cursor:
        cursor.execute("""
            SELECT variable.name, unit.symbol
            FROM wx_variable variable
            LEFT JOIN wx_unit unit ON unit.id = variable.unit_id
            WHERE variable.id = %s
        """, [params["variable_id"]])
        variable = cursor.fetchone()
    if variable is None:
        return JsonResponse({"message": "Variable not found."}, status=404)

    def format_period(value):
        if params["source"] in ("raw_data", "hourly"):
            instant = datetime.datetime.fromisoformat(value)
            return instant.astimezone(pytz.timezone(settings.TIMEZONE_NAME)).strftime("%d/%m/%Y %H:%M:%S")
        # Summary dates are calendar labels, NOT UTC timestamps. Don't shift them.
        return datetime.date.fromisoformat(value).strftime("%d/%m/%Y")

    title = "{} ({}) - {}".format(
        variable[0], variable[1] or "", format_period(params["start_datetime"])
    )
    if params["agg"] != "instant":
        title += " to {} ({})".format(
            format_period(params["end_datetime"]), params["agg"]
        )

    # Figure is created without pyplot's global state to avoid cross-request leaks.
    fig = Figure(figsize=(9, 1.45))
    FigureCanvasAgg(fig)
    axis = fig.add_axes([0.10, 0.27, 0.80, 0.24])
    scale = cm.ScalarMappable(
        norm=colors.Normalize(vmin=image_params["vmin"], vmax=image_params["vmax"]),
        cmap=cm.get_cmap(image_params["cmap"]),
    )
    fig.colorbar(scale, cax=axis, orientation="horizontal")
    axis.set_title(title, fontsize=9, pad=12)
    output = io.BytesIO()
    try:
        fig.savefig(output, format="png", transparent=True, dpi=110)
        return HttpResponse(output.getvalue(), content_type="image/png")
    finally:
        output.close()
        fig.clear()


@csrf_protect  # Do not exempt a POST that accepts user-supplied grid data.
@require_POST
@wx_mapped_permission_required
def InterpolatePostData(request):
    """Validate edited/custom station points before starting an expensive task."""
    if request.content_type != "application/json":
        return _spatial_bad_request("Expected application/json request body.")
    max_bytes = int(getattr(settings, "SPATIAL_ANALYSIS_MAX_POST_BYTES", 2000000))
    if len(request.body) > max_bytes:
        return JsonResponse({"message": "Request body is too large."}, status=413)
    try:
        body = json.loads(request.body)
        if not isinstance(body, dict):
            raise ValueError("Request body must be a JSON object.")
        if not isinstance(body.get("parameters"), dict):
            raise ValueError("parameters must be an object.")
        if "data" not in body:
            raise ValueError("data is required.")
        bounds = configured_bounds()
        image_params = validate_image_parameters({
            **body["parameters"],
            "vmin": body.get("vmin"),
            "vmax": body.get("vmax"),
        }, bounds=bounds)
        points = clean_custom_points(body["data"])
    except (ValueError, TypeError, json.JSONDecodeError) as error:
        return _spatial_bad_request(error)

    # Preserve the task's existing argument names and the {task_id: ...} response.
    task_params = {
        "stands_llat": bounds["south"],
        "stands_llon": bounds["west"],
        "stands_ulat": bounds["north"],
        "stands_ulon": bounds["east"],
        "parameters": {
            "hres": image_params["hres"],
            "minimum_neighbors": image_params["minimum_neighbors"],
            "search_radius": image_params["search_radius"],
            "cmap": image_params["cmap"],
        },
        "vmin": image_params["vmin"],
        "vmax": image_params["vmax"],
        "json_body_data": points,
    }
    task = tasks.fetch_mod_interpolation_img_task.delay(**task_params)
    return JsonResponse({"task_id": task.id})



# ######################################################################################


# view to display manual upload page
class ManualDataImportView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    '''view for uploading daily data for manual station (file format is xlsx, wlk, txt)'''

    template_name = "wx/data/manual_data_import.html"
    
    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs)

    # reseting the directory which holds uploaded files before processing
    UPLOAD_DIR = '/data/documents/ingest/manual/check'

    def dispatch(self, request, *args, **kwargs):
        '''Ensure the directory exists before handling a request'''
        if os.path.exists(self.UPLOAD_DIR):  # Check if the directory exists
            shutil.rmtree(self.UPLOAD_DIR)
            logger.info(f"Directory '{self.UPLOAD_DIR}' deleted. (Prep work for Manual Import)")

        try:
            os.makedirs(self.UPLOAD_DIR, exist_ok=True)
            logger.info(f"Created directory '{self.UPLOAD_DIR}'.")
        except PermissionError as e:
            logger.error(f"Permission denied: {e}")
            return HttpResponse("Server error: Unable to create directory.", status=500)

        return super().dispatch(request, *args, **kwargs)
    

# Retrieve the 100 latest manual-import jobs, preserving original response keys.
@api_view(('GET',))
@wx_mapped_permission_required
def ManualDataFiles(request):
    status_dict = {
        1: "Pending",
        2: "Processing",
        3: "Processed",
        4: "Error",
        6: "Reprocess",
    }

    files = []
    # The related user fields are fetched in one query, avoiding N+1 lookups.
    # Old imports may have no initiator or finish timestamp after the migration.
    queryset = ManualStationDataFile.objects.order_by('-created_at').values(
        'id', 'upload_date', 'file_name', 'status_id', 'stations_list',
        'observation', 'month', 'override_data_on_conflict',
        'is_manually_reviewed', 'finished_at',
        'initiated_by__username', 'initiated_by__first_name',
        'initiated_by__last_name',
    )[:100]
    for df in queryset:
        # The default decoder joins workbook sheet names with seven spaces.
        # Other decoders may save '---' instead of station details.
        raw_stations = df.get('stations_list') or ''
        if raw_stations.strip() in ('', '---'):
            station_names = []
        else:
            station_names = [name.strip() for name in raw_stations.split('       ') if name.strip()]

        # Preserve the existing stations_list list-of-lines for older consumers.
        stations_formatted = [
            ',  '.join(station_names[i:i + 5])
            for i in range(0, len(station_names), 5)
        ]
        status_id = df.get('status_id')
        user_full_name = ' '.join(filter(None, [
            df.get('initiated_by__first_name'),
            df.get('initiated_by__last_name'),
        ])).strip()
        initiated_by = user_full_name or df.get('initiated_by__username') or None

        files.append({
            'id': df['id'],
            'upload_date': df['upload_date'],
            'finished_at': df['finished_at'],
            'initiated_by': initiated_by,
            'file_name': df['file_name'],
            'status': status_dict.get(status_id, 'Unknown'),
            'status_code': status_id,
            'stations_list': stations_formatted,
            'stations': station_names,
            'station_count': len(station_names),
            'observation': str(df.get('observation') or ''),
            'month': df.get('month'),
            'override_data_on_conflict': 'Yes!' if df['override_data_on_conflict'] else 'No!',
            'is_manually_reviewed': df.get('is_manually_reviewed'),
        })

    return Response(files, status=status.HTTP_200_OK)


# delete manual data file
@wx_mapped_permission_required
def DeleteManualDataFile(request):
    file_id = request.GET.get('id', None)

    df = ManualStationDataFile.objects.get(pk=file_id)

    df.delete()

    return JsonResponse({}, status=status.HTTP_200_OK)


# recieve files from the manual import page, run some checks and return a success response
@csrf_exempt
@wx_mapped_permission_required
def CheckManualImportView(request):
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=400)

    uploaded_files = {}
    unsupported_files = ""
    duplicate_files = ""
    f2000_errors = []
    non_existent_stations = []

    UPLOAD_DIR = "/data/documents/ingest/manual/check"
    os.makedirs(UPLOAD_DIR, exist_ok=True)

    decoder_format = request.POST.get("decoder_format", "default")

    # default accepted file type
    allowed_file_types = {
        ".xlsx": ["application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],
    }

    # file types for davis
    if decoder_format == "davis":
        allowed_file_types = {
            ".txt": ["text/tab-separated-values", "text/plain"],
            ".wlk": ["application/octet-stream"],
        }

    # loop through the files and conduct further checks
    for file_name, file_obj in request.FILES.items():
        safe_name = os.path.basename(file_name)
        ext = os.path.splitext(safe_name)[1].lower()

        # check file types
        if ext not in allowed_file_types:
            unsupported_files += safe_name + ", "
            continue

        # check file content type
        if file_obj.content_type not in allowed_file_types[ext]:
            unsupported_files += safe_name + ", "
            continue

        # create file path
        file_path = os.path.join(UPLOAD_DIR, safe_name)

        # check for duplicate files skip if there are
        if os.path.exists(file_path):
            duplicate_files += safe_name + ", "
            continue

        # write the file to the the created file_path
        with open(file_path, "wb") as destination:
            for chunk in file_obj.chunks():
                destination.write(chunk)

        missing_stations = []

        # additional checks for the default decoder
        if decoder_format == "default":
            excel_df = pd.ExcelFile(file_path)
            for sheet in excel_df.sheet_names:
                sheet = sheet.strip()

                name_count = Station.objects.filter(name=sheet, is_automatic=False).count()
                alias_count = Station.objects.filter(alias_name=sheet, is_automatic=False).count()

                if not (name_count == 1 or alias_count == 1):
                    missing_stations.append(sheet)

            if missing_stations:
                os.remove(file_path)
                non_existent_stations.append(
                    f"File [{safe_name}] has invalid/ambiguous stations: {', '.join(missing_stations)}"
                )
                continue

        # additional checks for the f2000 decoder
        elif decoder_format == "f2000":
            wb = None
            file_f2000_errors = []
            try:
                wb = openpyxl.load_workbook(file_path, data_only=True)

                for sheet in wb.sheetnames:
                    if sheet in ("F2000 Template (ml)", "Sheet 1 (mm)"):
                        continue

                    ws = wb[sheet]

                    try:
                        errors, metadata = f2000_structure_check(ws)
                        metadata = metadata or {}

                        if errors:
                            for msg in errors:
                                file_f2000_errors.append(f"{safe_name} / {sheet}: {msg}")

                        content_errors = f2000_content_check(ws, metadata)
                        if content_errors:
                            for msg in content_errors:
                                file_f2000_errors.append(f"{safe_name} / {sheet}: {msg}")

                        station_name = metadata.get("station_name")
                        if not station_name:
                            file_f2000_errors.append(f"{safe_name} / {sheet}: missing station_name in metadata")
                            continue

                        name_count = Station.objects.filter(name=station_name, is_automatic=False).count()
                        alias_count = Station.objects.filter(alias_name=station_name, is_automatic=False).count()

                        if not (name_count == 1 or alias_count == 1):
                            missing_stations.append(station_name)

                    except Exception as e:
                        file_f2000_errors.append(f"{safe_name} / {sheet}: {repr(e)}")

            except Exception as e:
                file_f2000_errors.append(f"{safe_name}: {repr(e)}")

            finally:
                if wb:
                    wb.close()

            if file_f2000_errors:
                f2000_errors.extend(file_f2000_errors)
                os.remove(file_path)
                continue

            if missing_stations:
                os.remove(file_path)
                non_existent_stations.append(
                    f"File [{safe_name}] has invalid/ambiguous stations: {', '.join(missing_stations)}"
                )
                continue

        # ✅ ONLY files that reach here are valid and still exist
        file_size = round(os.stat(file_path).st_size / (1024 * 1024), 4)
        uploaded_files[safe_name] = file_size

    return JsonResponse(
        {
            "uploaded_files": uploaded_files,
            "duplicate_files": duplicate_files,
            "unsupported_files": unsupported_files,
            "non_existent_stations": non_existent_stations,
            "f2000_errors": f2000_errors,
        },
        status=201,
    )


# remove manual data files
@csrf_exempt
@wx_mapped_permission_required
def RemoveManualDataFile(request):
    if request.method == 'POST':
        try:
            data = json.loads(request.body)
            file_name = data.get('file')
            remaining_files = {}
            UPLOAD_DIR = '/data/documents/ingest/manual/check'  #Directory path

            # check if the request it to reset the entire folder
            if file_name == 'reset':
                if os.path.exists(UPLOAD_DIR):  # Check if the directory exists
                    shutil.rmtree(UPLOAD_DIR) # remove the directory
                    logger.info(f"Directory '{UPLOAD_DIR}' deleted. (Prep work for Manual Import)")

                try:
                    os.makedirs(UPLOAD_DIR, exist_ok=True)
                    logger.info(f"Created directory '{UPLOAD_DIR}'.")
                except PermissionError as e:
                    logger.error(f"Permission denied: {e}")
                    return JsonResponse({"error": "Unable to create directory."}, status=500)
                
                return JsonResponse({"uploaded_files": remaining_files}, status=201)

            if not file_name:  # Check if file_name was provided
                return JsonResponse({'error': 'A file name is required'}, status=400)

            file_path = os.path.join(UPLOAD_DIR, file_name)

            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                    logger.info(f"File removed: {file_path}")

                    # Get updated file list
                    # remaining_files = [f for f in os.listdir(UPLOAD_DIR ) if os.path.isfile(os.path.join(UPLOAD_DIR , f))]
                    for f in os.listdir(UPLOAD_DIR):
                        if os.path.isfile(os.path.join(UPLOAD_DIR , f)):
                            path = os.path.join(UPLOAD_DIR , f)
                            file_size = round(os.stat(path).st_size / (1024), 2)
                            remaining_files[f] = file_size # Store file name and size (size in MB)

                    return JsonResponse({"uploaded_files": remaining_files}, status=201)


                except OSError as e: # Handle potential file system errors
                    logger.error(f"Error removing file: {e}")
                    return JsonResponse({'error': f"Error removing {file_name}"}, status=500) # Internal Server Error

            else:
                return JsonResponse({'error': f'File "{file_name}" not found'}, status=404)  # Not Found

        except Exception as e:
            logger.error(f"Error: {e}")
            logger.info(f"this is the file name: {file_name}")
            # logger.info(f"this is the file name: {file_name}")
            return JsonResponse({'error': 'Invalid request data'}, status=400)

    return JsonResponse({'error': 'Invalid request method'}, status=405)


# process the uploaded manual data files
@csrf_exempt
@wx_mapped_permission_required
def UploadManualDataFile(request):
    UPLOAD_DIR = '/data/documents/ingest/manual/check'  #Upload Directory path
    PROCESS_DIR = '/data/documents/ingest/manual/process'  #Process Directory path 

    try:
        if request.method == "POST":
            data = json.loads(request.body)

            override_data = data.get('override_on_conflict')
            is_manually_reviewed = data.get('is_manually_reviewed')
            selected_decoder = data.get('selected_decoder')

            data_file_id_list=[] # holds ManualStationDataFile id's

            # create PROCESS_DIR if it does not exist
            if os.path.exists(UPLOAD_DIR):
                os.makedirs(PROCESS_DIR, exist_ok=True) # create the process dir if it does not exist

                # loop through files in the UPLOAD DIR and create a New ManualStationDataFile object and move the file to the PROCESS DIR
                for filename in os.listdir(UPLOAD_DIR):
                    source_path = os.path.join(UPLOAD_DIR, filename)

                    safe_name = os.path.basename(filename)
                    ext = os.path.splitext(safe_name)[1].lower()

                    # Check if it's a file
                    if os.path.isfile(source_path):
                        # create ManualStationDataFile object
                        new_data_file = ManualStationDataFile.objects.create(
                            file_name=filename,
                            status_id=1,
                            override_data_on_conflict=override_data,
                            is_manually_reviewed=is_manually_reviewed,
                            initiated_by=request.user,  # Record the authenticated uploader.
                        )

                        destination_path = os.path.join(PROCESS_DIR, str(new_data_file.id) + ext) # create the destination path based on the file id

                        new_data_file.filepath = destination_path # update the objects file path to be the destination path
                        new_data_file.save()

                        # moving (note that the file name changes)
                        shutil.move(source_path, destination_path)
                        logger.info(f"Moved for manual upload processing: {filename}")

                        data_file_id_list.append(new_data_file.id)

                # call celery task to begin file processing
                tasks.ingest_manual_station_files.delay(data_file_id_list, selected_decoder)
                

            else:
                return JsonResponse({'error': 'Error occured during file upload! There are no files to upload'}, status=400)
            

            return JsonResponse({"success": "success"}, status=202)
        else:
            raise
    except Exception as e:
        logger.error(f"Error: {e}")
        return JsonResponse({'error': 'Error occured during file upload!'}, status=400)


# ######################################################################################


class CountryViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Country.objects.all().order_by("name")
    serializer_class = serializers.CountrySerializer


class UnitViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Unit.objects.all().order_by("name")
    serializer_class = serializers.UnitSerializer


class DataSourceViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = DataSource.objects.all().order_by("name")
    serializer_class = serializers.DataSourceSerializer


class VariableViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Variable.objects.all().order_by("name")
    serializer_class = serializers.VariableSerializer


class StationMetadataViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Station.objects.all()
    serializer_class = serializers.StationMetadataSerializer

    def get_serializer_class(self):
        if self.request.method in ['GET']:
            return serializers.StationSerializerRead
        return serializers.StationMetadataSerializer


class StationViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Station.objects.exclude(is_reference=True)

    # queryset = Station.objects.all().select_related("country").order_by("name")
    # def put(self, request, *args, **kwargs):
    #     station_object = Station.objects.get()
    #     data = request.data

    #     station_object.save()
    # serializer = serializers.StationSerializerWrite
        

    def get_serializer_class(self):
        if self.request.method in ['GET']:
            return serializers.StationSerializerRead

        return serializers.StationSerializerWrite


class StationSimpleViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Station.objects.all()
    serializer_class = serializers.StationSimpleSerializer


class StationVariableViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = StationVariable.objects.all().order_by("variable")
    serializer_class = serializers.StationVariableSerializer

    def get_queryset(self):
        queryset = StationVariable.objects.all()

        station_id = self.request.query_params.get('station_id', None)

        if station_id is not None:
            queryset = queryset.filter(station__id=station_id)

        return queryset


class StationProfileViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = StationProfile.objects.all().order_by("name")
    serializer_class = serializers.StationProfileSerializer



# class DocumentViewSet(views.APIView):
#     permission_classes = (IsAuthenticated,)
#     parser_class = (FileUploadParser,)
#     queryset = Document.objects.all()
#     serializer_class = serializers.DocumentSerializer
#     available_decoders = {'HOBO': read_file_hobo, 'TOA5': read_file_toa5}
#     decoders = Decoder.objects.all().exclude(name='DCP TEXT').exclude(name='NESA')

#     def put(self, request, format=None):
#         selected_decoder = 'TOA5'

#         if 'decoder' in request.data.keys():
#             selected_decoder = request.data['decoder']

#         serializer = serializers.DocumentSerializer(data=request.data)

#         if serializer.is_valid():
#             document = serializer.save()
#             self.available_decoders[selected_decoder].delay(document.file.path)
#             return Response({"message": "FIle uploaded successfully!"}, status=status.HTTP_201_CREATED)

#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

#     def post(self, request, format=None):
#         return self.put(request, format=None)


class AdministrativeRegionViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = AdministrativeRegion.objects.all().order_by("name")
    serializer_class = serializers.AdministrativeRegionSerializer


@api_view(['GET'])
def station_telemetry_data(request, date):
    mock = {
        'temperature': {
            'min': 10,
            'max': 13,
            'avg': 16
        },
        'relativeHumidity': {
            'min': 10,
            'max': 13,
            'avg': 16
        },
        'precipitation': {
            'current': 123
        },
        'windDirection': {
            'current': 'SW'
        },
        'windSpeed': {
            'current': 11,
            'max': 12
        },
        'windGust': {
            'current': 12,
            'max': 11
        },
        'solarRadiation': {
            'current': 12
        },
        'atmosphericPressure': {
            'current': 11
        }
    }

    data = {
        'latest': mock,
        'last24': mock,
        'current': mock,
    }

    return Response(data)


def raw_data_list(request):
    search_type = request.GET.get('search_type')
    search_value = request.GET.get('search_value')
    search_value2 = request.GET.get('search_value2')

    # The API accepts UTC timestamps (the trailing Z means UTC).
    now_utc = datetime.datetime.now(datetime.timezone.utc)
    search_date_start = request.GET.get(
        'search_date_start',
        (now_utc - datetime.timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%SZ')
    )
    search_date_end = request.GET.get(
        'search_date_end',
        now_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
    )

    if search_type not in ('variable', 'station', 'stationvariable'):
        return JsonResponse(
            {'message': 'Invalid search_type.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not search_value or (search_type == 'stationvariable' and not search_value2):
        return JsonResponse(
            {'message': 'Missing station or variable search parameter.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        start_date = datetime.datetime.strptime(search_date_start, '%Y-%m-%dT%H:%M:%SZ')
        end_date = datetime.datetime.strptime(search_date_end, '%Y-%m-%dT%H:%M:%SZ')
    except ValueError:
        return JsonResponse(
            {'message': 'Invalid date format. Expected YYYY-MM-DDTHH:MI:SSZ.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if end_date < start_date:
        return JsonResponse(
            {'message': 'End date must be on or after start date.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    if end_date - start_date > datetime.timedelta(days=10):
        return JsonResponse(
            {'message': 'Interval between start and end date cannot exceed 9 days.'},
            status=status.HTTP_400_BAD_REQUEST
        )

    # The existing endpoint accepts a station code or a numeric station ID.
    if search_type in ('station', 'stationvariable'):
        try:
            station = Station.objects.get(code=search_value)
        except Station.DoesNotExist:
            try:
                station = Station.objects.get(pk=search_value)
            except (Station.DoesNotExist, TypeError, ValueError):
                return JsonResponse(
                    {'message': 'Station not found.'},
                    status=status.HTTP_404_NOT_FOUND
                )
        search_value = station.id

    # Effective measurement and QC precedence:
    #   validated   -> consisted, validated_flag
    #   unvalidated -> measured, quality_flag
    # manual_flag is intentionally not used.
    sql_string = """
        SELECT
            a.station_id,
            a.variable_id,
            b.symbol,
            b.name,
            c.name,
            c.symbol,
            CASE
                WHEN a.is_validated IS TRUE THEN a.consisted
                ELSE a.measured
            END AS effective_value,
            a.datetime,
            q.symbol AS quality_flag,
            b.variable_type,
            a.code,
            q.color AS flag_color
        FROM raw_data a
        JOIN wx_variable b ON a.variable_id = b.id
        LEFT JOIN wx_unit c ON b.unit_id = c.id
        LEFT JOIN wx_qualityflag q
            ON q.id = CASE
                WHEN a.is_validated IS TRUE THEN a.validated_flag
                ELSE a.quality_flag
            END
        WHERE a.datetime >= %s AND a.datetime <= %s
    """
    params = [search_date_start, search_date_end]

    if search_type == 'variable':
        sql_string += ' AND a.variable_id = %s'
        params.append(search_value)
    else:
        sql_string += ' AND a.station_id = %s'
        params.append(search_value)
        if search_type == 'stationvariable':
            sql_string += ' AND a.variable_id = %s'
            params.append(search_value2)

    sql_string += ' ORDER BY a.datetime'

    response = {'results': [], 'messages': []}
    with connection.cursor() as cursor:
        cursor.execute(sql_string, params)

        for row in cursor.fetchall():
            # Code-type observations have historically used the separate code field.
            if row[9] is not None and row[9].lower() == 'code':
                value = row[10]
            else:
                value = round(row[6], 2) if row[6] is not None else None

            response['results'].append({
                'station': row[0],
                'date': row[7],
                'value': value,
                'quality_flag': row[8],
                'flag_color': row[11],
                'variable': {
                    'symbol': row[2],
                    'name': row[3],
                    'unit_name': row[4],
                    'unit_symbol': row[5]
                }
            })

    if response['results']:
        return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(
        {'message': 'No data found.'},
        status=status.HTTP_404_NOT_FOUND
    )



def hourly_summary_list(request):
    search_type = request.GET.get('search_type', None)
    search_value = request.GET.get('search_value', None)
    search_value2 = request.GET.get('search_value2', None)
    search_date_start = request.GET.get(
        'search_date_start',
        default=(datetime.datetime.now() - datetime.timedelta(days=30)).strftime('%Y-%m-%dT%H:%M:%SZ')
    )
    search_date_end = request.GET.get(
        'search_date_end',
        default=datetime.datetime.now().strftime('%Y-%m-%dT%H:%M:%SZ')
    )
    sql_string = ""

    response = {
        'results': [],
        'messages': [],
    }

    try:
        start_date = datetime.datetime.strptime(search_date_start, '%Y-%m-%dT%H:%M:%SZ')
        end_date = datetime.datetime.strptime(search_date_end, '%Y-%m-%dT%H:%M:%SZ')

    except ValueError:
        message = 'Invalid date format. Expected YYYY-MM-DDTHH:MI:SSZ'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    delta = end_date - start_date

    if delta.days > 32:  # Restrict queries to max 31 days
        message = 'Interval between start date and end date is greater than one month.'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    if search_type in ['station', 'stationvariable']:
        try:
            station = Station.objects.get(code=search_value)
        except ObjectDoesNotExist:
            station = Station.objects.get(pk=search_value)
        finally:
            search_value = station.id

    if search_type is not None and search_type == 'variable':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   num_records,
                   datetime as data
              FROM hourly_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
        WHERE b.id=%s AND datetime >= %s AND datetime <= %s"""

    if search_type is not None and search_type == 'station':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   num_records,
                   datetime as data
              FROM hourly_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
             WHERE station_id=%s AND datetime >= %s AND datetime <= %s"""

    if search_type is not None and search_type == 'stationvariable':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   num_records,
                   datetime as data
              FROM hourly_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
             WHERE station_id=%s AND variable_id=%s AND datetime >= %s AND datetime <= %s"""

    if sql_string:
        sql_string += " ORDER BY datetime"

        with connection.cursor() as cursor:

            if search_type is not None and search_type == 'stationvariable':

                cursor.execute(sql_string, [search_value, search_value2, search_date_start, search_date_end])

            else:

                cursor.execute(sql_string, [search_value, search_date_start, search_date_end])

            rows = cursor.fetchall()

            for row in rows:

                value = None

                if row[4] in [1, 2]:
                    value = row[9]

                elif row[4] == 3:
                    value = row[7]

                elif row[4] == 4:
                    value = row[8]

                elif row[4] == 6:
                    value = row[10]

                else:
                    value = row[10]

                if value is None:

                    print('variable {} does not have supported sampling operation {}'.format(row[1], row[4]))

                else:

                    obj = {
                        'station': row[0],
                        'date': row[12],
                        'value': round(value, 2),
                        'min': round(row[7], 2),
                        'max': round(row[8], 2),
                        'avg': round(row[9], 2),
                        'sum': round(row[10], 2),
                        'count': round(row[11], 2),
                        'variable': {
                            'symbol': row[2],
                            'name': row[3],
                            'unit_name': row[5],
                            'unit_symbol': row[6],
                        }
                    }

                    response['results'].append(obj)

            if response['results']:
                return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(data=response)


def daily_summary_list(request):
    search_type = request.GET.get('search_type', None)
    search_value = request.GET.get('search_value', None)
    search_value2 = request.GET.get('search_value2', None)
    search_date_start = request.GET.get(
        'search_date_start',
        default=(datetime.datetime.now() - datetime.timedelta(days=365)).strftime('%Y-%m-%d')
    )
    search_date_end = request.GET.get(
        'search_date_end',
        default=datetime.datetime.now().strftime('%Y-%m-%d')
    )
    sql_string = ""

    response = {
        'results': [],
        'messages': [],
    }

    try:
        start_date = datetime.datetime.strptime(search_date_start, '%Y-%m-%d')
        end_date = datetime.datetime.strptime(search_date_end, '%Y-%m-%d')

    except ValueError:
        message = 'Invalid date format. Expected YYYY-MM-DD'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    delta = end_date - start_date

    if delta.days > 400:  # Restrict queries to max 400 days
        message = 'Interval between start date and end date is greater than 13 months.'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    if search_type in ['station', 'stationvariable']:
        try:
            station = Station.objects.get(code=search_value)
        except ObjectDoesNotExist:
            station = Station.objects.get(pk=search_value)
        finally:
            search_value = station.id

    if search_type is not None and search_type == 'variable':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   day,
                   num_records
              FROM daily_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
        WHERE b.id = %s 
          AND day >= %s 
          AND day <= %s"""

    if search_type is not None and search_type == 'station':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   day,
                   num_records
              FROM daily_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
             WHERE station_id=%s AND day >= %s AND day <= %s"""

    if search_type is not None and search_type == 'stationvariable':
        sql_string = """
            SELECT station_id,
                   variable_id,
                   b.symbol,
                   b.name,
                   b.sampling_operation_id,
                   c.name,
                   c.symbol,
                   min_value,
                   max_value,
                   avg_value,
                   sum_value,
                   day,
                   num_records
              FROM daily_summary a
        INNER JOIN wx_variable b ON a.variable_id=b.id
        INNER JOIN wx_unit c ON b.unit_id=c.id
             WHERE station_id=%s AND variable_id=%s AND day >= %s AND day <= %s"""

    if sql_string:
        sql_string += " ORDER BY day"

        with connection.cursor() as cursor:

            if search_type is not None and search_type == 'stationvariable':
                cursor.execute(sql_string, [search_value, search_value2, search_date_start, search_date_end])
            else:
                cursor.execute(sql_string, [search_value, search_date_start, search_date_end])

            rows = cursor.fetchall()

            for row in rows:

                value = None

                if row[4] in [1, 2]:
                    value = row[9]

                elif row[4] == 3:
                    value = row[7]

                elif row[4] == 4:
                    value = row[8]

                elif row[4] == 6:
                    value = row[10]

                else:
                    value = row[10]

                if value is not None:

                    obj = {
                        'station': row[0],
                        'date': row[11],
                        'value': round(value, 2),
                        'min': round(row[7], 2),
                        'max': round(row[8], 2),
                        'avg': round(row[9], 2),
                        'total': round(row[10], 2),
                        'count': row[12],
                        'variable': {
                            'symbol': row[2],
                            'name': row[3],
                            'unit_name': row[5],
                            'unit_symbol': row[6],
                        }
                    }

                    response['results'].append(obj)

                else:
                    JsonResponse(data={
                        "message": 'variable {} does not have supported sampling operation {}'.format(row[1], row[4])},
                        status=status.HTTP_400_BAD_REQUEST)

            if response['results']:
                return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(data=response)


def monthly_summary_list(request):
    search_type = request.GET.get('search_type', None)
    search_value = request.GET.get('search_value', None)
    search_value2 = request.GET.get('search_value2', None)
    search_date_start = request.GET.get(
        'search_date_start',
        default=(datetime.datetime.now() - datetime.timedelta(days=365)).strftime('%Y-%m-%d')
    )
    search_date_end = request.GET.get(
        'search_date_end',
        default=datetime.datetime.now().strftime('%Y-%m-%d')
    )

    sql_string = ""

    response = {
        'count': -999,
        'next': None,
        'previous': None,
        'results': []
    }

    try:
        start_date = datetime.datetime.strptime(search_date_start, '%Y-%m-%d')
        end_date = datetime.datetime.strptime(search_date_end, '%Y-%m-%d')

    except ValueError:
        message = 'Invalid date format. Expected YYYY-MM-DD'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    if search_type in ['station', 'stationvariable']:
        try:
            station = Station.objects.get(code=search_value)
        except ObjectDoesNotExist:
            station = Station.objects.get(pk=search_value)
        finally:
            search_value = station.id

    if search_type is not None and search_type == 'variable':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol,
                    b.name,
                    b.sampling_operation_id,
                    c.name,
                    c.symbol,
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM monthly_summary a
            JOIN wx_variable b ON a.variable_id=b.id 
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE b.id = %s
              AND date >= %s 
              AND date <= %s
        """

    if search_type is not None and search_type == 'station':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol, 
                    b.name, 
                    b.sampling_operation_id,
                    c.name, 
                    c.symbol, 
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM monthly_summary a 
            JOIN wx_variable b ON a.variable_id=b.id
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE station_id = %s 
              AND date >= %s AND date <= %s
        """

    if search_type is not None and search_type == 'stationvariable':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol, 
                    b.name, 
                    b.sampling_operation_id,
                    c.name, 
                    c.symbol, 
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM monthly_summary a 
            JOIN wx_variable b ON a.variable_id=b.id
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE station_id = %s 
              AND variable_id = %s
              AND date >= %s AND date <= %s
        """

    if sql_string:
        sql_string += " ORDER BY month"

        with connection.cursor() as cursor:

            if search_type is not None and search_type == 'stationvariable':
                cursor.execute(sql_string, [search_value, search_value2, start_date, end_date])
            else:
                cursor.execute(sql_string, [search_value, start_date, end_date])

            rows = cursor.fetchall()

            for row in rows:

                value = None

                if row[4] in [1, 2]:
                    value = row[9]

                elif row[4] == 3:
                    value = row[7]

                elif row[4] == 4:
                    value = row[8]

                elif row[4] == 6:
                    value = row[10]

                else:
                    value = row[10]

                if value is not None:

                    obj = {
                        'station': row[0],
                        'date': row[11],
                        'value': round(value, 2),
                        'min': round(row[7], 2),
                        'max': round(row[8], 2),
                        'avg': round(row[9], 2),
                        'total': round(row[10], 2),
                        'count': row[12],
                        'variable': {
                            'symbol': row[2],
                            'name': row[3],
                            'unit_name': row[5],
                            'unit_symbol': row[6],
                        }
                    }

                    response['results'].append(obj)

                else:
                    JsonResponse(data={
                        "message": 'variable {} does not have supported sampling operation {}'.format(row[1], row[4])},
                        status=status.HTTP_400_BAD_REQUEST)

            if response['results']:
                return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(data=response)


def yearly_summary_list(request):
    search_type = request.GET.get('search_type', None)
    search_value = request.GET.get('search_value', None)
    search_value2 = request.GET.get('search_value2', None)
    search_date_start = request.GET.get(
        'search_date_start',
        default=(datetime.datetime.now() - datetime.timedelta(days=365)).strftime('%Y-%m-%d')
    )
    search_date_end = request.GET.get(
        'search_date_end',
        default=datetime.datetime.now().strftime('%Y-%m-%d')
    )

    sql_string = ""

    response = {
        'count': -999,
        'next': None,
        'previous': None,
        'results': []
    }

    try:
        start_date = datetime.datetime.strptime(search_date_start, '%Y-%m-%d')
        end_date = datetime.datetime.strptime(search_date_end, '%Y-%m-%d')

    except ValueError:
        message = 'Invalid date format. Expected YYYY-MM-DD'
        return JsonResponse(data={"message": message}, status=status.HTTP_400_BAD_REQUEST)

    if search_type in ['station', 'stationvariable']:
        try:
            station = Station.objects.get(code=search_value)
        except ObjectDoesNotExist:
            station = Station.objects.get(pk=search_value)
        finally:
            search_value = station.id

    if search_type is not None and search_type == 'variable':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol,
                    b.name,
                    b.sampling_operation_id,
                    c.name,
                    c.symbol,
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM yearly_summary a
            JOIN wx_variable b ON a.variable_id=b.id 
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE b.id = %s
              AND date >= %s 
              AND date <= %s
        """

    if search_type is not None and search_type == 'station':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol, 
                    b.name, 
                    b.sampling_operation_id,
                    c.name, 
                    c.symbol, 
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM yearly_summary a 
            JOIN wx_variable b ON a.variable_id=b.id
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE station_id = %s 
              AND date >= %s AND date <= %s
        """

    if search_type is not None and search_type == 'stationvariable':
        sql_string = """
            SELECT  station_id,
                    variable_id,
                    b.symbol, 
                    b.name, 
                    b.sampling_operation_id,
                    c.name, 
                    c.symbol, 
                    min_value,
                    max_value,
                    avg_value,
                    sum_value,
                    date::date,
                    num_records
            FROM yearly_summary a 
            JOIN wx_variable b ON a.variable_id=b.id
            JOIN wx_unit c ON b.unit_id=c.id 
            WHERE station_id = %s 
              AND variable_id = %s
              AND date >= %s AND date <= %s
        """

    if sql_string:
        sql_string += " ORDER BY year"

        with connection.cursor() as cursor:

            if search_type is not None and search_type == 'stationvariable':
                cursor.execute(sql_string, [search_value, search_value2, start_date, end_date])
            else:
                cursor.execute(sql_string, [search_value, start_date, end_date])

            rows = cursor.fetchall()

            for row in rows:

                value = None

                if row[4] in [1, 2]:
                    value = row[9]

                elif row[4] == 3:
                    value = row[7]

                elif row[4] == 4:
                    value = row[8]

                elif row[4] == 6:
                    value = row[10]

                else:
                    value = row[10]

                if value is not None:

                    obj = {
                        'station': row[0],
                        'date': row[11],
                        'value': round(value, 2),
                        'min': round(row[7], 2),
                        'max': round(row[8], 2),
                        'avg': round(row[9], 2),
                        'total': round(row[10], 2),
                        'count': row[12],
                        'variable': {
                            'symbol': row[2],
                            'name': row[3],
                            'unit_name': row[5],
                            'unit_symbol': row[6],
                        }
                    }

                    response['results'].append(obj)

                else:
                    JsonResponse(data={
                        "message": 'variable {} does not have supported sampling operation {}'.format(row[1], row[4])},
                        status=status.HTTP_400_BAD_REQUEST)

            if response['results']:
                return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(data=response)


@api_view(['GET'])
def station_geo_features(request, lon, lat):
    longitude = float(lon)
    latitude = float(lat)

    altitude = get_altitude(longitude, latitude)

    watershed = get_watershed(longitude, latitude)

    data = {
        'elevation': altitude,
        'watershed': watershed,
        'longitude': longitude,
        'latitude': latitude,
    }

    return Response(data)


def get_last24_data(station_id):
    result = []
    max_date = None

    query = """
        SELECT
            last24h.datetime,
            var.name,
            var.symbol,
            var.sampling_operation_id,
            unit.name,
            unit.symbol,
            last24h.min_value,
            last24h.max_value,
            last24h.avg_value,
            last24h.sum_value,
            last24h.latest_value
        FROM
            last24h_summary last24h
        INNER JOIN
            wx_variable var ON last24h.variable_id=var.id
        INNER JOIN
            wx_unit unit ON var.unit_id=unit.id
        WHERE
            last24h.station_id=%s
        ORDER BY var.name"""

    with connection.cursor() as cursor:

        cursor.execute(query, [station_id])

        rows = cursor.fetchall()

        for row in rows:

            value = None

            if row[3] == 1:
                value = row[10]

            elif row[3] == 2:
                value = row[8]

            elif row[3] == 3:
                value = row[6]

            elif row[3] == 4:
                value = row[7]

            elif row[3] == 6:
                value = row[9]

            if value is None:
                print('variable {} does not have supported sampling operation {}'.format(row[1], row[3]))

            obj = {
                'value': value,
                'variable': {
                    'name': row[1],
                    'symbol': row[2],
                    'unit_name': row[4],
                    'unit_symbol': row[5]
                }
            }
            result.append(obj)

        max_date = cache.get('last24h_summary_last_run', None)

    return result, max_date


def get_latest_data(station_id):
    result = []
    max_date = None

    query = """
        SELECT CASE WHEN var.variable_type ilike 'code' THEN latest.last_data_code ELSE latest.last_data_value::varchar END as value,
               latest.last_data_datetime,
               var.name,
               var.symbol,
               unit.name,
               unit.symbol
        FROM wx_stationvariable latest
        INNER JOIN wx_variable var ON latest.variable_id=var.id
        LEFT JOIN wx_unit unit ON var.unit_id=unit.id
        WHERE latest.station_id=%s 
          AND latest.last_data_value is not null
          AND latest.last_data_datetime = ( SELECT MAX(most_recent.last_data_datetime)
                                            FROM wx_stationvariable most_recent
                                            WHERE most_recent.station_id=latest.station_id 
                                                AND most_recent.last_data_value is not null)
        ORDER BY var.name
        """

    with connection.cursor() as cursor:

        cursor.execute(query, [station_id])

        rows = cursor.fetchall()

        for row in rows:
            obj = {
                'value': row[0],
                'variable': {
                    'name': row[2],
                    'symbol': row[3],
                    'unit_name': row[4],
                    'unit_symbol': row[5]
                }
            }
            result.append(obj)

        if rows:
            max_date = rows[-1][1]

    return result, max_date


def get_current_data(station_id):
    result = []
    max_date = None

    station = Station.objects.get(id=station_id)
    station_offset = station.utc_offset_minutes

    # detemining the day based on the stations time. The current installations date could be used but using the stations time would be more accurate.
    parameter_timezone = pytz.FixedOffset(station_offset)
    today = datetime.datetime.now().astimezone(parameter_timezone).date()

    query = """
        SELECT current.day,
               var.name,
               var.symbol,
               var.sampling_operation_id,
               unit.name,
               unit.symbol,
               current.min_value,
               current.max_value,
               current.avg_value,
               current.sum_value
        FROM daily_summary current
        INNER JOIN wx_variable var ON current.variable_id=var.id
        INNER JOIN wx_unit unit ON var.unit_id=unit.id
        WHERE current.station_id=%s and current.day=%s
        ORDER BY current.day, var.name
    """

    with connection.cursor() as cursor:

        cursor.execute(query, [station_id, today])

        rows = cursor.fetchall()

        for row in rows:

            value = None

            if row[3] in (1, 2):
                value = row[8]

            elif row[3] == 3:
                value = row[6]

            elif row[3] == 4:
                value = row[7]

            elif row[3] == 6:
                value = row[9]

            if value is None:
                print('variable {} does not have supported sampling operation {}'.format(row[1], row[3]))

            obj = {
                'value': value,
                'variable': {
                    'name': row[1],
                    'symbol': row[2],
                    'unit_name': row[4],
                    'unit_symbol': row[5]
                }
            }
            result.append(obj)

        max_date = cache.get('daily_summary_last_run', None)

    return result, max_date


@api_view(['GET'])
def livedata(request, code):
    try:
        station = Station.objects.get(code=code)
    except ObjectDoesNotExist as e:
        station = Station.objects.get(pk=code)
    
    id = station.id

    station_offset = station.utc_offset_minutes # station offset

    past24h_data, past24h_max_date = get_last24_data(station_id=id)
    latest_data, latest_max_date = get_latest_data(station_id=id)
    current_data, current_max_date = get_current_data(station_id=id)

    station_data = serializers.StationSerializerRead(station).data

    return Response(
        {
            'station': station_data,
            'station_name': station.name,
            'station_id': station.id,
            'past24h': past24h_data,
            'past24h_last_update': past24h_max_date, # in utc
            'latest': latest_data,
            'latest_last_update': latest_max_date, # in utc
            'currentday': current_data,
            'currentday_last_update': current_max_date, # in utc

            # getting the last update time in Station Time (using stations utc offset in minutes)
            'station_offset': station_offset,
            'past24h_last_update_station_time': tasks.convert_utc_to_offset(past24h_max_date, station_offset),
            'latest_last_update_station_time': tasks.convert_utc_to_offset(latest_max_date, station_offset),
            'currentday_last_update_station_time': tasks.convert_utc_to_offset(current_max_date, station_offset),
        }
        , status=status.HTTP_200_OK)



class WatershedList(generics.ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = serializers.WatershedSerializer
    queryset = Watershed.objects.all().order_by("watershed")


class StationCommunicationList(generics.ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = serializers.StationCommunicationSerializer
    queryset = StationCommunication.objects.all()


class DecoderList(generics.ListAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = serializers.DecoderSerializer
    queryset = Decoder.objects.all().order_by("name")


class QualityFlagList(viewsets.ReadOnlyModelViewSet):
    permission_classes = (IsAuthenticated,)
    serializer_class = serializers.QualityFlagSerializer
    queryset = QualityFlag.objects.all().order_by("name")


@wx_mapped_permission_required
def get_qc_list(request):
    if request.method == 'GET':
        station_id = request.GET.get('station_id', None)
        variable_id = request.GET.get('variable_id', None)
        start_date = request.GET.get('start_date', None)
        end_date = request.GET.get('end_date', None)
        is_automatic_raw = Station.objects.get(id=station_id).is_automatic

        if station_id is None:
            return JsonResponse(data={"message": "'station_id' parameter cannot be null."}, status=status.HTTP_400_BAD_REQUEST)

        if variable_id is None:
            return JsonResponse(data={"message": "'variable_id' parameter cannot be null."},
                         status=status.HTTP_400_BAD_REQUEST)
        
        # ------------------------------------------------------------------
        # Validate is_automatic flag (controls allowed date range)
        # ------------------------------------------------------------------
        # Normalize input (e.g. "True", "FALSE" -> "true"/"false")
        is_automatic = str(is_automatic_raw).lower()

        # Only allow explicit boolean strings
        if is_automatic not in ("true", "false"):
            return JsonResponse({"message": "'Automatic' must be 'true' or 'false'."},
                                status=status.HTTP_400_BAD_REQUEST)

        # Automatic stations (AWS) → max 9 days
        # Manual stations → max 33 days
        limit_days = 9 if is_automatic == "true" else 33

        station_type = "Automatic" if is_automatic == "true" else "Manual"

        # ------------------------------------------------------------------
        # Require BOTH start_date and end_date (prevents accidental huge scans)
        # ------------------------------------------------------------------
        if (start_date and not end_date) or (end_date and not start_date):
            return JsonResponse({"message": "Both start date and end date are required."},
                                status=status.HTTP_400_BAD_REQUEST)

        # ------------------------------------------------------------------
        # Parse dates
        # ------------------------------------------------------------------

        station_offset_min = tasks.get_station_offset_min(station_id)

        start_dt = parse_datetime(start_date) if start_date else None
        end_dt = parse_datetime(end_date) if end_date else None

        # Construct the timezone using the station offset in minutes
        station_tz = timezone(timedelta(minutes=station_offset_min))

        if start_dt:
            # 1. Attach the station timezone offset
            # 2. Convert directly to UTC
            start_dt = start_dt.replace(tzinfo=station_tz).astimezone(timezone.utc)

        else: # Invalid date formats
            return JsonResponse({"message": "Invalid start date."},
                                status=status.HTTP_400_BAD_REQUEST)

        if end_dt:
            # 1. Attach the station timezone offset
            # 2. Convert directly to UTC
            end_dt = end_dt.replace(tzinfo=station_tz).astimezone(timezone.utc)
        else: # Invalid date formats
            return JsonResponse({"message": "Invalid end date."},
                                status=status.HTTP_400_BAD_REQUEST)


        # ------------------------------------------------------------------
        # Validate date ordering + enforce allowed range
        # ------------------------------------------------------------------
        if start_dt and end_dt:

            # End date must not be before start date
            if end_dt < start_dt:
                return JsonResponse({"message": "end date must be greater than or equal to the start date."},
                                    status=status.HTTP_400_BAD_REQUEST)

            # Inclusive day count (e.g. Feb 1 → Feb 7 = 7 days, not 6)
            inclusive_days = (end_dt - start_dt).days + 1

            # Enforce station-specific maximum window
            if inclusive_days > limit_days:
                return JsonResponse(
                    {
                        "message": f"Date range too large. Max allowed is {limit_days} days for {station_type} stations."
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        sql_string = ""
        where_parameters = [station_id, variable_id]

        response = {
            'count': -999,
            'next': None,
            'previous': None,
            'results': []
        }

        sql_string = """SELECT value.datetime
                            ,value.measured
                            ,value.consisted
                            ,value.quality_flag
                            ,value.manual_flag
                            ,value.station_id
                            ,value.variable_id
                            ,value.remarks
                            ,value.qc_range_quality_flag
                            ,value.qc_step_quality_flag
                            ,value.qc_persist_quality_flag
                            ,value.proposed_value
                            ,value.validated_flag
                            ,value.validated_remarks
                            ,value.is_validated
                        FROM raw_data as value
                        WHERE value.station_id=%s
                        AND value.variable_id=%s
                    """

        if start_dt is not None and end_dt is not None:
            where_parameters.append(start_dt)
            where_parameters.append(end_dt)
            sql_string += " AND value.datetime >= %s AND value.datetime <= %s"

        elif start_dt is not None:
            where_parameters.append(start_dt)
            sql_string += " AND value.datetime >= %s"

        elif end_dt is not None:
            where_parameters.append(end_dt)
            sql_string += " AND value.datetime <= %s "

        sql_string += " ORDER BY value.datetime "


        task = tasks.get_qc_data.delay(sql_string, where_parameters, response, station_id)

        return JsonResponse({"task_id": task.id})

    return JsonResponse({'message': 'Only the GET method is allowed.'}, status=status.HTTP_400_BAD_REQUEST)


@wx_mapped_permission_required
def update_qc_list(request):
    if request.method == "PATCH":

        can_write = bool(has_any_feature_permission(request, "quality-control:write"))
        if not can_write:
            return JsonResponse(
                {"message": "You do not have permission to save quality-control changes."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Compute this on the server; never read it from the request body.
        can_validate = bool(
            can_write and has_any_group_access(request, "5,7")
        )

        station_id = request.GET.get("station_id")
        variable_id = request.GET.get("variable_id")
        req_datetime = request.GET.get("datetime")

        if station_id is None:
            return JsonResponse({"message": "'station_id' parameter cannot be null."},
                                status=status.HTTP_400_BAD_REQUEST)
        if variable_id is None:
            return JsonResponse({"message": "'variable_id' parameter cannot be null."},
                                status=status.HTTP_400_BAD_REQUEST)
        if req_datetime is None:
            return JsonResponse({"message": "'datetime' parameter cannot be null."},
                                status=status.HTTP_400_BAD_REQUEST)

        try:
            station_id = int(station_id)
            variable_id = int(variable_id)

            # variable id is < 0 and not <= because precipitation has an id of 0
            if station_id <= 0 or variable_id < 0:
                return JsonResponse(
                    {"message": "Station Id and Variable Id must be positive integers."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # expecting the a UTC datetime value
            req_datetime = datetime.datetime.strptime(req_datetime, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            return JsonResponse({"message": "Invalid parameter type."},
                                status=status.HTTP_400_BAD_REQUEST)

        # BODY JSON
        try:
            body = json.loads(request.body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JsonResponse(
                {"message": "Invalid JSON body."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(body, dict):
            return JsonResponse(
                {"message": "The request body must be a JSON object."},
                status=status.HTTP_400_BAD_REQUEST,
            )


        validation_fields = tasks.QC_VALIDATION_FIELDS.intersection(body)
        if validation_fields and not can_validate:
            return JsonResponse(
                {"message": "You do not have permission to change validation fields."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if set(body) - tasks.ALLOWED_UPDATE_FIELDS:
            return JsonResponse(
                {"message": "Unsupported QC update fields."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        
        set_parts = []
        params = []

        updates = {}

        # catch ValueError & TypeError rather than only ValueError for the "manual_flag", "validated_flag", "proposed_value", "consisted" feilds
        for field in ("manual_flag", "validated_flag", "proposed_value", "consisted"):
            if field in body and isinstance(body[field], bool):
                return JsonResponse(
                    {"message": f"{field} cannot be a boolean."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        # manual flag, proposed value & remarks options
        if "manual_flag" in body:
            try:
                updates["manual_flag"] = parse_int_value(body["manual_flag"])
            except ValueError:
                return JsonResponse({"message": "Wrong manual flag value type."},
                                    status=status.HTTP_400_BAD_REQUEST)

        if "proposed_value" in body:
            try:
                updates["proposed_value"] = parse_float_value(body["proposed_value"])
            except ValueError:
                return JsonResponse({"message": "Wrong proposed value value type. Please enter a float value."},
                                    status=status.HTTP_400_BAD_REQUEST)

        if "remarks" in body:
            updates["remarks"] = body["remarks"]

        # validation options:
        if "validated_flag" in body:
            try:
                updates["validated_flag"] = parse_int_value(body["validated_flag"])
            except ValueError:
                return JsonResponse({"message": "Wrong validated flag value type."},
                                    status=status.HTTP_400_BAD_REQUEST)

        if "consisted" in body:
            try:
                updates["consisted"] = parse_float_value(body["consisted"])
            except ValueError:
                return JsonResponse({"message": "Wrong validated value (consisted) value type. Please enter a float value."},
                                    status=status.HTTP_400_BAD_REQUEST)

        if "validated_remarks" in body:
            updates["validated_remarks"] = body["validated_remarks"]

        if "is_validated" in body:
            if type(body["is_validated"]) is not bool:
                return JsonResponse(
                    {"message": "is_validated must be true or false."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            updates["is_validated"] = body["is_validated"]


        if "validated_flag" in updates:
            flag = updates["validated_flag"]
            if flag is not None and (
                type(flag) is not int or flag not in tasks.QC_VALIDATED_FLAG_IDS
            ):
                return JsonResponse(
                    {"message": "Validated Flag must be Not Checked, Good, or Missing."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        for field in ("proposed_value", "consisted"):
            if field in updates and updates[field] is not None:
                if not math.isfinite(updates[field]):
                    return JsonResponse(
                        {"message": f"{field} must be a finite number."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )

        for field in ("remarks", "validated_remarks"):
            if field in updates and updates[field] is not None:
                if not isinstance(updates[field], str) or len(updates[field]) > 120:
                    return JsonResponse(
                        {"message": f"{field} must be text of at most 120 characters."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                    
        # Single view, after parsing manual_flag and before enqueueing:
        flag = updates.get("manual_flag")
        if flag is not None and not QualityFlag.objects.filter(pk=flag).exists():
            return JsonResponse(
                {"message": "Invalid manual flag."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # updates must be populated
        if not updates:
            return JsonResponse({"message": "Send at least one QC field to update."},
                                status=status.HTTP_400_BAD_REQUEST)

        task = tasks.qc_validation_save.delay(
            station_id=station_id,
            variable_id=variable_id,
            req_datetime=req_datetime.strftime("%Y-%m-%dT%H:%M:%SZ"),
            updates=updates,
            can_validate=can_validate,
        )

        return JsonResponse({"task_id": task.id})

    return JsonResponse({'message': 'Only the PATCH method is allowed.'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@wx_mapped_permission_required
def get_qc_description(request):
    station_id = request.GET.get("station_id")
    variable_id = request.GET.get("variable_id")
    date_value = request.GET.get("datetime")

    # -------------------------
    # Validation
    # -------------------------
    if station_id is None:
        return JsonResponse(
            {"message": "'Station Id' parameter cannot be null."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if variable_id is None:
        return JsonResponse(
            {"message": "'Variable Id' parameter cannot be null."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if date_value is None:
        return JsonResponse(
            {"message": "'Datetime' parameter cannot be null."},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        station_id = int(station_id)
        variable_id = int(variable_id)
        utc_dt = datetime.datetime.fromisoformat(date_value)
    except ValueError:
        return JsonResponse(
            {"message": "Invalid station_id, variable_id, or datetime format."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # reject naive datetimes as we should be recieving utc times
    if utc_dt.tzinfo is None:
        return JsonResponse(
            {"message": "Datetime must NOT be naive."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # -------------------------
    # Query (TEXT columns only)
    # -------------------------
    sql = """
        SELECT
            qc_range_description,
            qc_step_description,
            qc_persist_description
        FROM raw_data
        WHERE station_id = %s
          AND variable_id = %s
          AND datetime = %s
        LIMIT 1
    """

    with connection.cursor() as cursor:
        cursor.execute(sql, [station_id, variable_id, utc_dt])
        row = cursor.fetchone()

    if row is None:
        return JsonResponse(
            {"message": "No QC description found for the given parameters."},
            # {"message": f"station_id: {station_id}, variable_id: {variable_id}, datetime: {utc_dt}"},
            status=status.HTTP_404_NOT_FOUND
        )

    # -------------------------
    # Response
    # -------------------------
    return JsonResponse(
        {
            "station_id": station_id,
            "variable_id": variable_id,
            "datetime": utc_dt.isoformat(),
            "qc_range_description": row[0],
            "qc_step_description": row[1],
            "qc_persist_description": row[2],
        },
        status=status.HTTP_200_OK
    )


@require_POST
@wx_mapped_permission_required
def qc_validate_fill_missing(request):
    ALLOWED_INTERVALS = {60, 300, 600, 900, 1800, 3600}
    
    try:
        data = json.loads(request.body)

        station_id = data["station_id"]
        variable_id = data["variable_id"]
        interval = data["interval_seconds"]

        # These are station-local naive datetimes.
        start = datetime.datetime.strptime(
            data["start_date"], "%Y-%m-%dT%H:%M:%S"
        )
        end = datetime.datetime.strptime(
            data["end_date"], "%Y-%m-%dT%H:%M:%S"
        )

    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return JsonResponse(
            {"message": "Invalid or missing request parameters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if (
        type(station_id) is not int
        or type(variable_id) is not int
        or station_id <= 0
        or variable_id < 0
        or type(interval) is not int
        or interval not in ALLOWED_INTERVALS
    ):
        return JsonResponse(
            {"message": "Invalid station, variable or interval."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if start >= end:
        return JsonResponse(
            {"message": "End date must be after start date."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    station = Station.objects.filter(pk=station_id).first()

    if station is None:
        return JsonResponse(
            {"message": "Station not found."},
            status=status.HTTP_404_NOT_FOUND,
        )

    if not StationVariable.objects.filter(
        station_id=station_id,
        variable_id=variable_id,
    ).exists():
        return JsonResponse(
            {"message": "Variable is not assigned to this station."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Pass strings to Celery rather than relying on datetime serialization.
    # The station offset is also passed so the task does not need another DB lookup.
    task = tasks.fill_missing_data.delay(
        station_id,
        variable_id,
        start.isoformat(),
        end.isoformat(),
        interval,
        station.utc_offset_minutes,
    )

    return JsonResponse(
        {"task_id": task.id},
        status=status.HTTP_200_OK,
    )


@wx_mapped_permission_required
def qc_validate_bulk(request):
    if request.method != "PATCH":
        return JsonResponse({"message": "Only the PATCH method is allowed."},
                            status=status.HTTP_400_BAD_REQUEST)

    can_write = bool(has_any_feature_permission(request, "quality-control:write"))
    if not can_write:
        return JsonResponse(
            {"message": "You do not have permission to save quality-control changes."},
            status=status.HTTP_403_FORBIDDEN,
        )

    # get station and variable ids and check them
    station_id = request.GET.get("station_id")
    variable_id = request.GET.get("variable_id")

    if station_id is None:
        return JsonResponse({"message": "'Station Id' parameter cannot be null."},
                            status=status.HTTP_400_BAD_REQUEST)
    if variable_id is None:
        return JsonResponse({"message": "'Variable Id' parameter cannot be null."},
                            status=status.HTTP_400_BAD_REQUEST)

    try:
        station_id = int(station_id)
        variable_id = int(variable_id)

        if station_id <= 0 or variable_id < 0:
            return JsonResponse(
                {"message": "Station Id and Variable Id must be positive integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )
    except ValueError:
        return JsonResponse({"message": "Invalid Station Id or Variable Id."},
                            status=status.HTTP_400_BAD_REQUEST)

    # Body JSON
    try:
        body = json.loads(request.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse(
            {"message": "Invalid JSON body."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(body, dict):
        return JsonResponse(
            {"message": "The request body must be a JSON object."},
            status=status.HTTP_400_BAD_REQUEST,
        )


    if tasks.QC_VALIDATION_FIELDS.intersection(body):
        return JsonResponse(
            {"message": "Validation fields cannot be changed through Bulk Update."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if set(body) - {"manual_flag", "remarks", "datetime_list"}:
        return JsonResponse(
            {"message": "Unsupported bulk update fields."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    manual_flag = body.get("manual_flag")
    remarks = body.get("remarks", "")
    datetime_list = body.get("datetime_list")

    if manual_flag is None:
        return JsonResponse({"message": "'Manual Flag' cannot be null."},
                            status=status.HTTP_400_BAD_REQUEST)
                            
    if datetime_list is None or not isinstance(datetime_list, list) or len(datetime_list) == 0:
        return JsonResponse({"message": "'Datetime List' must be a non-empty list."},
                            status=status.HTTP_400_BAD_REQUEST)

    if type(manual_flag) is not int:
        return JsonResponse(
            {"message": "manual_flag must be an integer."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not QualityFlag.objects.filter(pk=manual_flag).exists():
        return JsonResponse(
            {"message": "Invalid manual flag."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(remarks, str) or len(remarks) > 120:
        return JsonResponse(
            {"message": "Remarks must be text of at most 120 characters."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    req_datetime_list = []

    # Normalize/validate datetimes
    for dt_str in datetime_list:
        try:
            dt = datetime.datetime.strptime(dt_str, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=datetime.timezone.utc
            )
            # send ISO Z back to Celery (string, not datetime)
            req_datetime_list.append(dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
        except Exception:
            return JsonResponse({"message": f"Invalid datetime format: {dt_str}"},
                                status=status.HTTP_400_BAD_REQUEST)

    task = tasks.qc_manual_checks_bulk.delay(
        station_id=station_id,
        variable_id=variable_id,
        manual_flag=manual_flag,
        remarks=remarks,
        datetime_list=req_datetime_list,
    )

    return JsonResponse({"task_id": task.id}, status=status.HTTP_200_OK)

@csrf_exempt
def interpolate_endpoint(request):
    request_date = request.GET.get('request_date', None)
    variable_id = request.GET.get('variable_id', None)
    data_type = request.GET.get('data_type', None)

    sql_string = ''
    where_parameters = [variable_id, request_date]

    if data_type == 'daily':
        sql_string = """
            SELECT station.latitude
                ,station.longitude
                ,daily.avg_value
            FROM daily_summary as daily
            INNER JOIN wx_station as station ON daily.station_id=station.id
            WHERE daily.variable_id=%s and daily.day=%s
            ORDER BY daily.day
        """

    elif data_type == 'hourly':

        sql_string = """
            SELECT station.latitude
                  ,station.longitude
                  ,hourly.avg_value
            FROM hourly_summary as hourly
            INNER JOIN wx_station as station ON hourly.station_id=station.id
            WHERE hourly.variable_id=%s and hourly.datetime=%s
            ORDER BY hourly.datetime
        """

    elif data_type == 'monthly':
        sql_string = """
            SELECT station.latitude
                  ,station.longitude
                  ,monthly.avg_value
            FROM monthly_summary as monthly
            INNER JOIN wx_station as station ON monthly.station_id=station.id
            WHERE monthly.variable_id=%s and to_date(concat(lpad(monthly.year::varchar(4),4,'0'), lpad(monthly.month::varchar(2),2,'0'), '01'), 'YYYYMMDD')=date_trunc('month',TIMESTAMP %s)
            ORDER BY monthly.year, monthly.month
        """

    if sql_string and where_parameters:
        query_result = []
        with connection.cursor() as cursor:
            cursor.execute(sql_string, where_parameters)
            rows = cursor.fetchall()

            for row in rows:
                obj = {
                    'station__latitude': row[0],
                    'station__longitude': row[1],
                    'value': row[2],
                }

                query_result.append(obj)

            if not query_result:
                return JsonResponse({'message': 'No data found.'}, status=status.HTTP_400_BAD_REQUEST)

            return HttpResponse(get_interpolation_image(query_result), content_type="image/jpeg")

    return JsonResponse({'message': 'Missing parameters.'}, status=status.HTTP_400_BAD_REQUEST)


class StationOscarExportView(WxPermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = Station

    template_name = 'wx/station_oscar_export.html'

    def get_queryset(self):
        # filter out all stations which don't have a wigos, wmo_region, reporting_status, wmo_station_type
        oscar_stations = Station.objects.filter(
                                                wigos__isnull=False,
                                                wmo_region__isnull=False,
                                                reporting_status__isnull=False,
                                                wmo_station_type__isnull=False
                                            )
        
        # filter out all stations which are already in OSCAR into a list
        # export_ready_stations = [obj for obj in oscar_stations if not exso.check_station(obj.wigos, pyoscar.OSCARClient())]

        # extract primary keys of the filtered objects
        # filtered_ids = [obj.id for obj in export_ready_stations]
        filtered_ids = [obj.id for obj in oscar_stations]

        # convert filtered list back to a queryset
        filtered_queryset = Station.objects.filter(id__in=filtered_ids)

        return filtered_queryset
    

    def post(self, request, *args, **kwargs):

        try:
            # run station export task
            oscar_status_msg = export_station_to_oscar(request)

            # run slight text formating on the status messages
            for station_info in oscar_status_msg:
                if station_info.get('logs'):
                    station_info['logs'] = station_info['logs'].replace('\n', '<br/>')

                elif station_info.get('description'):
                    station_info['description'] = station_info['description'].replace('\n', '<br/>')

            # get the names of the stations with status messages
            status_station_names = list(Station.objects.filter(wigos__in=request.POST.getlist('selected_ids[]')).values_list('name', flat=True))

            response_data = {
                'success': True,
                'oscar_status_msg': oscar_status_msg,
                'status_station_names': status_station_names,
            }

        except Exception as e:
            response_data = {
                'success': False,
                'oscar_status_msg': [{'code': 406, 'description': 'An error occured when attempting to add stations to OSCAR'}],
                'message': f'An error occured when attempting to add stations to OSCAR: {e}',
            }
            
        return JsonResponse(response_data)

    
class StationListView(WxPermissionRequiredMixin, LoginRequiredMixin, ListView):
    model = Station
    queryset = Station.objects.exclude(is_reference=True)
    


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationDetailView(LoginRequiredMixin, DetailView):
    model = Station
    template_name = 'wx/station_detail.html'  # Use the appropriate template
    context_object_name = 'station'

    # Define the same layout as in the UpdateView
    layout = Layout(
        Fieldset('Station Information',
                 Row('latitude', 'longitude'),
                 Row('name', 'alias_name'),
                 Row('code', 'wigos'),
                 Row('begin_date', 'end_date', 'relocation_date'),
                 Row('wmo', 'reporting_status'),
                 Row('is_active', 'is_automatic', 'is_synoptic', 'international_exchange'),
                 Row('synoptic_code', 'synoptic_type'),
                 Row('network', 'wmo_station_type'),
                 Row('profile', 'communication_type'),
                 Row('elevation', 'country'),
                 Row('region', 'watershed'),
                 Row('wmo_region', 'utc_offset_minutes'),
                 Row('wmo_station_plataform', 'data_type'),
                 Row('observer', 'organization'),
                ),
        Fieldset('Local Environment',
                 Row('local_land_use'),
                 Row('soil_type'),
                 Row('site_description'),
                ),
        Fieldset('Instrumentation and Maintenance'),
        Fieldset('Observing Practices'),
        Fieldset('Data Processing',
                 Row('reference_station'),
                ),
        Fieldset('Historical Events'),
        Fieldset('Other Metadata',
                 Row('hydrology_station_type', 'ground_water_province'),
                 Row('existing_gauges', 'flow_direction_at_station'),
                 Row('flow_direction_above_station', 'flow_direction_below_station'),
                 Row('bank_full_stage', 'bridge_level'),
                 Row('temporary_benchmark', 'mean_sea_level'),
                 Row('river_code', 'river_course'),
                 Row('catchment_area_station', 'river_origin'),
                 Row('easting', 'northing'),
                 Row('river_outlet', 'river_length'),
                 Row('z', 'land_surface_elevation'),
                 Row('top_casing_land_surface', 'casing_diameter'),
                 Row('screen_length', 'depth_midpoint'),
                 Row('casing_type', 'datum'),
                 Row('zone')
                 )
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        
        # Disable all fields
        station_form = StationForm(instance=self.object)
        for field in station_form.fields:
            station_form.fields[field].widget.attrs['disabled'] = 'disabled'
            # Add a custom class to apply the dashed border via CSS
            station_form.fields[field].widget.attrs['class'] = 'dashed-border-field'

        context['form'] = station_form
        context['station_name'] = Station.objects.exclude(is_reference=True).values('pk', 'name')  # Fetch only pk and name
        # context['layout'] = self.layout
        return context


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationCreate(LoginRequiredMixin, SuccessMessageMixin, CreateView):
    model = Station

    success_message = "%(name)s was created successfully"
    # form_class = StationCreateForm(instance=self.object)
    form_class = StationForm

    layout = Layout(
        Fieldset('SURFACE Requirements',
                 Row('latitude', 'longitude'),
                 Row('name', 'code'),
                 Row('is_active', 'is_automatic', 'is_synoptic', 'international_exchange'),
                 Row('synoptic_code', 'synoptic_type'),
                 Row('region', 'elevation'),
                 Row('country', 'communication_type'),
                 Row('utc_offset_minutes', 'begin_date'),
                 ),
        Fieldset('Additional Options',
                #  Row('wigos'),
                 Row('wigos_part_1', 'wigos_part_2', 'wigos_part_3', 'wigos_part_4'),
                 Row('wmo_region'),
                 Row('wmo_station_type', 'reporting_status'),
                 ),
        Fieldset('OSCAR Specific Settings',
                #  Row(''),
                ),
        Fieldset('WIS2BOX Specific Settings',
                #  Row(''),
                )
    )

    # Override dispatch to initialize variables
    def dispatch(self, request, *args, **kwargs):
        # Initialize your instance variable oscar_error_message
        self.oscar_error_msg = ""
        self.is_oscar_error_msg = False
        
        # Call the parent class's dispatch method to ensure the default behavior is preserved
        return super().dispatch(request, *args, **kwargs)
    

    # ################
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # context['watersheds'] = Watershed.objects.all()
        # context['regions'] = AdministrativeRegion.objects.all()

        # to show station management buttons beneath the title
        context['is_create'] = True

        return context


    # form_valid function
    def form_valid(self, form):

        # retrieve api token and wigos_id
        oscar_api_token = self.request.POST.get('oscar_api_token')

        station_wigos_id = [f"{str(form.cleaned_data['wigos_part_1'])}-{str(CountryISOCode.objects.filter(name=form.cleaned_data['wigos_part_2']).values_list('notation', flat=True).first())}-{str(form.cleaned_data['wigos_part_3'])}-{str(form.cleaned_data['wigos_part_4'])}"]

        if oscar_api_token:
            try:
                # run station export task
                oscar_response_dict = export_station_to_oscar_wigos(station_wigos_id, oscar_api_token, form.cleaned_data)

                # check if station was succesfully added to OSCAR or not
                oscar_check = self.check_oscar_push(oscar_response_dict)

                # if oscar push was unsuccessful
                if not oscar_check[0]:

                    # get the error message (why the oscar push failed)
                    self.oscar_error_msg = oscar_check[1]['error_message']
                    # oscar has recieved failed and therefore recieved an error message
                    self.is_oscar_error_msg = True

                    # execute the form_invalid option
                    return self.form_invalid(form)

            except Exception as e:

                print(f"An error occured when attempting to add a station to OSCAR during station create!\nError: {e}")

                self.oscar_error_msg = 'An error occured when attempting to add a station to OSCAR during station creation!'

                self.is_oscar_error_msg = True

                return self.form_invalid(form)

        return super().form_valid(form)


    def form_invalid(self, form):
        # default behavior catches form errors
        response = super().form_invalid(form)

        response.context_data['oscar_error_msg'] = self.oscar_error_msg
        response.context_data['is_oscar_error_msg'] = self.is_oscar_error_msg

        return response

    # go to the station variable page after creating a station
    def get_success_url(self):
        return reverse(
            'stationvariable-list',
            kwargs={'pk': self.object.pk}
        )

    # fxn to check if station was successfully added to oscar
    def check_oscar_push(self, oscar_response):
        oscar_response_message = {'error_message': ""}

        if oscar_response.get('code'):
            if oscar_response['code'] == 401:
                oscar_response_message['error_message'] = "Incorrect API token!\nTo be able to access OSCAR a valid API token is required.\nEnter the correct API token or please contact OSCAR service desk!"
            elif oscar_response['code'] == 412:
                oscar_response_message['error_message'] = oscar_response['description']
            else:
                oscar_response_message['error_message'] = "An error occured when attempting to add a station to OSCAR during station creation!"


        # return true is oscar push was successful
        elif oscar_response.get('xmlStatus'):

            if  oscar_response['xmlStatus'] == 'SUCCESS':
                return [True]
            else:
                oscar_response_message['error_message'] = oscar_response['logs']
        
        # otherwise return false
        return [False, oscar_response_message]



@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationUpdate(LoginRequiredMixin, SuccessMessageMixin, UpdateView):
    template_name = "wx/station_update.html"
    model = Station

    success_message = "%(name)s was updated successfully"
    form_class = StationForm

    layout = Layout(
        Fieldset('Station Information',
                 Row('latitude', 'longitude'),
                 Row('name', 'alias_name'),
                 Row('code', 'wigos'),
                 Row('begin_date', 'end_date', 'relocation_date'),
                 Row('wmo', 'reporting_status'),
                 Row('is_active', 'is_automatic', 'is_synoptic', 'international_exchange'),
                 Row('synoptic_code', 'synoptic_type'),
                 Row('network', 'wmo_station_type'),
                 Row('profile', 'communication_type'),
                 Row('elevation', 'country'),
                 Row('region', 'watershed'),
                 Row('wmo_region', 'utc_offset_minutes'),
                 Row('wmo_station_plataform', 'data_type'),
                 Row('observer', 'organization'),
                ),
        Fieldset('Local Environment',
                 Row('local_land_use'),
                 Row('soil_type'),
                 Row('site_description'),
                ),
        Fieldset('Instrumentation and Maintenance',
                #  Row(''),
                ),
        Fieldset('Observing Practices',
                #  Row(''),
                ),
        Fieldset('Data Processing',
                 Row('reference_station'),
                ),
        Fieldset('Historical Events',
                #  Row(''),
                ),
        Fieldset('Other Metadata',
                 Row('hydrology_station_type', 'ground_water_province'),
                 Row('existing_gauges', 'flow_direction_at_station'),
                 Row('flow_direction_above_station', 'flow_direction_below_station'),
                 Row('bank_full_stage', 'bridge_level'),
                 Row('temporary_benchmark', 'mean_sea_level'),
                 Row('river_code', 'river_course'),
                 Row('catchment_area_station', 'river_origin'),
                 Row('easting', 'northing'),
                 Row('river_outlet', 'river_length'),
                 Row('z', 'land_surface_elevation'),
                 Row('top_casing_land_surface', 'casing_diameter'),
                 Row('screen_length', 'depth_midpoint'),
                 Row('casing_type', 'datum'),
                 Row('zone')
                 )
        )

       
    # passing context to display menu buttons beneat the title
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['is_update'] = True

        return context


@api_view(['GET'])
@wx_mapped_permission_required
def MonthlyFormLoad(request):
    try:
        start_date = datetime.datetime.strptime(request.GET['date'], '%Y-%m')
        station_id = int(request.GET['station_id'])

    except ValueError as e:
        logger.error(f"Monthly Load form error: {repr(e)}")
        return JsonResponse({}, status=status.HTTP_400_BAD_REQUEST)

    except Exception as e:
        logger.error(f"Monthly Load form error: {repr(e)}")
        return JsonResponse({}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    station = Station.objects.get(id=station_id)

    # First day of next month
    if start_date.month == 12:
        next_month = start_date.replace(year=start_date.year + 1, month=1)
    else:
        next_month = start_date.replace(month=start_date.month + 1)

    response = get_monthly_data(
        station=station,
        start_date=start_date,
        next_month=next_month,
        utc_offset_minutes=station.utc_offset_minutes
    )

    return JsonResponse(response, status=status.HTTP_200_OK, safe=False)



def get_monthly_data(station, start_date, next_month, utc_offset_minutes=0):
    """
    Load monthly capture data using the station's local month.

    Performance note:
    Instead of filtering with:
        datetime + offset >= start_date

    We calculate the station-local month boundaries in Python and pass
    timezone-aware datetimes to PostgreSQL.

    This allows PostgreSQL/TimescaleDB to use datetime indexes and chunk pruning.
    """

    datetime_offset = pytz.FixedOffset(utc_offset_minutes)

    # Convert selected local month boundaries into timezone-aware datetimes.
    #
    # Example for Belize offset -6:
    #   local month start: 2026-05-01 00:00 -06
    #   local next month:  2026-06-01 00:00 -06
    #
    # PostgreSQL can compare these directly against timestamptz datetime.
    local_month_start = datetime_offset.localize(start_date)
    local_next_month = datetime_offset.localize(next_month)

    with psycopg2.connect(settings.SURFACE_CONNECTION_STRING) as conn:
        with conn.cursor() as cursor:
            cursor.execute(
                """
                    WITH monthly_rows AS (
                        SELECT
                            datetime,
                            variable_id,
                            measured,
                            remarks,
                            observer,
                            (datetime AT TIME ZONE 'UTC')
                                + (%(utc_offset_minutes)s * interval '1 minute')
                                AS local_datetime
                        FROM raw_data
                        WHERE station_id = %(station_id)s
                        AND datetime >= %(local_month_start)s
                        AND datetime < %(local_next_month)s
                        AND is_daily = TRUE
                    )
                    SELECT DISTINCT ON (local_datetime::date, variable_id)
                        EXTRACT(DAY FROM local_datetime)::int AS day_of_month,
                        variable_id,
                        measured,
                        remarks,
                        observer
                    FROM monthly_rows
                    ORDER BY local_datetime::date, variable_id, datetime DESC
                """,
                {
                    'station_id': station.id,
                    'utc_offset_minutes': utc_offset_minutes,
                    'local_month_start': local_month_start,
                    'local_next_month': local_next_month,
                }
            )

            data = cursor.fetchall()

    timezoneOffsetStr = str(datetime.timedelta(minutes=utc_offset_minutes))
    days_in_month = calendar.monthrange(start_date.year, start_date.month)[1]

    return data, utc_offset_minutes, timezoneOffsetStr, days_in_month



@api_view(['POST'])
@wx_mapped_permission_required
def MonthlyFormUpdate(request):
    try:
        date_str = request.GET.get('date')          # YYYY-MM
        station_id = request.GET.get('station_id')
        days_dict = request.data.get('table')

        if not date_str or not station_id or not days_dict:
            return JsonResponse(
                {"error": "Missing required fields"},
                status=status.HTTP_400_BAD_REQUEST
            )

        month_start = datetime.datetime.strptime(date_str, '%Y-%m')

        station = get_object_or_404(Station, id=station_id)

        variables = Variable.objects.in_bulk()

        now_utc = datetime.datetime.now(pytz.UTC)

        datetime_offset = pytz.FixedOffset(station.utc_offset_minutes)

        # Monthly form rows are daily observations.
        seconds = 86400

        records_list = []

        days_in_month = calendar.monthrange(month_start.year, month_start.month)[1]

        for day_number, day_data in days_dict.items():
            try:
                day_number = int(day_number)
            except (TypeError, ValueError):
                return JsonResponse(
                    {"error": f"Invalid day value: {day_number}"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if day_number < 1 or day_number > days_in_month:
                return JsonResponse(
                    {"error": f"Day must be between 1 and {days_in_month}. Received: {day_number}"},
                    status=status.HTTP_400_BAD_REQUEST
                )

            data_datetime = month_start.replace(
                day=day_number,
                hour=0,
                minute=0,
                second=0,
                microsecond=0
            )

            data_datetime = datetime_offset.localize(data_datetime)

            # Prevent saving future days.
            if data_datetime > now_utc:
                continue

            if not day_data:
                continue

            remarks = day_data.pop('remarks', None)
            observer = day_data.pop('observer', None)

            # Remove frontend-only fields.
            day_data.pop('day', None)
            day_data.pop('action', None)

            for variable_id, measurement in day_data.items():
                variable = variables.get(int(variable_id))

                if measurement is None:
                    measurement_value = settings.MISSING_VALUE
                    measurement_code = settings.MISSING_VALUE_CODE
                else:
                    if variable and variable.variable_type == 'Numeric':
                        try:
                            measurement_value = float(measurement)
                            measurement_code = measurement
                        except Exception:
                            measurement_value = settings.MISSING_VALUE
                            measurement_code = settings.MISSING_VALUE_CODE
                    else:
                        measurement_value = settings.MISSING_VALUE
                        measurement_code = measurement

                records_list.append((
                    station_id,
                    variable_id,
                    seconds,
                    data_datetime,
                    measurement_value,
                    1,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    True,
                    remarks,
                    observer,
                    measurement_code
                ))

        if not records_list:
            return JsonResponse(
                {
                    "taskId": None,
                    "message": "No measurement records to save."
                },
                status=status.HTTP_200_OK
            )

        task = save_monthly_form.delay(
            records_list,
            date_str,
            station_id,
            True,
            station.utc_offset_minutes
        )

        return JsonResponse({"taskId": task.id}, status=status.HTTP_200_OK)

    except Exception as e:
        logger.error(f"Monthly form update error: {repr(e)}")
        return JsonResponse(
            {"error": "Failed to start monthly update task"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )



@api_view(['POST'])
@wx_mapped_permission_required
def MonthlyFormDelete(request):
    """
    Delete one or multiple monthly capture days in a single request.

    Backward compatible:
        Old: POST .../delete/?station_id=1&date=2026-10&day=5
             body: {"variable_ids": [10, 16]}
        New: POST .../delete/?station_id=1&date=2026-10
             body: {"days": [5, 6, 7], "variable_ids": [10, 16]}

    Uses one database connection and transaction for all selected days.
    Keeps the original date-range predicates for index/chunk pruning.
    """
    from time import perf_counter
    from contextlib import closing

    started = perf_counter()
    date_str = request.GET.get('date')
    station_id = request.GET.get('station_id')
    variable_ids = request.data.get('variable_ids')

    # Accept the original single-day endpoint as well as the new batch payload.
    raw_days = request.data.get('days')
    if raw_days is None:
        raw_day = request.GET.get('day')
        raw_days = [raw_day] if raw_day is not None else None

    if not date_str or not station_id or raw_days is None or variable_ids is None:
        return JsonResponse(
            {'success': False, 'message': 'date, station_id, day/days and variable_ids are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(raw_days, (list, tuple)) or not raw_days:
        return JsonResponse(
            {'success': False, 'message': 'days must be a nonempty list.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(variable_ids, (list, tuple)):
        return JsonResponse(
            {'success': False, 'message': 'variable_ids must be a list.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        month_start = datetime.datetime.strptime(date_str, '%Y-%m')
        station_pk = int(station_id)
        days = sorted({int(value) for value in raw_days})
        selected_variable_ids = sorted({int(value) for value in variable_ids})
    except (ValueError, TypeError):
        return JsonResponse(
            {'success': False, 'message': 'Invalid date, station, day or variable ID.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    days_in_month = calendar.monthrange(month_start.year, month_start.month)[1]
    if any(day < 1 or day > days_in_month for day in days):
        return JsonResponse(
            {'success': False, 'message': f'Days must be between 1 and {days_in_month}.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        station = Station.objects.get(id=station_pk)
    except Station.DoesNotExist:
        return JsonResponse(
            {'success': False, 'message': 'Station not found.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    offset = pytz.FixedOffset(station.utc_offset_minutes)
    day_ranges = []
    for day in days:
        local_day = month_start.replace(day=day)
        day_start = offset.localize(local_day)
        day_ranges.append((day, local_day.date(), day_start,
                           day_start + datetime.timedelta(days=1)))

    delete_sql = '''
        DELETE FROM raw_data
        WHERE station_id = %s
          AND is_daily = TRUE
          AND variable_id = ANY(%s)
          AND datetime >= %s
          AND datetime < %s
    '''

    summary_sql = '''
        INSERT INTO wx_dailysummarytask
            (station_id, date, created_at, updated_at)
        SELECT %s, days.local_date, NOW(), NOW()
        FROM UNNEST(%s::date[]) AS days(local_date)
        ON CONFLICT DO NOTHING
    '''

    deleted_total = 0
    deleted_by_day = {}
    local_dates = []

    try:
        # Close the connection explicitly after commit/rollback.
        with closing(psycopg2.connect(settings.SURFACE_CONNECTION_STRING)) as conn, conn:
            with conn.cursor() as cursor:
                for day, local_date, day_start, day_end in day_ranges:
                    cursor.execute(delete_sql, (
                        station_pk, selected_variable_ids, day_start, day_end,
                    ))
                    count = cursor.rowcount
                    deleted_total += count
                    deleted_by_day[str(local_date)] = count
                    local_dates.append(local_date)

                # One summary-task insertion for the selected dates.
                # As in the original endpoint, selected dates are queued even
                # when no rows matched the DELETE.
                cursor.execute(summary_sql, (station_pk, local_dates))

            # psycopg2's connection context commits, or rolls back on failure.

    except Exception:
        logger.exception('MonthlyFormDelete failed | station=%s | days=%s', station_pk, days)
        return JsonResponse(
            {'success': False, 'message': 'Monthly delete failed.'},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    elapsed = perf_counter() - started
    logger.info(
        'MonthlyFormDelete finished | station=%s | days=%d | deleted=%d | seconds=%.3f',
        station_pk, len(days), deleted_total, elapsed,
    )

    # Preserve existing response fields for the legacy one-day caller.
    single = day_ranges[0] if len(day_ranges) == 1 else None
    return Response({
        'success': True,
        'message': f'Deleted {deleted_total} database row(s).' if deleted_total
                   else 'No matching database rows were deleted.',
        'station_id': station_pk,
        'station_offset_minutes': station.utc_offset_minutes,
        'date': date_str,
        'day': single[0] if single else None,
        'days': days,
        'local_date': str(single[1]) if single else None,
        'day_start': str(single[2]) if single else None,
        'day_end': str(single[3]) if single else None,
        'variable_ids': selected_variable_ids,
        'deleted_rows': deleted_total,
        'deleted_by_day': deleted_by_day,
    }, status=status.HTTP_200_OK)


@api_view(['POST'])
@wx_mapped_permission_required
def monthly_capture_update_empty_col(request):
    """
    Delete cells that were cleared in the monthly capture form.

    The frontend sends data like:

        {
            "2": ["10", "16"],
            "5": ["14"]
        }

    Meaning:
        - On day 2, variables 10 and 16 were cleared.
        - On day 5, variable 14 was cleared.

    IMPORTANT:
    This function deletes by station-local day using a datetime range:

        datetime >= local day start
        datetime <  local next day start

    This is faster than:

        (datetime + offset)::date = local_date

    because PostgreSQL/Timescale can use datetime indexes and chunk pruning.
    """

    from contextlib import closing

    request_date_str = request.GET.get('date')      # Expected format: YYYY-MM
    station_id = request.GET.get('station_id')
    empty_cols_data = request.data.get('empty_cols_data')

    # ---------------------------------------------------------------------
    # 1. Basic request validation
    # ---------------------------------------------------------------------
    if not request_date_str or not station_id or empty_cols_data is None:
        message = "Invalid request. 'date', 'station_id', and 'empty_cols_data' must be provided."
        return JsonResponse(
            {"success": False, "message": message},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not isinstance(empty_cols_data, dict):
        message = "Invalid request. 'empty_cols_data' must be an object keyed by day."
        return JsonResponse(
            {"success": False, "message": message},
            status=status.HTTP_400_BAD_REQUEST
        )

    # ---------------------------------------------------------------------
    # 2. Parse selected month
    # ---------------------------------------------------------------------
    try:
        month_start = datetime.datetime.strptime(request_date_str, '%Y-%m')
    except ValueError:
        message = "Invalid date format. The expected date format is 'YYYY-MM'"
        return JsonResponse(
            {"success": False, "message": message},
            status=status.HTTP_400_BAD_REQUEST
        )

    # ---------------------------------------------------------------------
    # 3. Fetch station so we can build station-local day ranges
    # ---------------------------------------------------------------------
    try:
        station = Station.objects.get(id=station_id)
    except Station.DoesNotExist:
        return JsonResponse(
            {"success": False, "message": "Station not found"},
            status=status.HTTP_400_BAD_REQUEST
        )

    datetime_offset = pytz.FixedOffset(station.utc_offset_minutes)
    days_in_month = calendar.monthrange(month_start.year, month_start.month)[1]

    queries = {
        # Delete cleared variables for a station-local day.
        #
        # This intentionally does NOT use exact datetime equality because
        # old/manual records may not always be stored at the exact same time.
        "delete_raw_data": """
            DELETE FROM raw_data
            WHERE station_id = %s
              AND variable_id = ANY(%s)
              AND datetime >= %s
              AND datetime < %s
              AND is_daily = TRUE
        """,

        # Queue daily summary recalculation for the affected day.
        "create_daily_summary": """
            INSERT INTO wx_dailysummarytask (
                station_id,
                date,
                created_at,
                updated_at
            )
            VALUES (%s, %s, now(), now())
            ON CONFLICT DO NOTHING
        """,

        # Check if StationVariable.last_data_datetime points to a daily row
        # that will be deleted by this operation.
        "get_affected_stationvariables": """
            SELECT sv.variable_id
            FROM wx_stationvariable sv
            WHERE sv.station_id = %s
            AND sv.variable_id = ANY(%s)
            AND sv.last_data_datetime IS NOT NULL
            AND EXISTS (
                SELECT 1
                FROM raw_data rd
                WHERE rd.station_id = sv.station_id
                    AND rd.variable_id = sv.variable_id
                    AND rd.datetime = sv.last_data_datetime
                    AND rd.datetime >= %s
                    AND rd.datetime < %s
                    AND rd.is_daily = TRUE
            )
        """,

        # Repair StationVariable.last_data_* using the latest remaining raw_data row.
        # For each affected StationVariable, use one indexed lookup for the
        # latest remaining observation; also clears fields if none remain.
        "refresh_last_data": """
            WITH latest AS (
                SELECT
                    sv.station_id,
                    sv.variable_id,
                    rd.datetime,
                    rd.measured,
                    rd.code
                FROM wx_stationvariable AS sv
                LEFT JOIN LATERAL (
                    SELECT rd.datetime, rd.measured, rd.code
                    FROM raw_data AS rd
                    WHERE rd.station_id = sv.station_id
                      AND rd.variable_id = sv.variable_id
                    ORDER BY rd.datetime DESC
                    LIMIT 1
                ) AS rd ON TRUE
                WHERE sv.station_id = %s
                  AND sv.variable_id = ANY(%s)
            )
            UPDATE wx_stationvariable AS sv
            SET last_data_datetime = latest.datetime,
                last_data_value = latest.measured,
                last_data_code = latest.code
            FROM latest
            WHERE sv.station_id = latest.station_id
              AND sv.variable_id = latest.variable_id
              AND (
                  sv.last_data_datetime IS DISTINCT FROM latest.datetime
                  OR sv.last_data_value IS DISTINCT FROM latest.measured
                  OR sv.last_data_code IS DISTINCT FROM latest.code
              )
        """
    }

    # Validate every day before starting a transaction. The original code
    # validated inside the transaction, which could commit earlier deletions
    # if a later day had invalid input and returned a 400 response.
    normalized_days = []
    for day_key, variable_id_list in empty_cols_data.items():
        try:
            day = int(day_key)
        except (TypeError, ValueError):
            return JsonResponse(
                {"success": False, "message": f"Invalid day value: {day_key}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if day < 1 or day > days_in_month:
            return JsonResponse(
                {"success": False, "message": f"Day must be between 1 and {days_in_month}. Received: {day}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(variable_id_list, (list, tuple)):
            return JsonResponse(
                {"success": False, "message": f"variable_ids for day {day} must be a list."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not variable_id_list:
            continue

        try:
            variable_id_list = [int(value) for value in variable_id_list]
        except (TypeError, ValueError):
            return JsonResponse(
                {"success": False, "message": f"Invalid variable_ids for day {day}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        local_day = month_start.replace(day=day)
        day_start = datetime_offset.localize(local_day)
        day_end = day_start + datetime.timedelta(days=1)
        normalized_days.append((local_day.date(), variable_id_list, day_start, day_end))

    deleted_total = 0
    deleted_by_day = {}

    try:
        with closing(psycopg2.connect(settings.SURFACE_CONNECTION_STRING)) as conn, conn:
            with conn.cursor() as cursor:
                for local_date, variable_id_list, day_start, day_end in normalized_days:

                    # -----------------------------------------------------
                    # 7. Find affected StationVariable rows before delete
                    # -----------------------------------------------------
                    cursor.execute(
                        queries["get_affected_stationvariables"],
                        [
                            station_id,
                            variable_id_list,
                            day_start,
                            day_end,
                        ]
                    )

                    affected_variable_ids = [row[0] for row in cursor.fetchall()]

                    # -----------------------------------------------------
                    # 8. Delete cleared raw_data rows
                    # -----------------------------------------------------
                    cursor.execute(
                        queries["delete_raw_data"],
                        [
                            station_id,
                            variable_id_list,
                            day_start,
                            day_end,
                        ]
                    )

                    deleted_count = cursor.rowcount

                    deleted_total += deleted_count
                    deleted_by_day[str(local_date)] = deleted_count

                    logger.info(
                        "Monthly empty-col cleanup deleted %s rows | station_id=%s | day_start=%s | day_end=%s | variable_ids=%s",
                        deleted_count,
                        station_id,
                        day_start,
                        day_end,
                        variable_id_list,
                    )

                    # -----------------------------------------------------
                    # 9. Queue daily summary recalculation (only something was deleted)
                    # -----------------------------------------------------
                    if deleted_count > 0:
                        cursor.execute(
                            queries["create_daily_summary"],
                            [station_id, local_date]
                        )

                    # -----------------------------------------------------
                    # 10. Repair StationVariable.last_data_* if needed
                    # -----------------------------------------------------
                    if affected_variable_ids:
                        cursor.execute(
                            queries["refresh_last_data"],
                            [station_id, affected_variable_ids]
                        )

            conn.commit()

    except Exception as e:
        logger.error(
            "monthly_capture_update_empty_col failed | error=%s | station_id=%s | date=%s | empty_cols_data=%s",
            repr(e),
            station_id,
            request_date_str,
            empty_cols_data,
        )

        return JsonResponse(
            {
                "success": False,
                "message": "Monthly empty-column cleanup failed.",
                "error": repr(e),
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

    return Response(
        {
            "success": True,
            "deleted_rows": deleted_total,
            "deleted_by_day": deleted_by_day,
        },
        status=status.HTTP_200_OK
    )




@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationDelete(LoginRequiredMixin, DeleteView):
    model = Station
    fields = ['code', 'name', 'profile']

    def get_success_url(self):
        return reverse('station-metadata')

    def post(self, request, *args, **kwargs):
        """
        Handle station deletion manually.

        If deletion fails because the station is connected to other records,
        stay on the delete page and show a friendly message.

        If deletion succeeds, redirect away immediately because the delete page
        no longer has a valid station to display.
        """

        self.object = self.get_object()

        # Save these before attempting delete.
        # After delete(), the in-memory object's id may become None.
        station_id = self.object.id
        station_name = self.object.name

        try:
            with transaction.atomic():
                self.object.delete()

        except (ProtectedError, IntegrityError):
            # Since delete failed, the station still exists in the DB.
            # Re-fetch it so the template gets a clean object with a valid id.
            station = Station.objects.get(id=station_id)

            context = self.get_context_data(
                object=station,
                station=station,
                delete_error=(
                    f'Cannot delete station "{station_name}" because it is '
                    f'associated with other records in the database.'
                )
            )

            return self.render_to_response(context)

        # Delete succeeded.
        # Do not render this delete page again.
        return redirect('station-metadata')
        


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationFileList(LoginRequiredMixin, ListView):
    model = StationFile

    def get_queryset(self):
        queryset = StationFile.objects.filter(station__id=self.kwargs.get('pk'))
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        station = Station.objects.get(pk=self.kwargs.get('pk'))  # the self.kwargs is different from **kwargs, and gives access to the named url parameters
        
        # context['station'] = station
        context['station'] = station if not station.is_reference else None
        context['is_station_files_page'] = True

        return context


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationFileCreate(LoginRequiredMixin, SuccessMessageMixin, CreateView):
    model = StationFile

    # fields = "__all__"
    fields = ('name', 'file')
    success_message = "%(name)s was created successfully"
    layout = Layout(
        Fieldset('Add file to station',
                 Row('name'),
                 Row('file')
                 )
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        station = Station.objects.get(pk=self.kwargs.get(
            'pk'))  # the self.kwargs is different from **kwargs, and gives access to the named url parameters
        # context['station'] = station

        context['station'] = station if not station.is_reference else None
        context['is_station_files_page'] = True

        return context

    def form_valid(self, form):
        f = form.save(commit=False)
        station = Station.objects.get(pk=self.kwargs.get('pk'))
        f.station = station
        f.save()
        return super(StationFileCreate, self).form_valid(form)

    def get_success_url(self):
        return reverse('stationfiles-list', kwargs={'pk': self.kwargs.get('pk')})


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationFileDelete(LoginRequiredMixin, DeleteView):
    model = StationFile

    success_message = "%(name)s was deleted successfully"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        station = Station.objects.get(pk=self.kwargs.get(
            'pk_station'))  # the self.kwargs is different from **kwargs, and gives access to the named url parameters
        # context['station'] = station
        context['station'] = station if not station.is_reference else None
        
        return context

    def get_success_url(self):
        return reverse('stationfiles-list', kwargs={'pk': self.kwargs.get('pk_station')})


def _editable_station(pk):
    station = get_object_or_404(Station, pk=pk)
    # Preserve the original station-variable page's non-reference-station scope.
    if station.is_reference:
        raise Http404('Reference stations are configured on the reference-station page.')
    return station


def _as_utc_iso(value):
    if value is None:
        return None
    if dj_timezone.is_naive(value):
        value = dj_timezone.make_aware(value, dj_timezone.get_default_timezone())
    return value.astimezone(datetime.timezone.utc).isoformat()


def _has_measurement_metadata(item):
    return (
        item.last_data_datetime is not None or
        item.first_measurement is not None or
        item.last_measurement is not None or
        item.last_value is not None or
        item.last_data_value is not None or
        bool(item.last_data_code)
    )


def _serialize_association(item):
    return {
        'id': item.pk,
        'variable_id': item.variable_id,
        'name': item.variable.name,
        'symbol': item.variable.symbol,
        'height': item.height,
        'last_data_datetime': _as_utc_iso(item.last_data_datetime),
        # Frontend hint only. The DELETE endpoint also checks raw_data.
        'can_unassign': not _has_measurement_metadata(item),
    }


def _serialize_station_associations(station):
    return [
        _serialize_association(item)
        for item in StationVariable.objects.filter(station=station)
        .select_related('variable').order_by('variable__name')
    ]


def _read_json_object(request):
    try:
        data = json.loads(request.body.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        raise ValueError('Invalid JSON body.')
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    return data


def _parse_optional_height(value):
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        raise ValueError('Height must be a non-negative number of metres.')
    try:
        height = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('Height must be a non-negative number of metres.')
    if not math.isfinite(height) or height < 0:
        raise ValueError('Height must be a non-negative number of metres.')
    return height


@method_decorator(wx_mapped_permission_required, name='dispatch')
class StationVariableListView(LoginRequiredMixin, ListView):
    model = StationVariable
    template_name = 'wx/stations/stationvariable_list.html'  # match your template directory
    context_object_name = 'object_list'

    def _station(self):
        if not hasattr(self, '_current_station'):
            self._current_station = _editable_station(self.kwargs['pk'])
        return self._current_station

    def get_queryset(self):
        return StationVariable.objects.filter(
            station=self._station()
        ).select_related('variable').order_by('variable__name')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        station = self._station()
        context['station'] = station
        context['is_station_var_page'] = True
        context['station_variable_page_data'] = {
            'station': {'id': station.pk, 'name': station.name, 'code': station.code},
            'variables': [
                {
                    'id': item.pk,
                    'name': item.name,
                    'symbol': item.symbol,
                    'display_name': f'{item.name} ({item.symbol})' if item.symbol else item.name,
                }
                for item in Variable.objects.all().order_by('name')
            ],
            'assigned': [
                _serialize_association(item) for item in context['object_list']
            ],
        }
        return context


@method_decorator(wx_mapped_permission_required, name='dispatch')
class StationVariableCreateView(LoginRequiredMixin, View):
    """Reuse the old /create/ URL for bulk assignment from the new dialog."""

    def get(self, request, pk):
        _editable_station(pk)
        return redirect('stationvariable-list', pk=pk)

    def post(self, request, pk):
        station = _editable_station(pk)
        try:
            data = _read_json_object(request)
            variable_ids = data.get('variable_ids')
            if (
                not isinstance(variable_ids, list) or not variable_ids or
                any(
                    not isinstance(item, int) or isinstance(item, bool) or item < 0
                    for item in variable_ids
                )
            ):
                raise ValueError('Select one or more valid variable IDs.')
            variable_ids = list(dict.fromkeys(variable_ids))
            height = _parse_optional_height(data.get('height'))
        except ValueError as exc:
            return JsonResponse({'detail': str(exc)}, status=400)

        existing_variable_ids = set(
            Variable.objects.filter(pk__in=variable_ids).values_list('pk', flat=True)
        )
        if existing_variable_ids != set(variable_ids):
            return JsonResponse({'detail': 'One or more selected variables do not exist.'}, status=400)

        added = 0
        skipped = 0
        with transaction.atomic():
            for variable_id in variable_ids:
                # Database uniqueness on (station, variable) also protects
                # against concurrent/repeated submissions.
                _, created = StationVariable.objects.get_or_create(
                    station=station,
                    variable_id=variable_id,
                    defaults={'height': height},
                )
                if created:
                    added += 1
                else:
                    skipped += 1

        return JsonResponse({
            'added_count': added,
            'skipped_count': skipped,
            'assigned': _serialize_station_associations(station),
        })


@method_decorator(wx_mapped_permission_required, name='dispatch')
class StationVariableHeightUpdateView(LoginRequiredMixin, View):
    """Edit only the optional sensor height; ingestion metadata is read-only."""

    def post(self, request, pk_station, pk):
        station = _editable_station(pk_station)
        item = get_object_or_404(
            StationVariable.objects.select_related('variable'),
            pk=pk,
            station=station,
        )
        try:
            data = _read_json_object(request)
            if 'height' not in data:
                raise ValueError('The height field is required (use null to clear it).')
            item.height = _parse_optional_height(data['height'])
        except ValueError as exc:
            return JsonResponse({'detail': str(exc)}, status=400)

        item.save(update_fields=['height'])

        return JsonResponse({'updated': _serialize_association(item)})


@method_decorator(wx_mapped_permission_required, name='dispatch')
class StationVariableDeleteView(LoginRequiredMixin, View):
    """Reuse the original delete URL as a guarded POST-only unassignment API."""

    def get(self, request, pk_station, pk):
        _editable_station(pk_station)
        return redirect('stationvariable-list', pk=pk_station)

    def post(self, request, pk_station, pk):
        station = _editable_station(pk_station)
        with transaction.atomic():
            item = get_object_or_404(
                StationVariable.objects.select_for_update(),
                pk=pk,
                station=station,
            )
            if _has_measurement_metadata(item):
                return JsonResponse({
                    'detail': 'This variable has measurement metadata and cannot be unassigned.'
                }, status=409)

            # An empty last_data_datetime is not proof that no observations
            # exist. Check the actual raw_data table before removing the link.
            # If the query is unavailable or fails, reject unassignment.
            try:
                with connection.cursor() as cursor:
                    cursor.execute(
                        '''SELECT EXISTS (
                            SELECT 1 FROM raw_data
                            WHERE station_id = %s AND variable_id = %s
                        )''',
                        [station.pk, item.variable_id],
                    )
                    has_observations = bool(cursor.fetchone()[0])
            except DatabaseError:
                logger.exception('Could not verify raw-data history for association %s', item.pk)
                return JsonResponse({
                    'detail': 'Historical observations could not be verified. Unassignment was blocked.'
                }, status=503)

            if has_observations:
                return JsonResponse({
                    'detail': 'Historical observations exist. This variable cannot be unassigned.'
                }, status=409)

            item.delete()
        return JsonResponse({'detail': 'Station-variable association removed.'})



def station_report_data(request):
    # Keep limits server-side: changing the Vue date picker cannot bypass them.
    # Local imports avoid changing other SURFACE views/modules.
    from datetime import datetime as report_datetime, timedelta as report_timedelta

    station_id = request.GET.get('station')
    initial_datetime = request.GET.get('initial_datetime')
    final_datetime = request.GET.get('final_datetime')
    source = request.GET.get('source')
    report_start_date = request.GET.get('report_start_date')
    report_end_date = request.GET.get('report_end_date')

    if not all((station_id, initial_datetime, final_datetime, source)):
        return JsonResponse({'message': 'Missing Station Report parameters.'}, status=400)

    try:
        station_pk = int(station_id)
        source_index = int(source)
    except (TypeError, ValueError):
        return JsonResponse({'message': 'Invalid station or source.'}, status=400)

    source_names = {
        0: 'raw_data', 1: 'hourly_summary', 2: 'daily_summary',
        3: 'monthly_summary', 4: 'yearly_summary',
    }
    if source_index not in source_names:
        return JsonResponse({'message': 'Invalid report source.'}, status=400)

    date_formats = (('%Y-%m-%d',) if source_index >= 2 else
                    ('%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%dT%H:%MZ'))

    def parse_request_date(value):
        for fmt in date_formats:
            try:
                return report_datetime.strptime(value, fmt)
            except (TypeError, ValueError):
                pass
        raise ValueError('Invalid report date format.')

    try:
        start = parse_request_date(initial_datetime)
        end = parse_request_date(final_datetime)
    except ValueError:
        return JsonResponse({'message': 'Invalid report start/end date format.'}, status=400)
    if end < start:
        return JsonResponse({'message': 'End date cannot precede start date.'}, status=400)

    if source_index == 0:
        # Resolve the actual station type from the database; never trust
        # client-supplied Automatic/Synoptic classification for enforcement.
        station_info = Station.objects.filter(pk=station_pk).values(
            'is_automatic', 'is_synoptic'
        ).first()
        if station_info is None:
            return JsonResponse({'message': 'Station not found.'}, status=404)

        if station_info['is_automatic']:
            max_days = 15
            station_kind = 'Automatic'
        elif station_info['is_synoptic']:
            max_days = 32
            station_kind = 'Manual Synoptic'
        else:
            max_days = 366
            station_kind = 'Manual Non-synoptic'

        if not station_info['is_automatic'] and not station_info['is_synoptic']:
            # Manual non-synoptic readings are daily reporting DATE markers.
            # The SQL datetime window was shifted to UTC by the station offset.
            # Use the original inclusive reporting dates to enforce 366 days.
            if not report_start_date or not report_end_date:
                return JsonResponse({
                    'message': 'Reporting start and end dates are required for non-synoptic Raw Data.'
                }, status=400)
            try:
                logical_start = report_datetime.strptime(report_start_date, '%Y-%m-%d')
                logical_end = report_datetime.strptime(report_end_date, '%Y-%m-%d')
            except (TypeError, ValueError):
                return JsonResponse({'message': 'Invalid Raw Data reporting dates.'}, status=400)
            inclusive_days = (logical_end - logical_start).days + 1
            if not 1 <= inclusive_days <= max_days:
                return JsonResponse({
                    'message': 'Raw Data for {} stations supports at most {} reporting dates (inclusive).'.format(
                        station_kind, max_days)
                }, status=400)
            # A second bound prevents an altered client from requesting a much
            # larger SQL range than the stated local-date range.
            if end - start > report_timedelta(days=max_days + 1):
                return JsonResponse({'message': 'Raw Data query window exceeds the reporting-date limit.'}, status=400)
        elif end - start > report_timedelta(days=max_days):
            return JsonResponse({
                'message': 'Raw Data for {} stations supports at most {} days.'.format(station_kind, max_days)
            }, status=400)
    elif source_index == 1 and end - start > report_timedelta(days=33):
        return JsonResponse({'message': 'Hourly Summary supports at most 33 days.'}, status=400)
    elif source_index == 2 and (end - start).days + 1 > 366:
        return JsonResponse({'message': 'Daily Summary supports at most 366 reporting dates (inclusive).'}, status=400)
    # Monthly and Yearly Summary have no date-span restriction; the helper
    # applies a 100,000-point cap using SQL LIMIT 100001.

    dataset = get_raw_data(
        'station', station_pk, None, initial_datetime, final_datetime,
        source_names[source_index], max_points=100000 if source_index in (3, 4) else None,
    )
    if dataset['messages']:
        return JsonResponse({'message': '; '.join(dataset['messages'])}, status=400)

    charts = {}
    for element_name, element_data in dataset['results'].items():
        chart = {
            'chart': {
                'type': 'pie',
                'zoomType': 'xy'
            },
            'title': {'text': element_name},
            'xAxis': {
                'type': 'datetime',
                'dateTimeLabelFormats': {
                    'month': '%e. %b',
                    'year': '%b'
                },
                'title': {'text': 'Date'}
            },
            'yAxis': [],
            'exporting': {'showTable': True},
            'series': []
        }

        opposite = False
        y_axis_unit_dict = {}
        for variable_name, variable_data in element_data.items():
            current_unit = variable_data['unit']
            if current_unit not in y_axis_unit_dict.keys():
                chart['yAxis'].append({
                    'labels': {'format': '{value} ' + variable_data['unit']},
                    'title': {'text': None},
                    'opposite': opposite
                })
                y_axis_unit_dict[current_unit] = len(chart['yAxis']) - 1
                opposite = not opposite

            current_y_axis_index = y_axis_unit_dict[current_unit]
            data = []
            for record in variable_data['data']:
                if int(source) == 0:
                    # Raw data: NO aggregation selector and NO changes to QC.
                    data.append({
                        'x': record['date'],
                        'y': record['value'],
                        'quality_flag': record['quality_flag'],
                        'flag_color': record['flag_color']
                    })
                else:
                    # Highcharts supports a 'custom' field on points. It
                    # carries all four precomputed values for browser-only
                    # aggregation changes; 'y' remains the configured default.
                    data.append({
                        'x': record['date'],
                        'y': record['value'],
                        'custom': {
                            'aggregationValues': record.get('aggregation_values', {})
                        }
                    })
                    if int(source) == 3:
                        chart['xAxis'] = {
                            'type': 'datetime',
                            'labels': {'format': '{value:%Y-%b}'},
                            'title': {'text': 'Y'}
                        }
                    elif int(source) == 4:
                        chart['xAxis'] = {
                            'type': 'datetime',
                            'labels': {'format': '{value:%Y-%b}'},
                            'title': {'text': 'Reference'}
                        }

            series = {
                'name': variable_name,
                'color': variable_data['color'],
                'type': variable_data['default_representation'],
                'unit': variable_data['unit'],
                'data': data,
                'yAxis': current_y_axis_index
            }
            if int(source) != 0:
                # Supported Highcharts series metadata. Preserved during
                # chart creation and available to the Vue tab selector.
                series['custom'] = {
                    'defaultAggregation': variable_data['default_aggregation']
                }
            chart['series'].append(series)
            # Preserve the legacy chart type assignment.
            chart['chart']['type'] = variable_data['default_representation'],

        charts[slugify(element_name)] = chart

    return JsonResponse(charts)



def variable_report_data(request):
    variable_ids_list = request.GET.get('variable_ids')
    station_ids_list = request.GET.get('station_ids')
    initial_datetime = request.GET.get('initial_datetime')
    final_datetime = request.GET.get('final_datetime')
    source = request.GET.get('source')
    # Logical reporting dates allow exact limits for non-synoptic Manual Raw
    # Data even though the SQL UTC boundaries include per-station offsets.
    report_start_date = request.GET.get('report_start_date')
    report_end_date = request.GET.get('report_end_date')

    if not all((variable_ids_list, station_ids_list, initial_datetime, final_datetime, source)):
        return JsonResponse({'message': 'Missing Variable Report parameters.'}, status=400)

    try:
        variable_ids = tuple(json.loads(variable_ids_list))
        station_ids = tuple(json.loads(station_ids_list))
        source_index = int(source)
    except (ValueError, TypeError):
        return JsonResponse({'message': 'Invalid Variable Report parameters.'}, status=400)

    source_names = {
        0: 'raw_data',
        1: 'hourly_summary',
        2: 'daily_summary',
        3: 'monthly_summary',
        4: 'yearly_summary',
    }
    if source_index not in source_names:
        return JsonResponse({'message': 'Invalid report source.'}, status=400)

    dataset = get_station_raw_data(
        'variable', variable_ids, None,
        initial_datetime, final_datetime,
        station_ids, source_names[source_index],
        report_start_date=report_start_date,
        report_end_date=report_end_date,
    )
    if dataset['messages']:
        return JsonResponse({'message': '; '.join(dataset['messages'])}, status=400)

    charts = {}
    for variable_name, station_series in dataset['results'].items():
        chart = {
            'chart': {'type': 'line', 'zoomType': 'xy'},
            'title': {'text': variable_name},
            'xAxis': {
                'type': 'datetime',
                'dateTimeLabelFormats': {'month': '%e. %b', 'year': '%b'},
                'title': {'text': 'Date'},
            },
            'yAxis': [],
            'exporting': {'showTable': True},
            'series': [],
        }
        y_axes = {}
        opposite = False
        for station_name, variable_data in station_series.items():
            unit = variable_data['unit']
            if unit not in y_axes:
                chart['yAxis'].append({
                    'labels': {'format': '{value} ' + unit},
                    'title': {'text': None},
                    'opposite': opposite,
                })
                y_axes[unit] = len(chart['yAxis']) - 1
                opposite = not opposite

            data = []
            for record in variable_data['data']:
                point = {'x': record['date'], 'y': record['value']}
                if source_index == 0:
                    # Raw Data: preserve exact QC labels and backend flag colors.
                    point['quality_flag'] = record['quality_flag']
                    point['flag_color'] = record['flag_color']
                else:
                    # The server keeps the sampling-operation-selected Y as
                    # the default, but exposes four alternatives with no
                    # follow-up database requests.
                    point['custom'] = {
                        'aggregationValues': record['aggregation_values'],
                    }
                data.append(point)

            series = {
                'name': station_name,
                'color': '#' + ''.join(random.choice('0123456789ABCDEF') for _ in range(6)),
                'type': variable_data['default_representation'],
                'unit': unit,
                'data': data,
                'yAxis': y_axes[unit],
                # Station ID disambiguates per-station UTC offsets when a
                # single variable tab compares several manual stations.
                'custom': {'stationId': variable_data['station_id']},
            }
            if source_index != 0:
                series['custom']['defaultAggregation'] = variable_data['default_aggregation']
            chart['series'].append(series)
            # The old view accidentally assigned a one-item tuple here;
            # Highcharts expects the chart type to be a plain string.
            chart['chart']['type'] = variable_data['default_representation']

        if source_index in (3, 4):
            chart['xAxis'] = {
                'type': 'datetime',
                'labels': {'format': '{value:%Y-%b}'},
                'title': {'text': 'Reference' if source_index == 4 else 'Y'},
            }

        charts[slugify(variable_name)] = chart

    return JsonResponse(charts)



class StationReportView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/products/station_report.html"

    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_id'] = self.request.GET.get('station_id', 'null')

        station_list = Station.objects.exclude(is_reference=True)
        
        context['station_list'] = station_list

        quality_flag_query = QualityFlag.objects.all()
        quality_flag_colors = {}
        for quality_flag in quality_flag_query:
            quality_flag_colors[quality_flag.name.replace(' ', '_')] = quality_flag.color
        context['quality_flag_colors'] = quality_flag_colors

        selected_station = station_list.first()
        if selected_station is not None:
            selected_station_id = selected_station.id
            station_variable_list = StationVariable.objects.filter(station__id=selected_station_id)
        else:
            station_variable_list = []

        context['station_variable_list'] = station_variable_list

        return context



class VariableReportView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/products/variable_report.html"
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        quality_flag_query = QualityFlag.objects.all()
        quality_flag_colors = {}
        for quality_flag in quality_flag_query:
            quality_flag_colors[quality_flag.name.replace(' ', '_')] = quality_flag.color

        context['quality_flag_colors'] = quality_flag_colors
        context['variable_list'] = Variable.objects.all()
        context['station_list'] = Station.objects.exclude(is_reference=True)

        return context




class ProductCompareView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/products/compare.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_list'] = Station.objects.select_related('profile').exclude(is_reference=True)
        context['variable_list'] = Variable.objects.select_related('unit').all()

        context['station_profile_list'] = StationProfile.objects.all()
        context['station_watershed_list'] = Watershed.objects.all()
        context['station_admin_region_list'] = AdministrativeRegion.objects.all()
        return context

    def get(self, request, *args, **kwargs):
        # Reuse the EXISTING route and WxPermissionRequiredMixin authorization.
        # Normal GET requests continue rendering exactly the same template.
        if request.GET.get('series_data') == '1':
            return self.get_compare_series_data(request)
        return super().get(request, *args, **kwargs)

    def get_compare_series_data(self, request):
        """Return a single station/variable series with effective QC and all
        four stored summary values, without changing existing DRF endpoints.

        This endpoint is reached through the same ProductCompareView URL and
        permission gate as the page. The SQL below uses parameterized values
        and a fixed whitelist of table names/columns.
        """
        from datetime import datetime
        from django.db import connection
        from django.http import JsonResponse

        source_names = {
            'rawdata': ('raw_data', 'datetime'),
            'hourlysummaries': ('hourly_summary', 'datetime'),
            'dailysummaries': ('daily_summary', 'day'),
            'monthlysummaries': ('monthly_summary', 'date'),
            'yearlysummaries': ('yearly_summary', 'date'),
        }
        source = request.GET.get('source')
        if source not in source_names:
            return JsonResponse({'message': 'Unsupported Data Source.'}, status=400)

        try:
            station_id = int(request.GET.get('station_id', ''))
            variable_id = int(request.GET.get('variable_id', ''))
        except (ValueError, TypeError):
            return JsonResponse({'message': 'Invalid station or variable ID.'}, status=400)
        if station_id <= 0 or variable_id < 0:
            # SURFACE uses variable ID 0 for precipitation, so it IS valid.
            return JsonResponse({'message': 'Invalid station or variable ID.'}, status=400)

        station = Station.objects.filter(pk=station_id).exclude(is_reference=True).values(
            'is_automatic', 'is_synoptic', 'utc_offset_minutes'
        ).first()
        variable = Variable.objects.filter(pk=variable_id).values('sampling_operation_id').first()
        if station is None or variable is None:
            return JsonResponse({'message': 'Station or variable not found.'}, status=404)

        is_raw = source == 'rawdata'
        start_text = request.GET.get('start')
        end_text = request.GET.get('end')
        date_formats = ('%Y-%m-%dT%H:%M:%SZ',) if source in ('rawdata', 'hourlysummaries') else ('%Y-%m-%d',)

        def parse_date(text):
            for date_format in date_formats:
                try:
                    return datetime.strptime(text, date_format)
                except (TypeError, ValueError):
                    continue
            raise ValueError('Invalid date format')

        try:
            start = parse_date(start_text)
            end = parse_date(end_text)
        except ValueError:
            return JsonResponse({'message': 'Invalid reporting period or date format.'}, status=400)
        if end < start:
            return JsonResponse({'message': 'End date cannot precede start date.'}, status=400)

        # Only manual NON-synoptic Raw Data uses an exclusive upper bound.
        # This is essential for correctly including its final reporting date.
        is_daily_manual_raw = is_raw and not station['is_automatic'] and not station['is_synoptic']
        end_exclusive_requested = request.GET.get('end_exclusive') == '1'
        if end_exclusive_requested != is_daily_manual_raw:
            return JsonResponse({
                'message': 'Invalid date-boundary mode for the selected station and Data Source.'
            }, status=400)
        end_operator = '<' if is_daily_manual_raw else '<='

        table_name, date_column = source_names[source]
        # Both identifiers come from the whitelist; never interpolate user text.
        if is_raw:
            query = '''
                SELECT EXTRACT(EPOCH FROM a.datetime) * 1000,
                       CASE WHEN a.is_validated IS TRUE THEN a.consisted ELSE a.measured END,
                       q.name, q.color
                FROM raw_data a
                JOIN wx_stationvariable sv
                  ON sv.station_id = a.station_id AND sv.variable_id = a.variable_id
                LEFT JOIN wx_qualityflag q
                  ON q.id = CASE WHEN a.is_validated IS TRUE
                                 THEN a.validated_flag ELSE a.quality_flag END
                WHERE a.station_id = %s AND a.variable_id = %s
                  AND a.datetime >= %s AND a.datetime ''' + end_operator + ''' %s
                ORDER BY a.datetime
            '''
        else:
            query = '''
                SELECT EXTRACT(EPOCH FROM a.{date_col}) * 1000,
                       a.min_value, a.max_value, a.avg_value, a.sum_value
                FROM {table} a
                JOIN wx_stationvariable sv
                  ON sv.station_id = a.station_id AND sv.variable_id = a.variable_id
                WHERE a.station_id = %s AND a.variable_id = %s
                  AND a.{date_col} >= %s AND a.{date_col} <= %s
                ORDER BY a.{date_col}
            '''.format(table=table_name, date_col=date_column)

        with connection.cursor() as cursor:
            cursor.execute(query, [station_id, variable_id, start_text, end_text])
            rows = cursor.fetchall()

        def numeric(value):
            return round(float(value), 2) if value is not None else None

        default_aggregation = {
            3: 'min', 4: 'max', 6: 'sum', 7: 'sum'
        }.get(variable['sampling_operation_id'], 'avg')
        records = []
        for row in rows:
            point = {'date': float(row[0])}
            if is_raw:
                # Sampling operation is NOT consulted for Raw Data.
                point['value'] = numeric(row[1])
                point['quality_flag'] = row[2]
                point['flag_color'] = row[3]
            else:
                # Null aggregation fields stay null (not zero).
                aggregations = {
                    'min': numeric(row[1]), 'max': numeric(row[2]),
                    'avg': numeric(row[3]), 'sum': numeric(row[4]),
                }
                point['value'] = aggregations[default_aggregation]
                point['aggregation_values'] = aggregations
            records.append(point)

        return JsonResponse({
            'source': source,
            'station_id': station_id,
            'variable_id': variable_id,
            'default_aggregation': None if is_raw else default_aggregation,
            'records': records,
        })



class ReferenceStationView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/quality_control/reference_station.html'


# helpers for referencestation
def parse_optional_float(value):
    """
    Convert a value to float.

    Empty values become None.
    Invalid values raise ValueError.
    """

    if value in ['', None, '---']:
        return None

    return float(value)

def parse_optional_int(value):
    """
    Convert a value to int.

    Empty values become None.
    Invalid values raise ValueError.
    """

    if value in ['', None, '---']:
        return None

    return int(value)


@require_http_methods(["GET"])
@wx_mapped_permission_required
def load_reference_stations(request):
    """
    Load all stations marked as reference stations.

    Also includes the variable IDs associated with each station through
    StationVariable.
    """

    reference_stations = list(
        Station.objects.filter(
            is_reference=True
        ).order_by('name')
    )

    station_ids = [station.id for station in reference_stations]

    station_variable_rows = StationVariable.objects.filter(
        station_id__in=station_ids
    ).values(
        'station_id',
        'variable_id'
    )

    station_variables_map = {}

    for row in station_variable_rows:
        station_id = row['station_id']
        variable_id = row['variable_id']

        if station_id not in station_variables_map:
            station_variables_map[station_id] = []

        station_variables_map[station_id].append(variable_id)

    data = []

    for station in reference_stations:
        data.append({
            'id': station.id,
            'code': station.code,
            'name': station.name,
            'latitude': station.latitude,
            'longitude': station.longitude,
            'variable_ids': station_variables_map.get(station.id, []),
        })

    return JsonResponse({
        'reference_stations': data
    })


@require_http_methods(["POST"])
@wx_mapped_permission_required
@transaction.atomic
def create_reference_station(request):
    """
    Create a new reference station.

    Required fields:
    - code
    - name
    - latitude
    - longitude

    Optional:
    - is_active
    - variable_ids

    We set:
    - is_reference=True
    - utc_offset_minutes=settings.TIMEZONE_OFFSET
    """

    data = json.loads(request.body.decode('utf-8'))

    code = data.get('code')
    name = data.get('name')
    latitude = data.get('latitude')
    longitude = data.get('longitude')
    is_active = False # set to False because the station is only for referencing
    variable_ids = data.get('variable_ids', [])

    if not code:
        return JsonResponse({
            'message': 'Code is required.'
        }, status=400)

    if not name:
        return JsonResponse({
            'message': 'Name is required.'
        }, status=400)

    if latitude in ['', None]:
        return JsonResponse({
            'message': 'Latitude is required.'
        }, status=400)

    if longitude in ['', None]:
        return JsonResponse({
            'message': 'Longitude is required.'
        }, status=400)

    try:
        latitude = float(latitude)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Latitude must be a valid number.'
        }, status=400)

    try:
        longitude = float(longitude)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Longitude must be a valid number.'
        }, status=400)

    if latitude < -90 or latitude > 90:
        return JsonResponse({
            'message': 'Latitude must be between -90 and 90.'
        }, status=400)

    if longitude < -180 or longitude > 180:
        return JsonResponse({
            'message': 'Longitude must be between -180 and 180.'
        }, status=400)

    if not isinstance(variable_ids, list):
        return JsonResponse({
            'message': 'Variables must be provided as a list.'
        }, status=400)

    try:
        variable_ids = [int(variable_id) for variable_id in variable_ids]
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Invalid variable selection.'
        }, status=400)

    valid_variable_ids = list(
        Variable.objects.filter(
            id__in=variable_ids
        ).values_list(
            'id',
            flat=True
        )
    )

    try:
        station = Station.objects.create(
            code=code,
            name=name,
            latitude=latitude,
            longitude=longitude,
            is_active=is_active,
            is_reference=True,
            utc_offset_minutes=settings.TIMEZONE_OFFSET,
        )

    except IntegrityError:
        return JsonResponse({
            'message': f'A station with code "{code}" already exists.'
        }, status=400)

    for variable_id in valid_variable_ids:
        StationVariable.objects.get_or_create(
            station=station,
            variable_id=variable_id
        )

    return JsonResponse({
        'message': 'Reference station created successfully.',
        'station': {
            'id': station.id,
            'code': station.code,
            'name': station.name,
            'latitude': station.latitude,
            'longitude': station.longitude,
            'is_active': station.is_active,
            'variable_ids': valid_variable_ids,
        }
    })


@require_http_methods(["PUT"])
@wx_mapped_permission_required
@transaction.atomic
def modify_reference_station(request, id):
    """
    Modify an existing reference station.

    This updates the simple station fields and syncs the selected variables
    through StationVariable.
    """

    station = get_object_or_404(
        Station,
        id=id,
        is_reference=True
    )

    data = json.loads(request.body.decode('utf-8'))

    code = data.get('code')
    name = data.get('name')
    latitude = data.get('latitude')
    longitude = data.get('longitude')
    is_active = False # set to False because the station is only for referencing
    variable_ids = data.get('variable_ids', [])

    if not code:
        return JsonResponse({
            'message': 'Code is required.'
        }, status=400)

    if not name:
        return JsonResponse({
            'message': 'Name is required.'
        }, status=400)

    if latitude in ['', None]:
        return JsonResponse({
            'message': 'Latitude is required.'
        }, status=400)

    if longitude in ['', None]:
        return JsonResponse({
            'message': 'Longitude is required.'
        }, status=400)

    try:
        latitude = float(latitude)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Latitude must be a valid number.'
        }, status=400)

    try:
        longitude = float(longitude)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Longitude must be a valid number.'
        }, status=400)

    if latitude < -90 or latitude > 90:
        return JsonResponse({
            'message': 'Latitude must be between -90 and 90.'
        }, status=400)

    if longitude < -180 or longitude > 180:
        return JsonResponse({
            'message': 'Longitude must be between -180 and 180.'
        }, status=400)

    if not isinstance(variable_ids, list):
        return JsonResponse({
            'message': 'Variables must be provided as a list.'
        }, status=400)

    try:
        variable_ids = [int(variable_id) for variable_id in variable_ids]
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Invalid variable selection.'
        }, status=400)

    valid_variable_ids = list(
        Variable.objects.filter(
            id__in=variable_ids
        ).values_list(
            'id',
            flat=True
        )
    )

    station.code = code
    station.name = name
    station.latitude = latitude
    station.longitude = longitude
    station.is_active = is_active
    station.is_reference = True

    try:
        station.save()

    except IntegrityError:
        return JsonResponse({
            'message': f'A station with code "{code}" already exists.'
        }, status=400)

    # Find variables that are currently associated with this station.
    existing_variable_ids = set(
        StationVariable.objects.filter(
            station=station
        ).values_list(
            'variable_id',
            flat=True
        )
    )

    # Convert the newly selected variables to a set.
    new_variable_ids = set(valid_variable_ids)

    # Variables that were removed by the user.
    removed_variable_ids = existing_variable_ids - new_variable_ids

    # If variables were removed, also remove their threshold records.
    if removed_variable_ids:
        QcRangeThreshold.objects.filter(
            station=station,
            variable_id__in=removed_variable_ids
        ).delete()

        QcStepThreshold.objects.filter(
            station=station,
            variable_id__in=removed_variable_ids
        ).delete()

        QcPersistThreshold.objects.filter(
            station=station,
            variable_id__in=removed_variable_ids
        ).delete()

    # Remove StationVariable rows that are no longer selected.
    StationVariable.objects.filter(
        station=station
    ).exclude(
        variable_id__in=valid_variable_ids
    ).delete()

    # Add newly selected variables.
    for variable_id in valid_variable_ids:
        StationVariable.objects.get_or_create(
            station=station,
            variable_id=variable_id
        )

    return JsonResponse({
        'message': 'Reference station updated successfully.',
        'station': {
            'id': station.id,
            'code': station.code,
            'name': station.name,
            'latitude': station.latitude,
            'longitude': station.longitude,
            'is_active': station.is_active,
            'variable_ids': valid_variable_ids,
        }
    })


@require_http_methods(["DELETE"])
@wx_mapped_permission_required
@transaction.atomic
def delete_reference_station(request, id):
    """
    Delete a reference station.

    If the reference station is connected to other database records,
    return a friendly error instead of showing an IntegrityError page.
    """

    station = get_object_or_404(
        Station,
        id=id,
        is_reference=True
    )

    station_name = station.name

    try:
        station.delete()

    except (ProtectedError, IntegrityError):
        return JsonResponse({
            'message': (
                f'Cannot delete reference station "{station_name}" because it is '
                f'associated with other records in the database.'
            )
        }, status=400)

    return JsonResponse({
        'message': f'Reference station "{station_name}" deleted successfully.'
    })


@require_http_methods(["GET"])
@wx_mapped_permission_required
def load_reference_station_variables(request):
    """
    Load variables that can be associated with a reference station.
    """

    variables = Variable.objects.all().order_by('name')

    data = []

    for variable in variables:
        data.append({
            'id': variable.id,
            'name': variable.name,
            'symbol': variable.symbol,
            'display_name': f'{variable.name} ({variable.symbol})' if variable.symbol else variable.name,
        })

    return JsonResponse({
        'variables': data
    })


@require_http_methods(["GET"])
@wx_mapped_permission_required
def load_reference_station_thresholds(request, id):
    """
    Load Range, Step, and Persist thresholds for a reference station.

    Range thresholds are monthly.
    Step thresholds are one row per variable.
    Persist thresholds are one row per variable.

    Only variables associated with the reference station through
    StationVariable are returned.
    """

    station = get_object_or_404(
        Station,
        id=id,
        is_reference=True
    )

    months = get_months()

    station_variables = StationVariable.objects.filter(
        station=station
    ).select_related(
        'variable'
    ).order_by(
        'variable__name'
    )

    variables = []

    for station_variable in station_variables:
        variable = station_variable.variable

        variables.append({
            'id': variable.id,
            'name': variable.name,
            'symbol': variable.symbol,
            'display_name': f'{variable.name} ({variable.symbol})' if variable.symbol else variable.name,
        })

    variable_ids = [variable['id'] for variable in variables]

    range_thresholds = QcRangeThreshold.objects.filter(
        station=station,
        variable_id__in=variable_ids
    )

    step_thresholds = QcStepThreshold.objects.filter(
        station=station,
        variable_id__in=variable_ids
    )

    persist_thresholds = QcPersistThreshold.objects.filter(
        station=station,
        variable_id__in=variable_ids
    )

    range_threshold_map = {}

    for threshold in range_thresholds:
        range_threshold_map[
            (threshold.variable_id, threshold.month)
        ] = threshold

    step_threshold_map = {}

    for threshold in step_thresholds:
        step_threshold_map[threshold.variable_id] = threshold

    persist_threshold_map = {}

    for threshold in persist_thresholds:
        persist_threshold_map[threshold.variable_id] = threshold

    range_data = []
    step_data = []
    persist_data = []

    for variable in variables:
        variable_id = variable['id']

        # Range is monthly.
        for month_id in sorted(months.keys()):
            month_name = months[month_id]

            threshold = range_threshold_map.get(
                (variable_id, month_id)
            )

            range_data.append({
                'variable_id': variable_id,
                'variable_name': variable['name'],
                'variable_symbol': variable['symbol'],
                'month': month_id,
                'month_name': month_name,
                'range_min': threshold.range_min if threshold else None,
                'range_max': threshold.range_max if threshold else None,
            })

        # Step is one row per variable.
        step_threshold = step_threshold_map.get(variable_id)

        step_data.append({
            'variable_id': variable_id,
            'variable_name': variable['name'],
            'variable_symbol': variable['symbol'],
            'step_min': step_threshold.step_min if step_threshold else None,
            'step_max': step_threshold.step_max if step_threshold else None,
        })

        # Persist is one row per variable.
        persist_threshold = persist_threshold_map.get(variable_id)

        persist_data.append({
            'variable_id': variable_id,
            'variable_name': variable['name'],
            'variable_symbol': variable['symbol'],
            'minimum_variance': persist_threshold.minimum_variance if persist_threshold else None,
            'window': persist_threshold.window if persist_threshold else None,
        })

    response = {
        'station': {
            'id': station.id,
            'code': station.code,
            'name': station.name,
            'label': f'{station.name} - {station.code}',
        },
        'variables': variables,
        'months': [
            {
                'id': month_id,
                'name': months[month_id],
            }
            for month_id in sorted(months.keys())
        ],
        'thresholds': {
            'range': range_data,
            'step': step_data,
            'persist': persist_data,
        }
    }

    return JsonResponse(response, status=200)


@require_http_methods(["POST"])
@wx_mapped_permission_required
@transaction.atomic
def save_reference_station_thresholds(request, id):
    """
    Save Range, Step, and Persist thresholds for a reference station.

    All threshold values are required when creating or updating a record.

    If both values for a threshold are blank, the existing record is deleted.
    If only one value is blank, a validation error is returned.

    All submitted thresholds are validated before database changes begin.
    """

    station = get_object_or_404(
        Station,
        id=id,
        is_reference=True
    )

    try:
        data = json.loads(request.body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JsonResponse({
            'message': 'Invalid JSON body.'
        }, status=400)

    if not isinstance(data, dict):
        return JsonResponse({
            'message': 'The JSON body must be an object.'
        }, status=400)

    range_rows = data.get('range', [])
    step_rows = data.get('step', [])
    persist_rows = data.get('persist', [])

    if not isinstance(range_rows, list):
        return JsonResponse({
            'message': 'Range thresholds must be provided as a list.'
        }, status=400)

    if not isinstance(step_rows, list):
        return JsonResponse({
            'message': 'Step thresholds must be provided as a list.'
        }, status=400)

    if not isinstance(persist_rows, list):
        return JsonResponse({
            'message': 'Persist thresholds must be provided as a list.'
        }, status=400)

    allowed_variable_ids = set(
        StationVariable.objects.filter(
            station=station
        ).values_list('variable_id', flat=True)
    )

    valid_month_ids = set(get_months().keys())

    validated_range = []
    validated_step = []
    validated_persist = []

    # ---------------------------------
    # Validate Range thresholds
    # ---------------------------------
    for row in range_rows:
        if not isinstance(row, dict):
            return JsonResponse({
                'message': 'Invalid Range threshold record.'
            }, status=400)

        try:
            variable_id = int(row.get('variable_id'))
            month_id = int(row.get('month'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Invalid Range threshold variable or month.'
            }, status=400)

        if variable_id not in allowed_variable_ids:
            return JsonResponse({
                'message': (
                    'One or more selected variables are not associated '
                    'with this reference station.'
                )
            }, status=400)

        if month_id not in valid_month_ids:
            return JsonResponse({
                'message': 'Invalid month selected for Range threshold.'
            }, status=400)

        try:
            range_min = parse_optional_float(row.get('range_min'))
            range_max = parse_optional_float(row.get('range_max'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Range threshold values must be valid numbers.'
            }, status=400)

        # Both blank means delete the existing threshold.
        if range_min is None and range_max is None:
            validated_range.append({
                'variable_id': variable_id,
                'month': month_id,
                'delete': True,
            })
            continue

        # Both fields are required when saving.
        if range_min is None or range_max is None:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}, month {month_id}: '
                    'Both Range minimum and maximum are required.'
                )
            }, status=400)

        if not math.isfinite(range_min) or not math.isfinite(range_max):
            return JsonResponse({
                'message': 'Range thresholds must be finite numbers.'
            }, status=400)

        if range_min > range_max:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}, month {month_id}: '
                    'Range minimum cannot exceed maximum.'
                )
            }, status=400)

        validated_range.append({
            'variable_id': variable_id,
            'month': month_id,
            'range_min': range_min,
            'range_max': range_max,
            'delete': False,
        })

    # ---------------------------------
    # Validate Step thresholds
    # ---------------------------------
    for row in step_rows:
        if not isinstance(row, dict):
            return JsonResponse({
                'message': 'Invalid Step threshold record.'
            }, status=400)

        try:
            variable_id = int(row.get('variable_id'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Invalid Step threshold variable.'
            }, status=400)

        if variable_id not in allowed_variable_ids:
            return JsonResponse({
                'message': (
                    'One or more selected variables are not associated '
                    'with this reference station.'
                )
            }, status=400)

        try:
            step_min = parse_optional_float(row.get('step_min'))
            step_max = parse_optional_float(row.get('step_max'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Step threshold values must be valid numbers.'
            }, status=400)

        # Both blank means delete the existing threshold.
        if step_min is None and step_max is None:
            validated_step.append({
                'variable_id': variable_id,
                'delete': True,
            })
            continue

        if step_min is None or step_max is None:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}: '
                    'Both Step minimum and maximum are required.'
                )
            }, status=400)

        if not math.isfinite(step_min) or not math.isfinite(step_max):
            return JsonResponse({
                'message': 'Step thresholds must be finite numbers.'
            }, status=400)

        if step_min > step_max:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}: '
                    'Step minimum cannot exceed maximum.'
                )
            }, status=400)

        validated_step.append({
            'variable_id': variable_id,
            'step_min': step_min,
            'step_max': step_max,
            'delete': False,
        })

    # ---------------------------------
    # Validate Persist thresholds
    # ---------------------------------
    for row in persist_rows:
        if not isinstance(row, dict):
            return JsonResponse({
                'message': 'Invalid Persist threshold record.'
            }, status=400)

        try:
            variable_id = int(row.get('variable_id'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Invalid Persist threshold variable.'
            }, status=400)

        if variable_id not in allowed_variable_ids:
            return JsonResponse({
                'message': (
                    'One or more selected variables are not associated '
                    'with this reference station.'
                )
            }, status=400)

        try:
            minimum_variance = parse_optional_float(
                row.get('minimum_variance')
            )
            window = parse_optional_int(row.get('window'))
        except (TypeError, ValueError):
            return JsonResponse({
                'message': 'Persist threshold values must be valid numbers.'
            }, status=400)

        # Both blank means delete the existing threshold.
        if minimum_variance is None and window is None:
            validated_persist.append({
                'variable_id': variable_id,
                'delete': True,
            })
            continue

        if minimum_variance is None or window is None:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}: Persist requires both '
                    'minimum variance and window.'
                )
            }, status=400)

        if not math.isfinite(minimum_variance) or minimum_variance < 0:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}: Minimum variance '
                    'must be a finite, non-negative number.'
                )
            }, status=400)

        if window <= 0:
            return JsonResponse({
                'message': (
                    f'Variable {variable_id}: Persist window '
                    'must be a positive integer.'
                )
            }, status=400)

        validated_persist.append({
            'variable_id': variable_id,
            'minimum_variance': minimum_variance,
            'window': window,
            'delete': False,
        })

    # ---------------------------------
    # Save all validated thresholds
    # ---------------------------------
    with transaction.atomic():

        # Range
        for row in validated_range:
            lookup = {
                'station': station,
                'variable_id': row['variable_id'],
                'month': row['month'],
            }

            if row['delete']:
                QcRangeThreshold.objects.filter(**lookup).delete()
                continue

            QcRangeThreshold.objects.update_or_create(
                **lookup,
                defaults={
                    'range_min': row['range_min'],
                    'range_max': row['range_max'],
                }
            )

        # Step
        for row in validated_step:
            lookup = {
                'station': station,
                'variable_id': row['variable_id'],
            }

            if row['delete']:
                QcStepThreshold.objects.filter(**lookup).delete()
                continue

            QcStepThreshold.objects.update_or_create(
                **lookup,
                defaults={
                    'step_min': row['step_min'],
                    'step_max': row['step_max'],
                }
            )

        # Persist
        for row in validated_persist:
            lookup = {
                'station': station,
                'variable_id': row['variable_id'],
            }

            if row['delete']:
                QcPersistThreshold.objects.filter(**lookup).delete()
                continue

            QcPersistThreshold.objects.update_or_create(
                **lookup,
                defaults={
                    'minimum_variance': row['minimum_variance'],
                    'window': row['window'],
                }
            )

    return JsonResponse({
        'message': 'Reference station thresholds saved successfully.'
    }, status=200)


class customThresholdView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/quality_control/custom_threshold.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # context['station_list'] = Station.objects.select_related('profile').exclude(is_reference=True)

        # use the code below if you only want to include the default reference station
        # Explicitly forces station 0 (Default Reference Station) to be included, bypassing the reference check.
        # context['station_list'] = Station.objects.select_related('profile').filter(
        #     ~Q(is_reference=True) | Q(id=0)
        # )

        # Explicitly get all Stations to be included, bypassing the reference check.
        context['station_list'] = Station.objects.select_related('profile')

        context['reference_station_list'] = Station.objects.filter(is_reference=True).order_by('name')
        context['station_profile_list'] = StationProfile.objects.all()
        context['station_watershed_list'] = Watershed.objects.all()
        context['station_admin_region_list'] = AdministrativeRegion.objects.all()  

        return context


@require_http_methods(["POST"])
@wx_mapped_permission_required
def copy_custom_thresholds(request):
    try:
        data = json.loads(request.body)

        source_id = int(data["source_station_id"])
        target_id = int(data["target_station_id"])
        overwrite = data.get("overwrite", False)

        # source is just set to "< 0"
        if source_id < 0 or target_id <= 0:
            raise ValueError("Invalid station ID.")

        if not isinstance(overwrite, bool):
            raise ValueError("overwrite must be a boolean.")

    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return JsonResponse(
            {"detail": "Invalid request parameters."},
            status=400
        )

    if source_id == target_id:
        return JsonResponse(
            {"detail": "Source and destination must differ."},
            status=400
        )

    # Verify both stations exist.
    try:
        source = Station.objects.get(pk=source_id)
        target = Station.objects.get(pk=target_id)
    except Station.DoesNotExist:
        return JsonResponse(
            {"detail": "Station not found."},
            status=404
        )

    # Keep automatic and manual configurations separate.
    if source.id != 0: # don't run the check below if copying from the SURFACE Default Reference
        if source.is_automatic != target.is_automatic:
            return JsonResponse(
                {"detail": "Stations must be of the same type."},
                status=400
            )

    # Only copy variables configured at BOTH stations.
    source_variables = set(
        StationVariable.objects.filter(
            station_id=source_id
        ).values_list("variable_id", flat=True)
    )

    target_variables = set(
        StationVariable.objects.filter(
            station_id=target_id
        ).values_list("variable_id", flat=True)
    )

    shared_variables = source_variables & target_variables

    results = {
        "range": {"created": 0, "updated": 0, "skipped": 0},
        "step": {"created": 0, "updated": 0, "skipped": 0},
        "persist": {"created": 0, "updated": 0, "skipped": 0},
    }

    def copy_records(model, method, lookup_fields, value_fields):
        records = model.objects.filter(
            station_id=source_id,
            variable_id__in=shared_variables
        )

        for record in records.iterator():
            lookup = {
                "station_id": target_id,
            }

            for field in lookup_fields:
                lookup[field] = getattr(record, field)

            values = {
                field: getattr(record, field)
                for field in value_fields
            }

            if overwrite:
                _, created = model.objects.update_or_create(
                    **lookup,
                    defaults=values
                )
            else:
                _, created = model.objects.get_or_create(
                    **lookup,
                    defaults=values
                )

            if created:
                results[method]["created"] += 1
            elif overwrite:
                results[method]["updated"] += 1
            else:
                results[method]["skipped"] += 1

    # All three operations succeed together or roll back together.
    with transaction.atomic():

        # Range: separate record for each month.
        copy_records(
            QcRangeThreshold,
            "range",
            lookup_fields=["variable_id", "month"],
            value_fields=["range_min", "range_max"]
        )

        # Step: one record per station and variable.
        copy_records(
            QcStepThreshold,
            "step",
            lookup_fields=["variable_id"],
            value_fields=["step_min", "step_max"]
        )

        # Persist: one record per station and variable.
        copy_records(
            QcPersistThreshold,
            "persist",
            lookup_fields=["variable_id"],
            value_fields=["minimum_variance", "window"]
        )

    return JsonResponse({
        "detail": "Custom thresholds copied successfully.",
        "source_station_id": source_id,
        "target_station_id": target_id,
        "shared_variables": len(shared_variables),
        "results": results,
    })


class globalThresholdView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/quality_control/global_threshold.html'


class QualityControlView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/quality_control/validation.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_list'] = Station.objects.select_related('profile').exclude(is_reference=True)

        context['station_profile_list'] = StationProfile.objects.all()
        context['station_watershed_list'] = Watershed.objects.all()
        context['station_admin_region_list'] = AdministrativeRegion.objects.all()

        return context



"""
SURFACE Yearly Average: monthly averages of EFFECTIVE QC-Good observations.
"""
@wx_mapped_permission_required
def get_yearly_average(request):
    """Return per-month averages of effectively QC-Good observations."""
    if request.method != "GET":
        return JsonResponse({"message": "Method not allowed."}, status=405)

    begin_text = request.GET.get("begin_date")
    end_text = request.GET.get("end_date")
    station_text = request.GET.get("station_id")
    variable_text = request.GET.get("variable_id")

    if not all((begin_text, end_text, station_text, variable_text)):
        return JsonResponse({"message": "Missing required parameters."}, status=400)

    try:
        begin_date = date.fromisoformat(begin_text)
        end_date = date.fromisoformat(end_text)

        station_id = int(station_text)
        variable_id = int(variable_text)
    except (TypeError, ValueError):
        return JsonResponse({"message": "Invalid date, station or variable."}, status=400)

    if station_id <= 0 or variable_id < 0:
        return JsonResponse({"message": "Station and variable must be positive IDs."}, status=400)
    if begin_date > end_date:
        return JsonResponse({"message": "Start date must not exceed end date."}, status=400)
    if end_date.year >= 9999:
        return JsonResponse({"message": "End year is out of range."}, status=400)

    # Maintain the original report behavior: dates select inclusive *years*,
    # not partial first or last calendar years.
    first_month = date(begin_date.year, 1, 1)
    end_exclusive_month = date(end_date.year + 1, 1, 1)


    sql = """
        WITH months AS (
            -- Generate every reporting month, including months without data.
            SELECT generate_series(
                %s::date,
                %s::date - INTERVAL '1 month',
                INTERVAL '1 month'
            )::date AS month_start
        ),
        monthly_data AS (
            SELECT
                make_date(ms.year::int, ms.month::int, 1) AS month_start,

                -- Use the already validated/QC-Good summary data.
                -- Weight by record count rather than averaging averages.
                ROUND(
                    SUM(ms.sum_value)::numeric /
                    NULLIF(SUM(ms.num_records), 0),
                    2
                ) AS average

            FROM monthly_summary AS ms
            WHERE ms.station_id = %s
            AND ms.variable_id = %s
            AND ms.year BETWEEN %s AND %s

            GROUP BY ms.year, ms.month
        )
        SELECT
            EXTRACT(YEAR FROM months.month_start)::int AS year,
            EXTRACT(MONTH FROM months.month_start)::int AS month,
            monthly_data.average

        FROM months
        LEFT JOIN monthly_data USING (month_start)

        ORDER BY months.month_start;
    """

    with connection.cursor() as cursor:
        cursor.execute(
            sql,
            [
                first_month,
                end_exclusive_month,
                station_id,
                variable_id,
                begin_date.year,
                end_date.year,
            ],
        )
        rows = cursor.fetchall()

    years = {}
    for year, month, average in rows:
        # Preserve string keys / string decimals as expected by the frontend.
        # A null average means there were no eligible QC-Good readings.
        years.setdefault(str(year), {})[str(month)] = (
            str(average) if average is not None else None
        )

    return JsonResponse({"next": None, "results": years}, status=200)

    

class YearlyAverageReport(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/reports/yearly_average.html'
    


class StationVariableStationViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = StationVariable.objects.values('station__id', 'station__name', 'station__code').distinct('station__id')
    serializer_class = serializers.ReducedStationSerializer

    def get_queryset(self):
        queryset = StationVariable.objects.values('station__id', 'station__name', 'station__code').distinct(
            'station__id')

        variable_id = self.request.query_params.get('variable_id', None)

        if variable_id is not None:
            queryset = queryset.filter(variable__id=variable_id)

        return queryset


def last24_summary_list(request):
    search_type = request.GET.get('search_type', None)
    search_value = request.GET.get('search_value', None)

    response = {
        'results': [],
        'messages': [],
    }

    if search_type is not None and search_type == 'variable':
        query = """
            SELECT last24h.datetime,
                   var.name,
                   var.symbol,
                   var.sampling_operation_id,
                   unit.name,
                   unit.symbol,
                   last24h.min_value,
                   last24h.max_value,
                   last24h.avg_value,
                   last24h.sum_value,
                   last24h.latest_value,
                   last24h.station_id,
                   last24h.num_records
            FROM last24h_summary last24h
            JOIN wx_variable var ON last24h.variable_id=var.id
            JOIN wx_unit unit ON var.unit_id=unit.id
            WHERE last24h.variable_id=%s
        """

    with connection.cursor() as cursor:

        cursor.execute(query, [search_value])
        rows = cursor.fetchall()

        for row in rows:

            value = None

            if row[3] == 1:
                value = row[10]

            elif row[3] == 2:
                value = row[8]

            elif row[3] == 3:
                value = row[6]

            elif row[3] == 4:
                value = row[7]

            elif row[3] == 6:
                value = row[9]

            if value is None:
                print('variable {} does not have supported sampling operation {}'.format(row[1], row[3]))

            obj = {
                'station': row[11],
                'value': value,
                'min': round(row[6], 2),
                'max': round(row[7], 2),
                'avg': round(row[8], 2),
                'sum': round(row[9], 2),
                'count': row[12],
                'variable': {
                    'name': row[1],
                    'symbol': row[2],
                    'unit_name': row[4],
                    'unit_symbol': row[5]
                }
            }
            response['results'].append(obj)

        if response['results']:
            return JsonResponse(response, status=status.HTTP_200_OK)

    return JsonResponse(data={"message": "No data found."}, status=status.HTTP_404_NOT_FOUND)


# #########################################################################################################################
# Shared period validation for the three Station Monitoring APIs.
# Manual summaries use logical station-local dates; raw-data queries use UTC
# boundaries derived from the selected station's offset where available.
MONITORING_MANUAL_MAX_DAYS = 31


def _monitoring_period(station_type, time_type, date_picked=None,
                       start_date=None, end_date=None, retrieval_days=1,
                       station_offset_minutes=None):
    if station_type not in ('automatic', 'manual'):
        raise ValueError('Invalid station type.')

    surface_zone = pytz.timezone(settings.TIMEZONE_NAME)

    if station_type == 'manual':
        if time_type not in ('Last 31 days', 'Pick a range'):
            raise ValueError('Invalid Manual reporting period.')

        if time_type == 'Last 31 days':
            # Today is determined in SURFACE's configured timezone, not the
            # browser timezone; both endpoints use these identical dates.
            ending = datetime.datetime.now(pytz.UTC).astimezone(surface_zone).date()
            starting = ending - datetime.timedelta(days=30)
        else:
            try:
                starting = datetime.datetime.strptime(start_date, '%Y-%m-%d').date()
                ending = datetime.datetime.strptime(end_date, '%Y-%m-%d').date()
            except (TypeError, ValueError):
                raise ValueError('Select valid start and end dates (YYYY-MM-DD).')

        num_days = (ending - starting).days + 1
        if not 1 <= num_days <= MONITORING_MANUAL_MAX_DAYS:
            raise ValueError('Manual ranges must contain between 1 and 31 days, inclusive.')

        # Map: interpret the selected labels in SURFACE's timezone.
        # Station details: the SAME selected date labels use station-local time.
        # The raw-data reporting interval is (start midnight, end midnight].
        zone = (pytz.FixedOffset(int(station_offset_minutes))
                if station_offset_minutes is not None else surface_zone)
        start_local = zone.localize(datetime.datetime.combine(starting, datetime.time.min))
        end_local = zone.localize(datetime.datetime.combine(
            ending + datetime.timedelta(days=1), datetime.time.min))

    else:
        if time_type not in ('Last 24h', 'Pick a day'):
            raise ValueError('Invalid Automatic reporting period.')

        if time_type == 'Last 24h':
            try:
                days = int(retrieval_days or 1)
            except (TypeError, ValueError):
                raise ValueError('Invalid history length.')
            if not 1 <= days <= 31:
                raise ValueError('History length must be between 1 and 31 days.')
            end_utc = datetime.datetime.now(pytz.UTC)
            start_utc = end_utc - datetime.timedelta(days=days)
            return {
                'start_utc': start_utc, 'end_utc': end_utc,
                'start_date': None, 'end_date': None, 'days': days,
                'is_rolling': True,
            }

        try:
            ending = datetime.datetime.strptime(date_picked, '%Y-%m-%d').date()
        except (TypeError, ValueError):
            raise ValueError('Select a valid reporting date (YYYY-MM-DD).')
        try:
            days = int(retrieval_days or 1)
        except (TypeError, ValueError):
            raise ValueError('Invalid history length.')
        if not 1 <= days <= 31:
            raise ValueError('History length must be between 1 and 31 days.')
        starting = ending - datetime.timedelta(days=days - 1)
        zone = (pytz.FixedOffset(int(station_offset_minutes))
                if station_offset_minutes is not None else surface_zone)
        start_local = zone.localize(datetime.datetime.combine(starting, datetime.time.min))
        end_local = zone.localize(datetime.datetime.combine(
            ending + datetime.timedelta(days=1), datetime.time.min))
        num_days = days

    return {
        'start_utc': start_local.astimezone(pytz.UTC),
        'end_utc': end_local.astimezone(pytz.UTC),
        'start_date': starting, 'end_date': ending, 'days': num_days,
        'is_rolling': False,
    }



def _monitoring_surface_offset_minutes(period):
    """Configured SURFACE timezone's effective UTC offset for this period."""
    surface_zone = pytz.timezone(settings.TIMEZONE_NAME)
    reference_day = period.get('end_date')
    if reference_day is None:  # Rolling 24h: evaluate the current instant.
        reference = datetime.datetime.now(pytz.UTC).astimezone(surface_zone)
    else:
        reference = surface_zone.localize(
            datetime.datetime.combine(reference_day, datetime.time(hour=12))
        )
    return int(reference.utcoffset().total_seconds() // 60)


def _monitoring_offset_label(minutes):
    """Readable offset; do not bake a country's timezone into the template."""
    sign = '+' if minutes >= 0 else '-'
    hours, remaining = divmod(abs(int(minutes)), 60)
    return f'UTC{sign}{hours:02d}:{remaining:02d}'


def _monitoring_reporting_date_sql(datetime_expression):
    """SQL expression for (midnight, following midnight] reporting days.

    datetime_expression must be a trusted SQL column expression, never input
    from an HTTP parameter. The station offset is always supplied as a bound
    PostgreSQL query parameter.
    """
    local_ts = (
        f"(({datetime_expression} AT TIME ZONE 'UTC') + "
        "(%(station_offset_minutes)s * INTERVAL '1 minute'))"
    )
    return (
        f"(CASE WHEN {local_ts}::time = TIME '00:00:00' "
        f"THEN {local_ts}::date - 1 ELSE {local_ts}::date END)"
    )


def query_stationsmonintoring_chart(station_id, variable_id, data_type, time_type,
                                    datetime_picked, station_type='automatic',
                                    start_date=None, end_date=None):
    station = Station.objects.get(id=station_id)
    variable = Variable.objects.get(id=variable_id)

    station_zone = pytz.FixedOffset(int(station.utc_offset_minutes))
    chart_time_label = (
        'Station-local reporting days '
        f'({_monitoring_offset_label(station.utc_offset_minutes)})'
    )
    if station_type == 'manual':
        # Keep the SURFACE-selected date labels but use station-local boundaries.
        period = _monitoring_period(
            station_type, time_type, start_date=start_date, end_date=end_date,
            station_offset_minutes=station.utc_offset_minutes,
        )
        chart_start_date = period['start_date']
        chart_end_date = period['end_date']
        query_start_datetime = period['start_utc']
        query_end_datetime = period['end_utc']
    else:
        # A chart always shows seven reporting days. Last 24h ends on today's
        # STATION date; Pick a day retains the date selected in SURFACE.
        if time_type == 'Last 24h':
            chart_end_date = datetime_picked.astimezone(station_zone).date()
        else:
            chart_end_date = datetime_picked.astimezone(
                pytz.timezone(settings.TIMEZONE_NAME)
            ).date()
        chart_start_date = chart_end_date - datetime.timedelta(days=6)
        chart_next_date = chart_end_date + datetime.timedelta(days=1)
        query_start_datetime = station_zone.localize(
            datetime.datetime.combine(chart_start_date, datetime.time.min)
        ).astimezone(pytz.UTC)
        query_end_datetime = station_zone.localize(
            datetime.datetime.combine(chart_next_date, datetime.time.min)
        ).astimezone(pytz.UTC)

    date_start = str(chart_start_date)
    date_end = str(chart_end_date)

    query_params = {
        "chart_start_date": chart_start_date,
        "chart_end_date": chart_end_date,
        "query_start_datetime": query_start_datetime,
        "query_end_datetime": query_end_datetime,
        "station_id": station_id,
        "variable_id": variable_id,
        "station_offset_minutes": station.utc_offset_minutes,
    }


    # The local-day grouping is evaluated only after the indexed UTC range scan.
    communication_reporting_day = _monitoring_reporting_date_sql('datetime')
    raw_reporting_day = _monitoring_reporting_date_sql('rd.datetime')

    if data_type == 'Communication' and station_type == 'manual':
        # One summary with num_records > 0 makes that reporting day complete.
        # Missing days remain visible as 0% bars in the 31-day timeline.
        query = """
            WITH dates AS (
                SELECT generate_series(
                    %(chart_start_date)s::date,
                    %(chart_end_date)s::date,
                    INTERVAL '1 day'
                )::date AS day
            )
            SELECT
                dates.day,
                CASE WHEN ds.num_records > 0 THEN 100 ELSE 0 END AS percentage
            FROM dates
            LEFT JOIN daily_summary AS ds
              ON ds.day = dates.day
             AND ds.station_id = %(station_id)s
             AND ds.variable_id = %(variable_id)s
            ORDER BY dates.day
        """
        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

        good_color = QualityFlag.objects.get(name='Good').color
        bad_color = QualityFlag.objects.get(name='Bad').color
        chart_options = {
            'chart': {'type': 'column'},
            'title': {'text': f'Daily Reporting - {date_start} to {date_end}'},
            'subtitle': {
                'text': f'{station.name} {station.code} - {variable.name} '
                        f'({chart_time_label})'
            },
            'xAxis': {'categories': [str(row[0]) for row in results]},
            'yAxis': {'title': {'text': 'Reporting completeness (%)'},
                      'min': 0, 'max': 100, 'tickInterval': 20},
            'tooltip': {'pointFormat': 'Reported: <b>{point.y:.0f}%</b>'},
            'series': [{
                'name': 'Daily reporting',
                'data': [{'y': row[1],
                          'color': good_color if row[1] else bad_color}
                         for row in results],
                'showInLegend': False,
            }],
            'plotOptions': {'column': {'minPointLength': 4,
                                      'pointPadding': 0.01,
                                      'groupPadding': 0.05}},
        }

    elif data_type == 'Communication':

        # hourly_summary contains QC-eligible data. This therefore counts
        # hours with usable summaries, rather than proving data receipt.
        query = f"""
            WITH date_range AS (
                SELECT
                    generate_series(
                        %(chart_start_date)s::date,
                        %(chart_end_date)s::date,
                        INTERVAL '1 day'
                    )::date AS date
            ),

            hs AS (
                SELECT
                    {communication_reporting_day} AS date,

                    COUNT(*) AS amount

                FROM hourly_summary

                WHERE datetime > %(query_start_datetime)s
                  AND datetime <= %(query_end_datetime)s
                  AND station_id = %(station_id)s
                  AND variable_id = %(variable_id)s

                GROUP BY 1
            )

            SELECT
                date_range.date,
                COALESCE(hs.amount, 0) AS amount,

                COALESCE(
                    (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE
                            CASE
                                WHEN COALESCE(hs.amount, 0) >= 20
                                    THEN name = 'Good'

                                WHEN COALESCE(hs.amount, 0) >= 8
                                     AND COALESCE(hs.amount, 0) <= 19
                                    THEN name = 'Suspicious'

                                WHEN COALESCE(hs.amount, 0) >= 1
                                     AND COALESCE(hs.amount, 0) <= 7
                                    THEN name = 'Bad'

                                ELSE name = 'Not checked'
                            END
                    ),
                    ''
                ) AS color

            FROM date_range

            LEFT JOIN hs
                ON date_range.date = hs.date

            ORDER BY date_range.date
        """

        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

        chart_options = {
            'chart': {
                'type': 'column'
            },
            'title': {
                'text': " ".join([
                    'Daily Communication Hours -',
                    date_start,
                    'to',
                    date_end
                ])
            },
            'subtitle': {
                'text': " ".join([
                    station.name,
                    station.code,
                    '-',
                    variable.name,
                    f'({chart_time_label})'
                ])
            },
            'xAxis': {
                'categories': [r[0] for r in results]
            },
            'yAxis': {
                'title': None,
                'categories': [str(i) + 'h' for i in range(25)],
                'tickInterval': 2,
                'min': 0,
                'max': 24,
            },
            'series': [
                {
                    'name': 'Max comunication',
                    'data': [
                        {
                            'y': r[1],
                            'color': r[2]
                        }
                        for r in results
                    ],
                    'showInLegend': False
                }
            ],
            'plotOptions': {
                'column': {
                    'minPointLength': 10,
                    'pointPadding': 0.01,
                    'groupPadding': 0.05
                }
            }
        }

    elif data_type == 'Quality Control':

        flags = {
            'good': QualityFlag.objects.get(name='Good').color,
            'suspicious': QualityFlag.objects.get(name='Suspicious').color,
            'bad': QualityFlag.objects.get(name='Bad').color,
            'not_checked': QualityFlag.objects.get(name='Not checked').color,
            'missing': QualityFlag.objects.get(name='Missing').color,
        }

        query = f"""
            WITH date_range AS (
                SELECT
                    generate_series(
                        %(chart_start_date)s::date,
                        %(chart_end_date)s::date,
                        INTERVAL '1 day'
                    )::date AS date
            ),
            record_flags AS (
                SELECT
                    {raw_reporting_day} AS date,
                    CASE
                        WHEN qf.name IN (
                            'Good', 'Suspicious', 'Bad', 'Not checked', 'Missing'
                        ) THEN qf.name
                        ELSE 'Not checked'
                    END AS quality_flag
                FROM raw_data AS rd

                -- Classify each reading independently. Multiple statuses in
                -- the same hour each contribute their own reading counts.
                LEFT JOIN wx_qualityflag AS qf
                    ON qf.id = CASE
                        WHEN rd.is_validated IS TRUE THEN rd.validated_flag
                        ELSE rd.quality_flag
                    END
                WHERE rd.datetime > %(query_start_datetime)s
                  AND rd.datetime <= %(query_end_datetime)s
                  AND rd.station_id = %(station_id)s
                  AND rd.variable_id = %(variable_id)s
            )
            SELECT
                date_range.date,
                COUNT(CASE WHEN r.quality_flag = 'Good' THEN 1 END) AS good,
                COUNT(CASE WHEN r.quality_flag = 'Suspicious' THEN 1 END) AS suspicious,
                COUNT(CASE WHEN r.quality_flag = 'Bad' THEN 1 END) AS bad,
                COUNT(CASE WHEN r.quality_flag = 'Not checked' THEN 1 END) AS not_checked,
                COUNT(CASE WHEN r.quality_flag = 'Missing' THEN 1 END) AS missing
            FROM date_range
            LEFT JOIN record_flags AS r
                ON date_range.date = r.date
            GROUP BY date_range.date
            ORDER BY date_range.date
        """

        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

        series = []

        for i, flag in enumerate(flags):
            data = [r[i + 1] for r in results]

            series.append({
                'name': flag.replace('_', ' ').capitalize(),
                'data': data,
                'color': flags[flag]
            })

        chart_options = {
            'chart': {
                'type': 'column'
            },
            'title': {
                'text': " ".join([
                    'Readings by QC Status -',
                    date_start,
                    'to',
                    date_end
                ])
            },
            'subtitle': {
                'text': " ".join([
                    station.name,
                    station.code,
                    '-',
                    variable.name,
                    f'({chart_time_label})'
                ])
            },
            'xAxis': {
                'categories': [r[0] for r in results]
            },
            'yAxis': {
                'title': {'text': 'Readings'},
                'allowDecimals': False,
                'min': 0,
            },
            'series': series,
            'plotOptions': {
                'column': {
                    'minPointLength': 0,
                    'pointPadding': 0.01,
                    'groupPadding': 0.05
                }
            }
        }

    elif data_type == 'Validation':
        query = f"""
            WITH date_range AS (
                SELECT generate_series(
                    %(chart_start_date)s::date,
                    %(chart_end_date)s::date,
                    INTERVAL '1 day'
                )::date AS date
            ),
            daily_counts AS (
                SELECT
                    {raw_reporting_day} AS date,
                    COUNT(CASE WHEN rd.is_validated IS TRUE THEN 1 END) AS validated,
                    COUNT(CASE WHEN rd.is_validated IS NOT TRUE THEN 1 END) AS unvalidated
                FROM raw_data AS rd
                WHERE rd.datetime > %(query_start_datetime)s
                  AND rd.datetime <= %(query_end_datetime)s
                  AND rd.station_id = %(station_id)s
                  AND rd.variable_id = %(variable_id)s
                GROUP BY 1
            )
            SELECT
                date_range.date,
                COALESCE(c.validated, 0) AS validated,
                COALESCE(c.unvalidated, 0) AS unvalidated
            FROM date_range
            LEFT JOIN daily_counts AS c ON c.date = date_range.date
            ORDER BY date_range.date
        """

        # Use the same validation-state definition as the station table.
        # Empty days contribute zero readings, not one unvalidated LEFT JOIN row.
        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

        chart_options = {
            'chart': {'type': 'column'},
            'title': {
                'text': f'Validation Counts - {date_start} to {date_end}'
            },
            'subtitle': {
                'text': f'{station.name} {station.code} - {variable.name} ({chart_time_label})'
            },
            'xAxis': {'categories': [row[0] for row in results]},
            'yAxis': {
                'title': {'text': 'Readings'},
                'allowDecimals': False,
                'min': 0,
            },
            'series': [
                {
                    'name': 'Validated',
                    'color': '#1976D2',
                    'data': [row[1] for row in results],
                },
                {
                    'name': 'Unvalidated',
                    'color': '#78909C',
                    'data': [row[2] for row in results],
                },
            ],
            'tooltip': {'shared': True},
            'plotOptions': {
                'column': {
                    'stacking': 'normal',
                    'minPointLength': 0,
                    'pointPadding': 0.01,
                    'groupPadding': 0.05,
                }
            },
        }

    return chart_options


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_stationsmonitoring_chart_data(request, station_id, variable_id):
    station_type = request.GET.get('station_type', 'automatic')
    time_type = request.GET.get('time_type', 'Last 24h')
    data_type = request.GET.get('data_type', 'Communication')
    date_picked = request.GET.get('date_picked')
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    try:
        station = Station.objects.get(pk=station_id)
    except Station.DoesNotExist:
        return JsonResponse({'message': 'Station not found.'}, status=404)
    if station.is_automatic != (station_type == 'automatic') or station_type not in ('automatic', 'manual'):
        return JsonResponse({'message': 'Station does not belong to the selected type.'}, status=400)
    if data_type not in ('Communication', 'Quality Control', 'Validation'):
        return JsonResponse({'message': 'Charts are unavailable for this monitoring view.'}, status=400)

    try:
        _monitoring_period(station_type, time_type, date_picked,
                           start_date, end_date,
                           station_offset_minutes=station.utc_offset_minutes)
        if station_type == 'manual':
            datetime_picked = datetime.datetime.now(pytz.UTC)
        elif time_type == 'Last 24h':
            datetime_picked = datetime.datetime.now(pytz.UTC)
        else:
            default_timezone = pytz.timezone(settings.TIMEZONE_NAME)
            datetime_picked = default_timezone.localize(
                datetime.datetime.strptime(date_picked, '%Y-%m-%d')
            ).astimezone(pytz.UTC)
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)

    chart_data = query_stationsmonintoring_chart(
        station_id, variable_id, data_type, time_type, datetime_picked,
        station_type=station_type, start_date=start_date, end_date=end_date
    )
    return JsonResponse({'chartOptions': chart_data}, status=status.HTTP_200_OK)


def get_station_lastupdate(station_id):
    # Preserve this existing function's return format for other views that may
    # already depend on it. Station Monitoring uses the new ISO helper below.
    stationvariables = StationVariable.objects.filter(station_id=station_id)

    last_data_datetimes = [sv.last_data_datetime for sv in stationvariables if sv.last_data_datetime is not None]

    if last_data_datetimes:
        lastupdate = max(last_data_datetimes)
        lastupdate = lastupdate.strftime("%Y-%m-%d %H:%M")
    else:
        lastupdate = None

    return lastupdate


def _monitoring_station_lastupdate_utc_iso(station_id):
    """Aggregate the latest UTC instant for the new station-local display."""
    from django.db.models import Max

    latest = StationVariable.objects.filter(station_id=station_id).aggregate(
        latest=Max('last_data_datetime')
    )['latest']
    if latest is None:
        return None
    if latest.tzinfo is None or latest.utcoffset() is None:
        # Historic naive metadata is defined as UTC by the existing code.
        latest = pytz.UTC.localize(latest)
    return latest.astimezone(pytz.UTC).isoformat()


@time_monitoring_query
def query_stationsmonitoring_station(data_type, time_type, date_picked, station_id,
                                    retrieval_days, station_type='automatic',
                                    start_date=None, end_date=None):
    station = Station.objects.get(pk=station_id)
    period = _monitoring_period(
        station_type, time_type, date_picked, start_date, end_date,
        retrieval_days=retrieval_days,
        station_offset_minutes=station.utc_offset_minutes
    )
    query_start = period['start_utc']
    query_end = period['end_utc']

    station_data = []

    # ------------------------------------------------------------
    # Communication
    # ------------------------------------------------------------
    if data_type == 'Communication' and station_type == 'manual':
        # A usable daily summary (num_records > 0) earns one reported day.
        # Keep all assigned variables, including those with zero summary days.
        query = """
            WITH ds AS (
                SELECT variable_id, COUNT(*) AS days_reported
                FROM daily_summary
                WHERE station_id = %s
                  AND day >= %s AND day <= %s
                  AND num_records > 0
                GROUP BY variable_id
            )
            SELECT
                v.id,
                v.name,
                COALESCE(ds.days_reported, 0) AS reported_days,
                latest.latest_value,
                u.symbol,
                CASE
                    WHEN COALESCE(ds.days_reported, 0) * 100.0 / %s >= 90
                      THEN (SELECT color FROM wx_qualityflag WHERE name = 'Good')
                    WHEN COALESCE(ds.days_reported, 0) * 100.0 / %s >= 50
                      THEN (SELECT color FROM wx_qualityflag WHERE name = 'Suspicious')
                    ELSE (SELECT color FROM wx_qualityflag WHERE name = 'Bad')
                END AS color
            FROM wx_stationvariable AS sv
            JOIN wx_variable AS v ON v.id = sv.variable_id
            LEFT JOIN ds ON ds.variable_id = sv.variable_id
            LEFT JOIN wx_unit AS u ON u.id = v.unit_id
            LEFT JOIN LATERAL (
                SELECT CASE
                         WHEN rd.is_validated THEN COALESCE(rd.consisted, rd.measured)
                         ELSE rd.measured
                       END AS latest_value
                FROM raw_data AS rd
                WHERE rd.station_id = sv.station_id
                  AND rd.variable_id = sv.variable_id
                  -- Reporting window is (start midnight, end midnight].
                  AND rd.datetime > %s AND rd.datetime <= %s
                  AND (
                    (rd.is_validated AND rd.validated_flag = 4)
                    OR (NOT rd.is_validated AND rd.quality_flag IN (1, 4))
                  )
                  AND COALESCE(
                    CASE WHEN rd.is_validated THEN COALESCE(rd.consisted, rd.measured)
                         ELSE rd.measured END, %s
                  ) <> %s
                ORDER BY rd.datetime DESC
                LIMIT 1
            ) AS latest ON TRUE
            WHERE sv.station_id = %s
            ORDER BY v.id
        """
        with connection.cursor() as cursor:
            cursor.execute(query, (
                station_id, period['start_date'], period['end_date'],
                period['days'], period['days'],
                query_start, query_end,
                settings.MISSING_VALUE, settings.MISSING_VALUE, station_id,
            ))
            results = cursor.fetchall()

        station_data = [{
            'id': row[0],
            'name': row[1],
            'amount': row[2],
            'expected_days': period['days'],
            'completeness': round(100.0 * row[2] / period['days'], 2),
            'latestvalue': (' '.join(str(part) for part in (row[3], row[4])
                                     if part is not None and str(part) != '')
                            if row[3] is not None else '---'),
            'color': row[5],
        } for row in results]

    elif data_type == 'Communication':
        # These counts describe hours with summaries, not all data received.
        # Historical counts also depend on those summaries being recalculated
        # under the updated QC policy.
        query = """
            WITH hs AS (
                SELECT
                    station_id,
                    variable_id,

                    COUNT(*) AS number_hours

                FROM hourly_summary

                WHERE
                    datetime >= %s
                    AND datetime < %s
                    AND station_id = %s

                GROUP BY
                    station_id,
                    variable_id
            )

            SELECT
                v.id,
                v.name,
                hs.number_hours,
                ls.latest_value,
                u.symbol,

                CASE
                    WHEN hs.number_hours >= 20 THEN (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE name = 'Good'
                    )

                    WHEN hs.number_hours >= 8
                         AND hs.number_hours <= 19 THEN (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE name = 'Suspicious'
                    )

                    WHEN hs.number_hours >= 1
                         AND hs.number_hours <= 7 THEN (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE name = 'Bad'
                    )

                    ELSE (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE name = 'Not checked'
                    )
                END AS color

            FROM wx_stationvariable AS sv

            LEFT JOIN hs
                ON sv.station_id = hs.station_id
                AND sv.variable_id = hs.variable_id

            -- Select the latest QC-eligible value within this request's
            -- period. A picked historical day must not use last24h_summary.
            LEFT JOIN LATERAL (
                SELECT eligible.value AS latest_value
                FROM (
                    SELECT
                        rd.datetime,
                        CASE
                            WHEN rd.is_validated
                                THEN COALESCE(rd.consisted, rd.measured)
                            ELSE rd.measured
                        END AS value
                    FROM raw_data AS rd
                    WHERE rd.station_id = sv.station_id
                      AND rd.variable_id = sv.variable_id
                      AND rd.datetime >= %s
                      AND rd.datetime < %s
                      AND rd.is_daily = false
                      AND (
                            (rd.is_validated AND rd.validated_flag = 4)
                            OR (
                                NOT rd.is_validated
                                AND rd.quality_flag IN (1, 4)
                            )
                      )
                ) AS eligible
                WHERE eligible.value IS NOT NULL
                  AND eligible.value <> %s
                ORDER BY eligible.datetime DESC
                LIMIT 1
            ) AS ls ON TRUE

            LEFT JOIN wx_variable AS v
                ON sv.variable_id = v.id

            LEFT JOIN wx_unit AS u
                ON v.unit_id = u.id

            WHERE
                sv.station_id = %s

            ORDER BY
                v.id
        """

        if not period['is_rolling']:
            # Both hourly_summary and raw_data use reporting-day bounds.
            query = query.replace('datetime >= %s', 'datetime > %s')
            query = query.replace('datetime < %s', 'datetime <= %s')

        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (
                    query_start,
                    query_end,
                    station_id,
                    query_start,
                    query_end,
                    settings.MISSING_VALUE,
                    station_id
                )
            )
            results = cursor.fetchall()

        station_data = [
            {
                'id': r[0],
                'name': r[1],
                'amount': r[2] if r[2] is not None else 0,
                'latestvalue': (
                    " ".join(
                        str(part) for part in (r[3], r[4])
                        if part is not None and str(part) != ''
                    )
                    if r[3] is not None
                    else '---'
                ),
                'color': r[5]
            }
            for r in results
        ]

    # ------------------------------------------------------------
    # Quality Control
    # ------------------------------------------------------------
    elif data_type == 'Quality Control':
        query = """
            WITH record_flags AS (
                SELECT
                    rd.station_id,
                    rd.variable_id,

                    -- Unknown/null flags remain visible as Not checked.
                    CASE
                        WHEN qf.name IN (
                            'Good', 'Suspicious', 'Bad', 'Not checked', 'Missing'
                        ) THEN qf.name
                        ELSE 'Not checked'
                    END AS quality_flag
                FROM raw_data AS rd

                -- Final validation overrides AQC. Manual review does not
                -- change the effective flag used by monitoring.
                LEFT JOIN wx_qualityflag AS qf
                    ON qf.id = CASE
                        WHEN rd.is_validated IS TRUE THEN rd.validated_flag
                        ELSE rd.quality_flag
                    END
                WHERE rd.datetime >= %s
                  AND rd.datetime < %s
                  AND rd.station_id = %s
            )
            SELECT
                v.id,
                v.name,
                COUNT(CASE WHEN r.quality_flag = 'Good' THEN 1 END) AS good,
                COUNT(CASE WHEN r.quality_flag = 'Suspicious' THEN 1 END) AS suspicious,
                COUNT(CASE WHEN r.quality_flag = 'Bad' THEN 1 END) AS bad,
                COUNT(CASE WHEN r.quality_flag = 'Not checked' THEN 1 END) AS not_checked,
                COUNT(CASE WHEN r.quality_flag = 'Missing' THEN 1 END) AS missing,

                -- Count matched raw records, not the empty LEFT JOIN row.
                -- Explicit Missing records count; absent timestamps do not.
                COUNT(r.variable_id) AS total
            FROM wx_stationvariable AS sv
            LEFT JOIN wx_variable AS v
                ON sv.variable_id = v.id
            LEFT JOIN record_flags AS r
                ON sv.station_id = r.station_id
                AND sv.variable_id = r.variable_id
            WHERE sv.station_id = %s
            GROUP BY v.id, v.name
            -- Show variables with the most Bad observations first.
            ORDER BY bad DESC, suspicious DESC, not_checked DESC, good DESC, v.id, v.name
        """

        date_params = (query_start, query_end)
        if not period['is_rolling']:
            # Midnight at the start is excluded; next midnight is included.
            query = query.replace('rd.datetime >= %s', 'rd.datetime > %s', 1)
            query = query.replace('rd.datetime < %s', 'rd.datetime <= %s', 1)

        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (*date_params, station_id, station_id)
            )
            results = cursor.fetchall()

        station_data = [
            {
                'id': r[0],
                'name': r[1],
                'good': r[2],
                'suspicious': r[3],
                'bad': r[4],
                'not_checked': r[5],
                'missing': r[6],
                'total': r[7],
            }
            for r in results
        ]

    # ------------------------------------------------------------
    # Validation progress
    # ------------------------------------------------------------
    elif data_type == 'Validation':
        query = """
            WITH validation_counts AS (
                SELECT
                    rd.station_id,
                    rd.variable_id,
                    COUNT(*) AS total,
                    COUNT(CASE WHEN rd.is_validated IS TRUE THEN 1 END) AS validated,
                    COUNT(CASE WHEN rd.is_validated IS NOT TRUE THEN 1 END) AS unvalidated
                FROM raw_data AS rd
                WHERE rd.datetime >= %s
                  AND rd.datetime < %s
                  AND rd.station_id = %s
                GROUP BY rd.station_id, rd.variable_id
            )
            SELECT
                v.id,
                v.name,
                COALESCE(c.total, 0) AS total,
                COALESCE(c.validated, 0) AS validated,
                COALESCE(c.unvalidated, 0) AS unvalidated
            FROM wx_stationvariable AS sv
            JOIN wx_variable AS v ON v.id = sv.variable_id
            LEFT JOIN validation_counts AS c
                ON c.station_id = sv.station_id
                AND c.variable_id = sv.variable_id
            WHERE sv.station_id = %s
            ORDER BY v.id
        """

        # Count all stored readings, including Bad/Suspicious/Missing readings.
        # Validation completion is independent of numerical-summary eligibility.
        # A legacy NULL state is pending; only TRUE counts as validated.
        date_params = (query_start, query_end)
        if not period['is_rolling']:
            # Midnight at the start is excluded; next midnight is included.
            query = query.replace('rd.datetime >= %s', 'rd.datetime > %s', 1)
            query = query.replace('rd.datetime < %s', 'rd.datetime <= %s', 1)

        with connection.cursor() as cursor:
            cursor.execute(query, (*date_params, station_id, station_id))
            results = cursor.fetchall()

        station_data = [
            {
                'id': row[0],
                'name': row[1],
                'total': row[2],
                'validated': row[3],
                'unvalidated': row[4],
                # No readings means no meaningful percentage, rather than 0%.
                'validated_percentage': (
                    round(100.0 * row[3] / row[2], 2)
                    if row[2] else None
                ),
            }
            for row in results
        ]

    # ------------------------------------------------------------
    # Visits
    # ------------------------------------------------------------
    elif data_type == 'Visits':
        query = """
            WITH ordered_reports AS (
                SELECT
                    id,
                    station_id,
                    visit_type_id,
                    visit_date,
                    initial_time,
                    end_time,
                    responsible_technician_id,
                    next_visit_date,

                    ROW_NUMBER() OVER (
                        PARTITION BY station_id
                        ORDER BY visit_date DESC
                    ) AS rn

                FROM wx_maintenancereport

                WHERE
                    status = 'A'
                    AND station_id = %s
            ),

            latest_report AS (
                SELECT *
                FROM ordered_reports
                WHERE rn = 1
            )

            SELECT
                r.id,
                p.name,
                s.is_automatic,
                r.visit_date,
                v.name,
                r.initial_time,
                r.end_time,
                t.name,
                r.next_visit_date

            FROM latest_report AS r

            LEFT JOIN wx_station AS s
                ON r.station_id = s.id

            LEFT JOIN wx_stationprofile AS p
                ON p.id = s.profile_id

            LEFT JOIN wx_technician AS t
                ON r.responsible_technician_id = t.id

            LEFT JOIN wx_visittype AS v
                ON r.visit_type_id = v.id
        """

        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (station_id,)
            )
            results = cursor.fetchall()

        station_data = [
            {
                'Maintenance Report ID': r[0],
                'Station Profile': r[1],
                'Station Type': (
                    'Automatic'
                    if r[2]
                    else 'Manual'
                ),
                'Visit Date': r[3],
                'Visit Type': r[4],
                'Initial Time': r[5],
                'End Time': r[6],
                'Responsible Technician': r[7],
                'Next Visit Date': r[8]
            }
            for r in results
        ]

        if len(station_data) > 0:
            station_data = station_data[0]
        else:
            station_data = {}

    # ------------------------------------------------------------
    # Equipment
    # ------------------------------------------------------------
    elif data_type == 'Equipment':
        query = """
            WITH ordered_reports AS (
                SELECT
                    id,

                    ROW_NUMBER() OVER (
                        PARTITION BY station_id
                        ORDER BY visit_date DESC
                    ) AS rn

                FROM wx_maintenancereport

                WHERE
                    status = 'A'
                    AND station_id = %s
            ),

            latest_report AS (
                SELECT id
                FROM ordered_reports
                WHERE rn = 1
            )

            SELECT
                em.name,
                e.serial_number,
                et.name,
                se.classification,
                q.color

            FROM latest_report AS r

            LEFT JOIN wx_maintenancereportequipment AS se
                ON se.maintenance_report_id = r.id

            LEFT JOIN wx_equipment AS e
                ON e.id = se.new_equipment_id

            LEFT JOIN wx_equipmenttype AS et
                ON et.id = se.equipment_type_id

            LEFT JOIN wx_equipmentmodel AS em
                ON e.model_id = em.id

            LEFT JOIN wx_qualityflag AS q ON
                CASE
                    WHEN se.classification = 'N'
                        THEN q.symbol = 'B'

                    WHEN se.classification = 'P'
                        THEN q.symbol = 'S'

                    WHEN se.classification = 'F'
                        THEN q.symbol = 'G'

                    ELSE q.symbol = '-'
                END

            ORDER BY
                se.equipment_type_id,
                se.equipment_order
        """

        with connection.cursor() as cursor:
            cursor.execute(
                query,
                (station_id,)
            )
            results = cursor.fetchall()

        classification_dict = {
            'F': 'Fully Functional',
            'P': 'Partially Functional',
            'N': 'Not Functional'
        }

        station_data = [
            {
                'model': r[0],
                'serial_number': r[1],
                'equipment_type': r[2],
                'classification': classification_dict[r[3]],
                'color': r[4]
            }
            for r in results
        ]

    return station_data



@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_stationsmonitoring_station_data(request, id):
    data_type = request.GET.get('data_type', 'Communication')
    station_type = request.GET.get('station_type', 'automatic')
    time_type = request.GET.get('time_type', 'Last 24h')
    date_picked = request.GET.get('date_picked')
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')
    retrieval_days = request.GET.get('retrieval_days')

    try:
        station = Station.objects.get(pk=id)
    except Station.DoesNotExist:
        return JsonResponse({'message': 'Station not found.'}, status=404)
    if station_type not in ('automatic', 'manual') or station.is_automatic != (station_type == 'automatic'):
        return JsonResponse({'message': 'Station does not belong to the selected type.'}, status=400)
    if data_type not in ('Communication', 'Quality Control', 'Validation', 'Visits', 'Equipment'):
        return JsonResponse({'message': 'Invalid monitoring view.'}, status=400)
    try:
        period = _monitoring_period(
            station_type, time_type, date_picked, start_date, end_date,
            retrieval_days=retrieval_days,
            station_offset_minutes=station.utc_offset_minutes,
        )
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)

    station_offset = station.utc_offset_minutes
    response = {
        'lastupdate': _monitoring_station_lastupdate_utc_iso(id),  # UTC-aware ISO instant
        'station_hr_offset_str': _monitoring_offset_label(station_offset),
        'surface_offset_minutes': _monitoring_surface_offset_minutes(period),
        'surface_timezone_name': settings.TIMEZONE_NAME,
        'station_min_offset': station_offset,
        'station_data': query_stationsmonitoring_station(
            data_type, time_type, date_picked, id, retrieval_days,
            station_type=station_type, start_date=start_date, end_date=end_date,
        ),
    }
    return JsonResponse(response, status=status.HTTP_200_OK)


@time_monitoring_query
def query_stationsmonitoring_map(data_type, time_type, date_picked,
                                 station_type='automatic', start_date=None, end_date=None):
    period = _monitoring_period(station_type, time_type, date_picked,
                                start_date, end_date)
    query_start = period['start_utc']
    query_end = period['end_utc']
    selected_date = period['end_date']

    results = []

    # For historical selection, show stations that existed within the period.
    # For current monitoring, retain the existing active-only behavior.
    if time_type in ('Last 24h', 'Last 31 days'):
        station_filter = 's.is_active AND s.is_automatic = %s'
        station_filter_params = [station_type == 'automatic']
    elif station_type == 'manual':
        station_filter = ("s.begin_date <= %s "
                          "AND (s.end_date IS NULL OR s.end_date >= %s) "
                          "AND s.is_automatic = %s")
        station_filter_params = [period['end_date'], period['start_date'], False]
    else:
        station_filter = ("s.begin_date <= %s "
                          "AND (s.end_date IS NULL OR s.end_date >= %s) "
                          "AND s.is_automatic = %s")
        station_filter_params = [selected_date, selected_date, True]

    if data_type == 'Communication' and station_type == 'manual':
        # Average all assigned variables, including those with no summaries.
        # Excluding empty variables would overstate station completeness.
        query = f"""
            WITH ds AS (
                SELECT station_id, variable_id, COUNT(*) AS reported_days
                FROM daily_summary
                WHERE day >= %s AND day <= %s AND num_records > 0
                GROUP BY station_id, variable_id
            ), station_scores AS (
                SELECT s.id, s.name, s.code, s.latitude, s.longitude,
                       AVG(COALESCE(ds.reported_days, 0) * 100.0 / %s)
                         FILTER (WHERE sv.variable_id IS NOT NULL) AS average_completeness
                FROM wx_station AS s
                LEFT JOIN wx_stationvariable AS sv ON sv.station_id = s.id
                LEFT JOIN ds ON ds.station_id = sv.station_id
                            AND ds.variable_id = sv.variable_id
                WHERE {station_filter}
                GROUP BY s.id, s.name, s.code, s.latitude, s.longitude
            )
            SELECT id, name, code, latitude, longitude,
                   CASE
                     WHEN average_completeness IS NULL
                       THEN (SELECT color FROM wx_qualityflag WHERE name = 'Not checked')
                     WHEN average_completeness >= 90
                       THEN (SELECT color FROM wx_qualityflag WHERE name = 'Good')
                     WHEN average_completeness >= 50
                       THEN (SELECT color FROM wx_qualityflag WHERE name = 'Suspicious')
                     ELSE (SELECT color FROM wx_qualityflag WHERE name = 'Bad')
                   END AS color,
                   average_completeness
            FROM station_scores
        """
        with connection.cursor() as cursor:
            cursor.execute(query, [
                period['start_date'], period['end_date'], period['days'],
                *station_filter_params,
            ])
            results = cursor.fetchall()

    elif data_type == 'Communication':

        query = f"""
            WITH hs AS (
                SELECT
                    station_id,
                    variable_id,
                    COUNT(*) AS number_hours
                FROM hourly_summary
                WHERE
                    datetime >= %s
                    AND datetime < %s
                GROUP BY
                    station_id,
                    variable_id
            )

            SELECT
                s.id,
                s.name,
                s.code,
                s.latitude,
                s.longitude,

                -- Station color is based on the worst-performing variable greater than 0.
                CASE
                    WHEN AVG(COALESCE(hs.number_hours, 0)) FILTER (WHERE sv.variable_id IS NOT NULL) >= 20 THEN (
                        SELECT color FROM wx_qualityflag WHERE name = 'Good'
                    )
                    WHEN AVG(COALESCE(hs.number_hours, 0)) FILTER (WHERE sv.variable_id IS NOT NULL) >= 8 THEN (
                        SELECT color FROM wx_qualityflag WHERE name = 'Suspicious'
                    )
                    WHEN AVG(COALESCE(hs.number_hours, 0)) FILTER (WHERE sv.variable_id IS NOT NULL) >= 1 THEN (
                        SELECT color FROM wx_qualityflag WHERE name = 'Bad'
                    )
                    ELSE (
                        SELECT color FROM wx_qualityflag WHERE name = 'Not checked'
                    )
                END AS color,
                AVG(COALESCE(hs.number_hours, 0))
                    FILTER (WHERE sv.variable_id IS NOT NULL) AS communication_average

            FROM wx_station AS s

            LEFT JOIN wx_stationvariable AS sv
                ON s.id = sv.station_id

            LEFT JOIN hs
                ON sv.station_id = hs.station_id
                AND sv.variable_id = hs.variable_id

            WHERE {station_filter}

            GROUP BY
                s.id,
                s.name,
                s.code,
                s.latitude,
                s.longitude
        """

        query_params = [
            query_start,
            query_end,
            *station_filter_params
        ]

        if not period['is_rolling']:
            query = query.replace('datetime >= %s', 'datetime > %s', 1)
            query = query.replace('datetime < %s', 'datetime <= %s', 1)

        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

    elif data_type == 'Quality Control':

        query = f"""
            WITH qf AS (
                SELECT
                    rd.station_id,

                    CASE
                        WHEN COUNT(
                            CASE WHEN qf.name = 'Bad' THEN 1 END
                        ) > 0 THEN (
                            SELECT color
                            FROM wx_qualityflag
                            WHERE name = 'Bad'
                        )

                        WHEN COUNT(
                            CASE WHEN qf.name = 'Suspicious' THEN 1 END
                        ) > 0 THEN (
                            SELECT color
                            FROM wx_qualityflag
                            WHERE name = 'Suspicious'
                        )

                        WHEN COUNT(
                            CASE WHEN qf.name = 'Good' THEN 1 END
                        ) > 0 THEN (
                            SELECT color
                            FROM wx_qualityflag
                            WHERE name = 'Good'
                        )

                        ELSE (
                            SELECT color
                            FROM wx_qualityflag
                            WHERE name = 'Not checked'
                        )
                    END AS color

                FROM raw_data AS rd

                INNER JOIN wx_stationvariable AS sv
                    ON sv.station_id = rd.station_id
                    AND sv.variable_id = rd.variable_id

                -- Final validation takes precedence over automatic QC.
                -- Manual flags do not affect monitoring status.
                LEFT JOIN wx_qualityflag AS qf
                    ON qf.id = CASE
                        WHEN rd.is_validated IS TRUE
                            THEN rd.validated_flag
                        ELSE rd.quality_flag
                    END

                WHERE
                    rd.datetime >= %s
                    AND rd.datetime < %s

                GROUP BY
                    rd.station_id
            )

            SELECT
                s.id,
                s.name,
                s.code,
                s.latitude,
                s.longitude,

                COALESCE(
                    qf.color,
                    (
                        SELECT color
                        FROM wx_qualityflag
                        WHERE name = 'Not checked'
                    )
                ) AS color

            FROM wx_station AS s

            LEFT JOIN qf
                ON s.id = qf.station_id

            WHERE {station_filter}
        """

        # Avoid scanning unrelated Automatic raw observations on Manual maps.
        # The UTC date bounds still use SURFACE time for all map markers.
        if station_type == 'manual':
            query = query.replace(
                'LEFT JOIN wx_qualityflag AS qf',
                'INNER JOIN wx_station AS source_station '
                'ON source_station.id = rd.station_id '
                'AND source_station.is_automatic = FALSE\n'
                '                LEFT JOIN wx_qualityflag AS qf',
                1,
            )

        # The map uses one SURFACE-local reporting period for all stations.
        # Station-specific offsets are only used by the station/chart APIs.
        if period['is_rolling']:
            query_params = [query_start, query_end, *station_filter_params]
        else:
            query = query.replace('rd.datetime >= %s', 'rd.datetime > %s', 1)
            query = query.replace('rd.datetime < %s', 'rd.datetime <= %s', 1)
            query_params = [query_start, query_end, *station_filter_params]

        with connection.cursor() as cursor:
            cursor.execute(query, query_params)
            results = cursor.fetchall()

    elif data_type == 'Visits':

        query = """
            WITH ordered_reports AS (
                SELECT
                    id,
                    station_id,
                    visit_date,
                    next_visit_date,
                    ROW_NUMBER() OVER (
                        PARTITION BY station_id
                        ORDER BY visit_date DESC
                    ) AS rn
                FROM wx_maintenancereport
                WHERE status = 'A'
            ),

            latest_reports AS (
                SELECT
                    id,
                    station_id,
                    visit_date,
                    next_visit_date,
                    rn
                FROM ordered_reports
                WHERE rn = 1
            )

            SELECT
                s.id,
                s.name,
                s.code,
                s.latitude,
                s.longitude,
                q.color AS color

            FROM wx_station s

            LEFT JOIN latest_reports l
                ON l.station_id = s.id

            LEFT JOIN wx_qualityflag q ON
                CASE
                    WHEN l.next_visit_date IS NULL
                        THEN q.symbol = '-'

                    WHEN l.next_visit_date > NOW()
                        THEN q.symbol = 'G'

                    WHEN l.next_visit_date >= NOW() - INTERVAL '1 month'
                         AND l.next_visit_date <= NOW()
                        THEN q.symbol = 'S'

                    WHEN l.next_visit_date < NOW() - INTERVAL '1 month'
                        THEN q.symbol = 'B'
                END

            WHERE s.is_active AND s.is_automatic = %s
        """

        with connection.cursor() as cursor:
            cursor.execute(query, [station_type == 'automatic'])
            results = cursor.fetchall()

    elif data_type == 'Equipment':

        query = """
            WITH ordered_reports AS (
                SELECT
                    id,
                    station_id,
                    visit_date,
                    next_visit_date,
                    ROW_NUMBER() OVER (
                        PARTITION BY station_id
                        ORDER BY visit_date DESC
                    ) AS rn
                FROM wx_maintenancereport
                WHERE status = 'A'
            ),

            latest_reports AS (
                SELECT
                    id,
                    station_id,
                    visit_date,
                    next_visit_date,
                    rn
                FROM ordered_reports
                WHERE rn = 1
            ),

            station_equipment AS (
                SELECT
                    r.station_id,
                    COUNT(*) AS count_eq,
                    SUM(
                        CASE
                            WHEN re.classification = 'F' THEN 1
                            ELSE 0
                        END
                    ) AS count_f,
                    SUM(
                        CASE
                            WHEN re.classification = 'P' THEN 1
                            ELSE 0
                        END
                    ) AS count_p,
                    SUM(
                        CASE
                            WHEN re.classification = 'N' THEN 1
                            ELSE 0
                        END
                    ) AS count_n

                FROM latest_reports r

                LEFT JOIN wx_maintenancereportequipment re
                    ON re.maintenance_report_id = r.id

                GROUP BY r.station_id
            )

            SELECT
                s.id,
                s.name,
                s.code,
                s.latitude,
                s.longitude,
                q.color AS color

            FROM wx_station s

            LEFT JOIN station_equipment se
                ON se.station_id = s.id

            LEFT JOIN wx_qualityflag q ON
                CASE
                    WHEN se.count_eq IS NULL
                        THEN q.symbol = '-'

                    WHEN se.count_n > 0
                        THEN q.symbol = 'B'

                    WHEN se.count_p > 0
                        THEN q.symbol = 'S'

                    ELSE q.symbol = 'G'
                END

            WHERE s.is_active AND s.is_automatic = %s
        """

        with connection.cursor() as cursor:
            cursor.execute(query, [station_type == 'automatic'])
            results = cursor.fetchall()

    return results


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_stationsmonitoring_map_data(request):
    time_type = request.GET.get('time_type', 'Last 24h')
    data_type = request.GET.get('data_type', 'Communication')
    date_picked = request.GET.get('date_picked')
    station_type = request.GET.get('station_type', 'automatic')
    start_date = request.GET.get('start_date')
    end_date = request.GET.get('end_date')

    if data_type not in ('Communication', 'Quality Control', 'Validation', 'Visits', 'Equipment'):
        return JsonResponse({'message': 'Invalid monitoring view.'}, status=400)
    try:
        period = _monitoring_period(station_type, time_type, date_picked, start_date, end_date)
    except ValueError as exc:
        return JsonResponse({'message': str(exc)}, status=400)

    # Validation retains its existing neutral-marker communication query.
    map_data_type = 'Communication' if data_type == 'Validation' else data_type
    results = query_stationsmonitoring_map(
        map_data_type, time_type, date_picked,
        station_type=station_type, start_date=start_date, end_date=end_date,
    )
    response = {
        'surface_timezone_name': settings.TIMEZONE_NAME,
        'surface_offset_minutes': _monitoring_surface_offset_minutes(period),
        'stations': [{
            'id': row[0], 'name': row[1], 'code': row[2],
            'position': [row[3], row[4]], 'color': row[5],
            # Only the Communication queries return an average metric.
            'communication_average': (round(float(row[6]), 2)
                                      if map_data_type == 'Communication' and row[6] is not None
                                      else None),
        } for row in results],
    }
    return JsonResponse(response, status=status.HTTP_200_OK)


class stationsmonitoring_form(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/stations/stations_monitoring.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Expose all five QC colors to the table and the map legend.
        context['flags'] = {
            'good': QualityFlag.objects.get(name='Good').color,
            'suspicious': QualityFlag.objects.get(name='Suspicious').color,
            'bad': QualityFlag.objects.get(name='Bad').color,
            'not_checked': QualityFlag.objects.get(name='Not checked').color,
            'missing': QualityFlag.objects.get(name='Missing').color,
        }
        return context

# #########################################################################################################################


class ComingSoonView(LoginRequiredMixin, TemplateView):
    template_name = "coming-soon.html"


class UnderMaintenanceView(TemplateView):
    template_name = "under-maintenance.html"


# not authorized view, if user fails permision checks
class NotAuthView(LoginRequiredMixin, TemplateView):
    template_name = "not_authorized.html"


class get_wave_data_analysis(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/products/wave_data.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        variable = Variable.objects.get(name="Sea Level") # Sea Level
        station_ids = HighFrequencyData.objects.filter(variable_id=variable.id).values('station_id').distinct()

        station_list = Station.objects.filter(id__in=station_ids).exclude(is_reference=True)

        context['station_list'] = station_list        

        return context



def format_wave_data_var(variable_id, data):
    variable = Variable.objects.get(id=variable_id)
    measurement_variable = MeasurementVariable.objects.get(id=variable.measurement_variable_id)
    unit = Unit.objects.get(id=variable.unit_id)

    formated_data = []
    for entry in data:
        if type(entry) is not dict:
            entry = entry.__dict__

        formated_entry = {
            "station": entry['station_id'],
            "date": entry['datetime'].timestamp()*1000,
            "measurementvariable": measurement_variable.name,
            "value": entry['measured'],
            "quality_flag": "Not checked",
            "flag_color": "#FFFFFF",            
        }
        formated_data.append(formated_entry)

    final_data = {
        "color": variable.color,
        "default_representation": variable.default_representation,
        "data": formated_data,
        "unit": unit.symbol,
    }
    return final_data

def get_wave_components(data_slice, component_number):
    wave_list = fft_decompose(data_slice)    
    wave_list.sort(key=lambda W: abs(W.height), reverse=True)
    wave_components = wave_list[:component_number]
    return wave_components

def get_wave_component_ref_variables(i):
    SYSTEM_COMPONENT_NUMBER = 5 # Number of wave components in the system

    ref_number = i % SYSTEM_COMPONENT_NUMBER
    ref_number += 1

    amp_ref_name = 'Wave Component ' + str(ref_number) + ' Amplitude'
    amp_ref = Variable.objects.get(name=amp_ref_name)

    frq_ref_name = 'Wave Component ' + str(ref_number) + ' Frequency'
    frq_ref = Variable.objects.get(name=frq_ref_name)

    pha_ref_name = 'Wave Component ' + str(ref_number) + ' Phase'
    pha_ref = Variable.objects.get(name=pha_ref_name)

    return amp_ref, frq_ref, pha_ref

def get_wave_component_name_and_symbol(i, component_type):
    if component_type=='Amplitude':
        name = 'Wave Component ' + str(i) + ' Amplitude'
        symbol = 'WV'+str(i)+'AMP'
    elif component_type=='Frequency':
        name = 'Wave Component ' + str(i) + ' Frequency'
        symbol = 'WV'+str(i)+'FRQ'
    elif component_type=='Phase':
        name = 'Wave Component ' + str(i) + ' Phase'
        symbol = 'WV'+str(i)+'PHA'
    else:
        name = 'Component Type Error'
        symbol = 'Component Type Error'

    return name, symbol

def create_aggregated_data(component_number):
    wv_amp_mv = MeasurementVariable.objects.get(name='Wave Amplitude')
    wv_frq_mv = MeasurementVariable.objects.get(name='Wave Frequency')
    wv_pha_mv = MeasurementVariable.objects.get(name='Wave Phase')
    sl_mv = MeasurementVariable.objects.get(name='Sea Level')

    sl_min = Variable.objects.get(name = 'Sea Level [MIN]')
    sl_max = Variable.objects.get(name = 'Sea Level [MAX]')
    sl_avg = Variable.objects.get(name = 'Sea Level [AVG]')
    sl_std = Variable.objects.get(name = 'Sea Level [STDV]')
    sl_swh = Variable.objects.get(name = 'Significant Wave Height')

    sl_variables = [sl_min, sl_max, sl_avg, sl_std, sl_swh]


    aggregated_data = {
        wv_amp_mv.name: {},
        wv_frq_mv.name: {},
        wv_pha_mv.name: {},
        sl_mv.name: {}
    }

    for sl_variable in sl_variables:
        aggregated_data[sl_mv.name][sl_variable.name] = {
            'ref_variable_id': sl_variable.id,         
            'symbol': sl_variable.symbol,
            'data': []    
        }    

    for i in range(component_number):
        amp_ref, frq_ref, pha_ref = get_wave_component_ref_variables(i)

        amp_name, amp_symbol = get_wave_component_name_and_symbol(i+1, 'Amplitude')
        frq_name, frq_symbol = get_wave_component_name_and_symbol(i+1, 'Frequency')
        pha_name, pha_symbol = get_wave_component_name_and_symbol(i+1, 'Phase')

        aggregated_data[wv_amp_mv.name][amp_name] = {
            'ref_variable_id': amp_ref.id,         
            'symbol': amp_symbol,
            'data': []            
        }
        aggregated_data[wv_frq_mv.name][frq_name] = {        
            'ref_variable_id': frq_ref.id,         
            'symbol': frq_symbol,
            'data': []
        }
        aggregated_data[wv_pha_mv.name][pha_name] = {
            'ref_variable_id': pha_ref.id,         
            'symbol': pha_symbol,
            'data': []            
        }

    return aggregated_data

def append_in_aggregated_data(aggregated_data, datetime, station_id, mv_name, var_name, value):
    entry = {
        'measured': value,
        'datetime': datetime,
        'station_id': station_id,
    }

    aggregated_data[mv_name][var_name]['data'].append(entry)

    return aggregated_data

def get_wave_aggregated_data(station_id, data, initial_datetime, range_interval, calc_interval, component_number):
    wv_amp_mv = MeasurementVariable.objects.get(name='Wave Amplitude')
    wv_frq_mv = MeasurementVariable.objects.get(name='Wave Frequency')
    wv_pha_mv = MeasurementVariable.objects.get(name='Wave Phase')
    sl_mv = MeasurementVariable.objects.get(name='Sea Level')

    sl_min = Variable.objects.get(name = 'Sea Level [MIN]')
    sl_max = Variable.objects.get(name = 'Sea Level [MAX]')
    sl_avg = Variable.objects.get(name = 'Sea Level [AVG]')
    sl_std = Variable.objects.get(name = 'Sea Level [STDV]')
    sl_swh = Variable.objects.get(name = 'Significant Wave Height')

    aggregated_data = create_aggregated_data(component_number)

    for i in range(math.floor(range_interval/calc_interval)):
        ini_datetime_slc = initial_datetime+datetime.timedelta(minutes=i*calc_interval)
        end_datetime_slc = initial_datetime+datetime.timedelta(minutes=(i+1)*calc_interval)

        data_slice = [entry.measured for entry in data if ini_datetime_slc < entry.datetime <= end_datetime_slc]

        if len(data_slice) > 0:
            aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, sl_mv.name, sl_min.name, np.min(data_slice))
            aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, sl_mv.name, sl_max.name, np.max(data_slice))
            aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, sl_mv.name, sl_avg.name, np.mean(data_slice))
            aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, sl_mv.name, sl_std.name, np.std(data_slice))
            aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, sl_mv.name, sl_swh.name, 4*np.std(data_slice))

            wave_components = get_wave_components(data_slice, component_number)
            for j, wave_component in enumerate(wave_components):
                amp_name, amp_symbol = get_wave_component_name_and_symbol(j+1, 'Amplitude')
                frq_name, frq_symbol = get_wave_component_name_and_symbol(j+1, 'Frequency')
                pha_name, pha_symbol = get_wave_component_name_and_symbol(j+1, 'Phase')

                amp_value = wave_component.height
                frq_value = wave_component.frequency
                pha_value = math.degrees(wave_component.phase_rad) % 360

                aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, wv_amp_mv.name, amp_name, amp_value)
                aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, wv_frq_mv.name, frq_name, frq_value)
                aggregated_data = append_in_aggregated_data(aggregated_data, end_datetime_slc, station_id, wv_pha_mv.name, pha_name, pha_value)

    return aggregated_data

def add_wave_aggregated_data(dataset, aggregated_data):
    for mv_name in aggregated_data.keys():
        dataset['results'][mv_name] = {}
        for var_name in aggregated_data[mv_name].keys():
            variable_id = aggregated_data[mv_name][var_name]['ref_variable_id']
            variable_data = aggregated_data[mv_name][var_name]['data']
            variable_symbol = aggregated_data[mv_name][var_name]['symbol']

            dataset['results'][mv_name][variable_symbol] = format_wave_data_var(variable_id, variable_data)

    return dataset    

def create_wave_dataset(station_id, sea_data, initial_datetime, range_interval, calc_interval, component_number):
    sea_level = Variable.objects.get(name='Sea Level')
    sea_level_mv = MeasurementVariable.objects.get(name='Sea Level')

    dataset  = {
        "results": {
            sea_level_mv.name+' Raw': {
                sea_level.symbol: format_wave_data_var(sea_level.id, sea_data),
            }
        },
        "messages": [],
    }

    wave_component_data = get_wave_aggregated_data(station_id,
                                                  sea_data,
                                                  initial_datetime,
                                                  range_interval,
                                                  calc_interval,
                                                  component_number)

 
    dataset = add_wave_aggregated_data(dataset, wave_component_data)

    return dataset

def create_wave_chart(dataset):
    charts = {}

    for element_name, element_data in dataset['results'].items():

        chart = {
            'chart': {
                'type': 'pie',
                'zoomType': 'xy'
            },
            'title': {'text': element_name},
            'xAxis': {
                'type': 'datetime',
                'dateTimeLabelFormats': {
                    'month': '%e. %b',
                    'year': '%b'
                },
                'title': {
                    'text': 'Date'
                }
            },
            'yAxis': [],
            'exporting': {
                'showTable': True
            },
            'series': []
        }

        opposite = False
        y_axis_unit_dict = {}
        for variable_name, variable_data in element_data.items():
            current_unit = variable_data['unit']
            if current_unit not in y_axis_unit_dict.keys():
                chart['yAxis'].append({
                    'labels': {
                        'format': '{value} ' + variable_data['unit'],
                    },
                    'title': {
                        'text': None
                    },
                    'opposite': opposite
                })
                y_axis_unit_dict[current_unit] = len(chart['yAxis']) - 1
                opposite = not opposite

            current_y_axis_index = y_axis_unit_dict[current_unit]
            data = []
            for record in variable_data['data']:
                data.append({
                    'x': record['date'],
                    'y': record['value'],
                })

            chart['series'].append({
                'name': variable_name,
                'color': variable_data['color'],
                'type': variable_data['default_representation'],
                'unit': variable_data['unit'],
                'data': data,
                'yAxis': current_y_axis_index
            })
            chart['chart']['type'] = variable_data['default_representation'],

        charts[slugify(element_name)] = chart

    return charts

@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_wave_data(request):
    station_id = request.GET.get('station_id', None)
    initial_date = request.GET.get('initial_date', None)
    initial_time = request.GET.get('initial_time', None)
    range_interval = request.GET.get('range_interval', None)
    calc_interval = request.GET.get('calc_interval', None)
    component_number = request.GET.get('component_number', None)

    tz_client = request.GET.get('tz_client', None)
    tz_settings = pytz.timezone(settings.TIMEZONE_NAME)

    initial_datetime_str = initial_date+' '+initial_time
    initial_datetime = datetime_constructor.strptime(initial_datetime_str, '%Y-%m-%d %H:%M')
    initial_datetime = pytz.timezone(tz_client).localize(initial_datetime)
    initial_datetime = initial_datetime.astimezone(tz_settings)

    range_intervals = {'30min': 30, "1h": 60, "3h": 180,}

    if range_interval in range_intervals.keys():
        range_interval = range_intervals[range_interval]
    else:
        response = {"message": "Not valid interval."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    calc_intervals = {'1min': 1, '5min': 5, '10min': 10, '15min': 15,}

    if calc_interval in calc_intervals.keys():
        calc_interval = calc_intervals[calc_interval]
    else:
        response = {"message": "Not valid calc interval."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    station_id = int(station_id)
    component_number = int(component_number)

    final_datetime = initial_datetime + datetime.timedelta(minutes=range_interval)

    variable = Variable.objects.get(name="Sea Level") # Sea Level
    sea_data = HighFrequencyData.objects.filter(variable_id=variable.id,
                                                station_id=station_id,
                                                datetime__gt=initial_datetime,
                                                datetime__lte=final_datetime).order_by('datetime')

    dataset  = {"results": {}, "messages": []}

    if len(sea_data) > 0:
        dataset = create_wave_dataset(station_id, sea_data, initial_datetime,
                                      range_interval, calc_interval, component_number)

    charts = create_wave_chart(dataset)

    return JsonResponse(charts)


class get_equipment_inventory(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/maintenance_reports/equipment_inventory.html'


def get_value(variable):
    if variable is None:
        return '---'
    return variable


def equipment_classification(classification):
    if classification == 'F':
        return 'Fully Functional'
    elif classification == 'P':
        return 'Partially Functional'
    elif classification == 'N':
        return 'Not Functional'
    return None


def is_equipment_available(equipment, station):
    new_maintenance_report_eqs = MaintenanceReportEquipment.objects.filter(new_equipment_id=equipment.id).order_by('-maintenance_report__visit_date')
    old_maintenance_report_eqs = MaintenanceReportEquipment.objects.filter(old_equipment_id=equipment.id).order_by('-maintenance_report__visit_date')

    new_maintenance_report_eq = new_maintenance_report_eqs.first()
    old_maintenance_report_eq = old_maintenance_report_eqs.first()

    new_maintenance_report = new_maintenance_report_eq.maintenance_report if new_maintenance_report_eq else None
    old_maintenance_report = old_maintenance_report_eq.maintenance_report if old_maintenance_report_eq else None

    if old_maintenance_report:
        if old_maintenance_report.status != 'A' and old_maintenance_report.station_id != station.id:
            return False
    if new_maintenance_report and old_maintenance_report:
        if new_maintenance_report.visit_date >= old_maintenance_report.visit_date:
            return False
    elif new_maintenance_report:
        return False
    return True


def get_equipment_location(equipment):
    maintenance_reports_new = MaintenanceReportEquipment.objects.filter(new_equipment_id=equipment.id).order_by('-maintenance_report__visit_date')
    maintenance_reports_old = MaintenanceReportEquipment.objects.filter(old_equipment_id=equipment.id).order_by('-maintenance_report__visit_date')
    
    new_maintenance_report = maintenance_reports_new.first()
    old_maintenance_report = maintenance_reports_old.first()

    if new_maintenance_report and old_maintenance_report:
        if new_maintenance_report.maintenance_report.visit_date >= old_maintenance_report.maintenance_report.visit_date:
            return new_maintenance_report.maintenance_report.station
    elif new_maintenance_report:
        return new_maintenance_report.maintenance_report.station
    return None


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_equipment_inventory_data(request):
    """
    Returns all data required to render the Equipment Inventory page.

    This endpoint intentionally returns BOTH:
    1. Inventory data (actual equipment rows)
    2. Lookup / metadata tables (types, models, manufacturers, etc.)

    These are kept separate on purpose:
    - Inventory data is optimized for performance
    - Lookup data must include *unused* rows for dropdowns
    """

    # MAIN INVENTORY QUERY
    # IMPORTANT:
    # - select_related ONLY pulls related rows that are actually used
    #   by existing Equipment records.
    # - It does NOT replace separate queries for lookup tables.
    #
    equipments = (
        Equipment.objects
        .select_related(
            "equipment_type",  
            "model",           
            "manufacturer",     
            "funding_source",   
            "location",         # FK → Location (nullable)
        )
        .order_by("equipment_type__name", "serial_number")
    )

    # This list will be serialized directly to JSON.
    equipment_list = []

    # SERIALIZE EACH EQUIPMENT ROW
    for equipment in equipments:

        equipment_list.append({
            # Primary identifiers
            "equipment_id": equipment.id,

            # Equipment type (FK). equipment type can be Null / None
            "equipment_type": equipment.equipment_type.name if equipment.equipment_type else None,
            "equipment_type_id": equipment.equipment_type.id if equipment.equipment_type else None,

            # Funding source (FK). Funding source can be Null / None
            "funding_source": equipment.funding_source.name if equipment.funding_source else None,
            "funding_source_id": equipment.funding_source.id if equipment.funding_source else None,

            # Manufacturer (FK). Manufacturer can be Null / None
            "manufacturer": equipment.manufacturer.name if equipment.manufacturer else None,
            "manufacturer_id": equipment.manufacturer.id if equipment.manufacturer else None,

            # Equipment model (FK). Models can be Null / None
            "equipment_model_id": equipment.model.id if equipment.model else None,
            "equipment_model": equipment.model.name if equipment.model else None,

            # Equipment fields
            "serial_number": equipment.serial_number,
            "acquisition_date": equipment.acquisition_date,
            "first_deploy_date": equipment.first_deploy_date,
            "last_calibration_date": equipment.last_calibration_date,
            "next_calibration_date": equipment.next_calibration_date,
            "decommission_date": equipment.decommission_date,
            "last_deploy_date": equipment.last_deploy_date,

            # Location (nullable FK)
            # If no location exists, we treat the equipment as being
            # in the office.
            "location": equipment.location.name if equipment.location else "Office",
            "location_id": equipment.location_id if equipment.location else None,

            # Classification
            # classification is stored as a short code (e.g. 'F', 'P', 'N')
            # equipment_classification() converts it into a human-readable label
            "classification": equipment_classification(equipment.classification),
            "classification_id": equipment.classification,
        })

    # STATIC / ENUM-LIKE DATA
    # These classifications are not stored in a table and are used
    # primarily for UI rendering (dropdowns, labels, etc.).
    equipment_classifications = [
        {"name": "Fully Functional", "id": "F"},
        {"name": "Partially Functional", "id": "P"},
        {"name": "Not Functional", "id": "N"},
    ]

    # RESPONSE PAYLOAD
    # IMPORTANT DESIGN NOTE:
    # - Dropdowns must include unused rows
    # - New equipment may reference currently-unused models/types
    response = {
        # Inventory data (optimized via select_related)
        "equipment": equipment_list,

        # Lookup / metadata tables (complete datasets)
        "equipment_types": list(EquipmentType.objects.values()),
        "manufacturers": list(Manufacturer.objects.values()),
        "funding_sources": list(FundingSource.objects.values()),
        "equipment_models": list(EquipmentModel.objects.values()),

        # Stations formatted specifically for UI display
        "stations": [
            {"name": f"{s.name} - {s.code}", "id": s.id}
            for s in Station.objects.exclude(is_reference=True)
        ],

        # Static classification list
        "equipment_classifications": equipment_classifications,
    }

    return JsonResponse(response, status=status.HTTP_200_OK)



@require_http_methods(["POST"])
@wx_mapped_permission_required
def create_equipment(request):
    """
    Creates a new Equipment record.
    """

    # READ INPUT DATA
    equipment_type_id = request.GET.get("equipment_type")
    manufacturer_id = request.GET.get("manufacturer")
    funding_source_id = request.GET.get("funding_source")
    equipment_model_id = request.GET.get("model")
    serial_number = request.GET.get("serial_number")

    acquisition_date = request.GET.get("acquisition_date")
    first_deploy_date = request.GET.get("first_deploy_date")
    last_calibration_date = request.GET.get("last_calibration_date")
    next_calibration_date = request.GET.get("next_calibration_date")
    decommission_date = request.GET.get("decommission_date")
    last_deploy_date = request.GET.get("last_deploy_date")

    location_id = request.GET.get("location")
    classification = request.GET.get("classification")

    # BASIC VALIDATION (MINIMUM REQUIRED FIELDS)
    if not equipment_type_id or not serial_number:
        return JsonResponse(
            {"message": "equipment_type and serial_number are required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # CREATE EQUIPMENT
    try:
        equipment = Equipment.objects.create(
            # ForeignKeys assigned by *_id to avoid extra queries
            equipment_type_id=equipment_type_id,
            manufacturer_id=manufacturer_id,
            funding_source_id=funding_source_id,
            model_id=equipment_model_id,
            location_id=location_id,

            # Scalar fields
            serial_number=serial_number,
            acquisition_date=acquisition_date,
            first_deploy_date=first_deploy_date,
            last_calibration_date=last_calibration_date,
            next_calibration_date=next_calibration_date,
            decommission_date=decommission_date,
            last_deploy_date=last_deploy_date,
            classification=classification,

            # Timestamps should ideally be handled by the model:
            # created_at = auto_now_add
            # updated_at = auto_now
        )

    except IntegrityError:
        # DUPLICATE EQUIPMENT HANDLING
        # If we reach here, the database rejected the insert due to a
        # uniqueness violation.
        # This is safer and faster than doing a pre-check SELECT.
        return JsonResponse(
            {
                "message": (
                    "An equipment with this equipment type and serial number "
                    "already exists."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # SUCCESS RESPONSE
    return JsonResponse(
        {"equipment_id": equipment.id},
        status=status.HTTP_201_CREATED,
    )


@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_equipment(request):
    """
    Updates an existing Equipment record.
    """

    # READ INPUT DATA
    equipment_id = request.GET.get("equipment_id")
    equipment_type_id = request.GET.get("equipment_type")
    equipment_model_id = request.GET.get("model")
    manufacturer_id = request.GET.get("manufacturer")
    funding_source_id = request.GET.get("funding_source")
    serial_number = request.GET.get("serial_number")
    location_id = request.GET.get("location")

    # Optional date fields
    acquisition_date = request.GET.get("acquisition_date")
    first_deploy_date = request.GET.get("first_deploy_date")
    last_calibration_date = request.GET.get("last_calibration_date")
    next_calibration_date = request.GET.get("next_calibration_date")
    decommission_date = request.GET.get("decommission_date")
    last_deploy_date = request.GET.get("last_deploy_date")
    classification = request.GET.get("classification")

    # BASIC VALIDATION
    if not equipment_id:
        return JsonResponse(
            {"message": "equipment_id is required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # FETCH EQUIPMENT ONCE
    # We retrieve the target row exactly once.
    # If it does not exist, we fail immediately.
    try:
        equipment = Equipment.objects.get(id=equipment_id)
    except Equipment.DoesNotExist:
        return JsonResponse(
            {"message": "Equipment not found"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # UPDATE FIELDS
    # IMPORTANT:
    # - We do NOT check for duplicate (equipment_type, serial_number)
    # - The database enforces this via unique_together
    # - If a conflict exists, save() will raise IntegrityError
    equipment.equipment_type_id = equipment_type_id
    equipment.manufacturer_id = manufacturer_id
    equipment.funding_source_id = funding_source_id
    equipment.model_id = equipment_model_id
    equipment.location_id = location_id

    equipment.serial_number = serial_number
    equipment.acquisition_date = acquisition_date
    equipment.first_deploy_date = first_deploy_date
    equipment.last_calibration_date = last_calibration_date
    equipment.next_calibration_date = next_calibration_date
    equipment.decommission_date = decommission_date
    equipment.last_deploy_date = last_deploy_date
    equipment.classification = classification

    # SAVE (DB ENFORCES UNIQUENESS)
    try:
        equipment.save()

        # Audit / change tracking
        update_change_reason(
            equipment,
            "Source of change: Front end"
        )

    except IntegrityError:
        # This happens if (equipment_type, serial_number)
        # violates the unique_together constraint
        return JsonResponse(
            {
                "message": (
                    "Could not update. An equipment with this equipment type "
                    "and serial number already exists."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # SUCCESS RESPONSE
    return JsonResponse(
        {},
        status=status.HTTP_200_OK,
    )


@require_http_methods(["POST"])
@wx_mapped_permission_required
def delete_equipment(request):
    """
    Deletes an Equipment record unless it is protected by related records.
    """

    # READ INPUT DATA
    equipment_id = request.GET.get("equipment_id")

    # BASIC VALIDATION
    if not equipment_id:
        return JsonResponse(
            {"message": "equipment_id is required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # FETCH EQUIPMENT
    try:
        equipment = Equipment.objects.get(id=equipment_id)
    except Equipment.DoesNotExist:
        return JsonResponse(
            {"message": "Equipment not found"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # DELETE EQUIPMENT
    try:
        equipment.delete()
    except ProtectedError:
        return JsonResponse(
            {
                "message": (
                    "This equipment cannot be deleted because it is referenced "
                    "by one or more maintenance reports."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # SUCCESS RESPONSE
    return JsonResponse({}, status=status.HTTP_200_OK)


class get_maintenance_reports(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/maintenance_reports/maintenance_reports.html'


@require_http_methods(["PUT"])
@wx_mapped_permission_required
def get_maintenance_report_list(request):
    form_data = json.loads(request.body.decode())

    maintenance_reports = MaintenanceReport.objects.filter(visit_date__gte = form_data['start_date'], visit_date__lte = form_data['end_date'])

    response = {}
    response['maintenance_report_list'] = []

    for maintenance_report in maintenance_reports:
        if maintenance_report.status != '-':
            station, station_profile, technician, visit_type = get_maintenance_report_obj(maintenance_report)

            if maintenance_report.status == 'A':
                maintenance_report_status = 'Approved'
            elif maintenance_report.status == 'P':
                maintenance_report_status = 'Published'
            else:
                maintenance_report_status = 'Draft'

            maintenance_report_object = {
                'maintenance_report_id': maintenance_report.id,
                'station_name': station.name,
                'station_profile': station_profile.name,
                'station_type': 'Automatic' if station.is_automatic else 'Manual',
                'visit_date': maintenance_report.visit_date,
                'next_visit_date': maintenance_report.next_visit_date,
                'technician': technician.name,
                'type_of_visit': visit_type.name,
                'status': maintenance_report_status,
                'station_offset': tasks.convert_offset_min_to_hrs(station.utc_offset_minutes),
            }

            response['maintenance_report_list'].append(maintenance_report_object)

    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["GET"]) # Update maintenance report from existing report
@wx_mapped_permission_required
def update_maintenance_report(request, id):
    maintenance_report = MaintenanceReport.objects.get(id=id)
    if maintenance_report.status == 'A':
        response={'message': "Approved reports can not be editable."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)
    elif maintenance_report.status == '-':
        response={'message': "This report is deleated."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    template = loader.get_template('wx/maintenance_reports/new_report.html')

    context = {}
    context['station_list'] = Station.objects.select_related('profile').exclude(is_reference=True)

    context['visit_type_list'] = VisitType.objects.all()
    context['technician_list'] = Technician.objects.all()

    context['maintenance_report_id'] = id

    return HttpResponse(template.render(context, request))



@transaction.atomic
@require_http_methods(["PUT"])
@wx_mapped_permission_required
def delete_maintenance_report(request, id):
    maintenance_report = get_object_or_404(MaintenanceReport, id=id)

    # 1. Collect all equipment affected by this report BEFORE delete.
    affected_equipment = {}

    # Store each equipment's current last_deploy_date before the report is deleted.
    # This protects the value from being erased during recalculation.
    previous_last_deploy_dates = {}

    maintenance_report_equipments = MaintenanceReportEquipment.objects.filter(
        maintenance_report=maintenance_report
    ).select_related('new_equipment', 'old_equipment')

    for mre in maintenance_report_equipments:
        if mre.new_equipment is not None:
            affected_equipment[mre.new_equipment.id] = mre.new_equipment

            # Remember the existing last_deploy_date before delete/recalculation.
            previous_last_deploy_dates[mre.new_equipment.id] = mre.new_equipment.last_deploy_date

        if mre.old_equipment is not None:
            affected_equipment[mre.old_equipment.id] = mre.old_equipment

            # Remember the existing last_deploy_date before delete/recalculation.
            previous_last_deploy_dates[mre.old_equipment.id] = mre.old_equipment.last_deploy_date

    # 2. Delete the maintenance report.
    #    This will also cascade-delete related MaintenanceReportEquipment rows.
    maintenance_report.delete()

    # 3. Recalculate all affected equipment from remaining history.
    for equipment in affected_equipment.values():
        recalculate_equipment_from_history(equipment)

        # If recalculation erased last_deploy_date, restore the value that existed
        # before the maintenance report was deleted.
        #
        # This keeps delete from wiping out last_deploy_date.
        previous_last_deploy_date = previous_last_deploy_dates.get(equipment.id)

        if equipment.last_deploy_date is None and previous_last_deploy_date is not None:
            equipment.last_deploy_date = previous_last_deploy_date
            equipment.save(update_fields=['last_deploy_date'])

        update_change_reason(
            equipment,
            f"Source of change: Maintenance Report delete {id}"
        )

    return JsonResponse(
        {"detail": "Maintenance report deleted successfully."},
        status=status.HTTP_200_OK
    )



@require_http_methods(["PUT"])
@wx_mapped_permission_required
def approve_maintenance_report(request, id):

    maintenance_report = MaintenanceReport.objects.get(id=id)
    maintenance_report.status = 'A'
    maintenance_report.save()

    response={}
    return JsonResponse(response, status=status.HTTP_200_OK)    


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_maintenance_report_view(request, id, source): # Maintenance report view
    template = loader.get_template('wx/maintenance_reports/view_report.html')

    maintenance_report = MaintenanceReport.objects.get(id=id)

    station = Station.objects.filter(pk=maintenance_report.station_id).exclude(is_reference=True).first()
    profile = StationProfile.objects.get(pk=station.profile_id)
    responsible_technician = Technician.objects.get(pk=maintenance_report.responsible_technician_id)
    visit_type = VisitType.objects.get(pk=maintenance_report.visit_type_id)

    maintenance_report_station_equipments = MaintenanceReportEquipment.objects.filter(maintenance_report_id=maintenance_report.id)

    maintenance_report_station_equipment_list = []

    for maintenance_report_station_equipment in maintenance_report_station_equipments:
        new_equipment_id =  maintenance_report_station_equipment.new_equipment_id

        # if the new_equipment_id is null (meaning it the equipment has been removed) skip execution
        if not new_equipment_id:
            continue

        new_equipment = Equipment.objects.get(id=new_equipment_id)

        dictionary = {'condition': maintenance_report_station_equipment.condition,
                      'component_classification': maintenance_report_station_equipment.classification,
                      'name': ' '.join([new_equipment.model.name, new_equipment.serial_number]),
                      'model': new_equipment.model.name,
                      'serial': new_equipment.serial_number,
                      'manufacturer': new_equipment.manufacturer.name,
                      'type': new_equipment.equipment_type.name
                     }
        maintenance_report_station_equipment_list.append(dictionary)

    other_technicians_ids = [maintenance_report.other_technician_1_id,
                             maintenance_report.other_technician_2_id,
                             maintenance_report.other_technician_3_id]
    other_technicians = []
    for other_technician_id in other_technicians_ids:
        if other_technician_id:
            other_technician = Technician.objects.get(id=other_technician_id)
            other_technicians.append(other_technician.name)

    other_technicians = ", ".join(other_technicians)


    context = {}

    if source == 0:
        context['source'] = 'edit'
    else:
        context['source'] = 'list'

    context['visit_summary_information'] = {
        "report_number": maintenance_report.id,
        "responsible_technician": responsible_technician.name,
        "date_of_visit": maintenance_report.visit_date,
        "date_of_next_visit": maintenance_report.next_visit_date,
        "start_time": maintenance_report.initial_time,
        "other_technicians": other_technicians,
        "end_time": maintenance_report.end_time,
        "type_of_visit": visit_type.name,
        "station_on_arrival_conditions": maintenance_report.station_on_arrival_conditions,
        "current_visit_summary": maintenance_report.current_visit_summary,
        "next_visit_summary": maintenance_report.next_visit_summary,
        "maintenance_report_status": maintenance_report.status,
    }

    context['station_information'] = {
        "station_name": station.name,
        "station_host_name": "---",
        "station_ID": station.code,
        "wigos_ID": station.wigos,
        "station_type": 'Automatic' if station.is_automatic else 'Manual',
        "station_profile": profile.name,
        "latitude": station.latitude,
        "elevation": station.elevation,
        "longitude": station.longitude,
        "admin_region": station.region.name,
        "transmission_type": "---",
        "transmission_ID": "---",
        "transmission_interval": "---",
        "measurement_interval": "---",
        "data_of_first_operation": station.begin_date,
        "data_of_relocation": station.relocation_date,
    }

    context['contact_information'] = maintenance_report.contacts  

    context['equipment_records'] = maintenance_report_station_equipment_list

    logo_path = os.path.join(get_static_assets_dir(), "images/org_logo.png")
    context["org_logo_mtime"] = int(os.path.getmtime(logo_path)) if os.path.exists(logo_path) else 1

    return HttpResponse(template.render(context, request))


def get_ckeditor_config():
    ckeditor_config = {
        'toolbar': [
                ['Bold', 'Italic', 'Font'],
                ['Format', 'Styles', 'TextColor', 'BGColor', 'RemoveFormat'],
                ['JustifyLeft','JustifyCenter','JustifyRight','JustifyBlock', 'Indent', 'Outdent'],
                ['HorizontalRule', 'BulletedList'],
                ['Blockquote', 'Source', 'Link', 'Unlink', 'Image', 'Table', 'Print']
            ],
        'removeButtons': 'Image',
        'extraAllowedContent' : 'img(*){*}[*]',              
        'editorplaceholder': 'Description of station upon arribal:',
        'language': 'en',            
    }
    return ckeditor_config


def get_maintenance_report_obj(maintenance_report):
    station = Station.objects.get(id=maintenance_report.station_id)
    station_profile = StationProfile.objects.get(id=station.profile_id)
    technician = Technician.objects.get(id=maintenance_report.responsible_technician_id)
    visit_type = VisitType.objects.get(id=maintenance_report.visit_type_id)

    return station, station_profile, technician, visit_type


@method_decorator(wx_mapped_permission_required, name="dispatch")
class get_maintenance_report_form(LoginRequiredMixin, TemplateView):
    template_name = 'wx/maintenance_reports/new_report.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_list'] = Station.objects.select_related('profile').filter(profile__isnull=False).exclude(is_reference=True)
        context['visit_type_list'] = VisitType.objects.all()
        context['technician_list'] = Technician.objects.all()

        return context


def get_station_contacts(station_id):
    maintenance_report_list = MaintenanceReport.objects.filter(station_id=station_id).order_by('visit_date')

    for maintenance_report in maintenance_report_list:
        if maintenance_report.contacts != '':
            return maintenance_report.contacts

    return None


def get_maintenance_report_equipment_data(maintenance_report, equipment_type, equipment_order):
    equipment_data = {
        'active_tab': 0,
        'old_equipment_id': None,
        'old_equipment_name': None,
        'new_equipment_id': None,
        'new_equipment_name': None,
        'condition': equipment_type.report_template,
        'classification': "F",
        'ckeditor_config': get_ckeditor_config()
    }

    try:
        maintenancereport_equipment = MaintenanceReportEquipment.objects.get(
                                        maintenance_report_id=maintenance_report.id,
                                        equipment_type_id=equipment_type.id,
                                        equipment_order=equipment_order)

        equipment_data['old_equipment_id'] = maintenancereport_equipment.old_equipment_id
        equipment_data['new_equipment_id'] = maintenancereport_equipment.new_equipment_id
        equipment_data['condition'] = maintenancereport_equipment.condition
        equipment_data['classification'] = maintenancereport_equipment.classification

        if maintenancereport_equipment.old_equipment_id:
            equipment = Equipment.objects.get(id=maintenancereport_equipment.old_equipment_id)
            equipment_data['old_equipment_name'] = ' '.join([equipment.model.name, equipment.serial_number]) 

        if maintenancereport_equipment.new_equipment_id:
            equipment = Equipment.objects.get(id=maintenancereport_equipment.new_equipment_id)
            equipment_data['new_equipment_name'] = ' '.join([equipment.model.name, equipment.serial_number]) 
    except ObjectDoesNotExist:
        pass

    equipment_data['active_tab'] = get_acitve_tab(equipment_data['old_equipment_id'], equipment_data['new_equipment_id'])

    return equipment_data


def get_available_equipments(equipment_type_id, station):
    equipments = Equipment.objects.filter(equipment_type_id=equipment_type_id)

    available_equipments = []

    for equipment in equipments:
        if is_equipment_available(equipment, station):
            available_equipments.append({'id': equipment.id, 'name': ' '.join([equipment.model.name, equipment.serial_number])})

    return available_equipments


def get_maintenance_report_equipment_types(maintenance_report):
    station = Station.objects.get(id=maintenance_report.station_id)

    station_profile_equipment_types = StationProfileEquipmentType.objects.filter(
        station_profile=station.profile_id
    ).order_by('equipment_type_order')

    equipment_type_ids = list(
        station_profile_equipment_types.values_list('equipment_type_id', flat=True)
    )

    equipment_types = EquipmentType.objects.filter(
        id__in=equipment_type_ids
    ).order_by(
        Case(
            *[When(id=pk, then=pos) for pos, pk in enumerate(equipment_type_ids)],
            output_field=IntegerField(),
        )
    )

    equipment_type_list = []

    for equipment_type in equipment_types:
        dictionary = {'key':equipment_type.id,
                      'id':equipment_type.id,
                      'name': equipment_type.name,
                      'available_equipments': get_available_equipments(equipment_type.id, station),
                      'primary_equipment': get_maintenance_report_equipment_data(maintenance_report, equipment_type, 'P'),
                      'secondary_equipment': get_maintenance_report_equipment_data(maintenance_report, equipment_type, 'S'),
                      }

        equipment_type_list.append(dictionary)

    return equipment_type_list


def get_last_maintenance_report(maintenance_report):
    station_id = maintenance_report.station_id
    visit_date = maintenance_report.visit_date

    try:
        return MaintenanceReport.objects.filter(station_id=station_id,visit_date__lt=visit_date).latest('visit_date')
    except ObjectDoesNotExist:
        return None

    return last_maintenance_report    


def copy_last_maintenance_report_equipments(maintenance_report):
    last_maintenance_report = get_last_maintenance_report(maintenance_report)

    if last_maintenance_report:
        last_maintenance_report_equipments = MaintenanceReportEquipment.objects.filter(maintenance_report=last_maintenance_report)
        for maintenance_report_equipment in last_maintenance_report_equipments:
            now = datetime.datetime.now()

            # if no new equipment, then skip execution
            if not maintenance_report_equipment.new_equipment_id:
                continue

            equipment = Equipment.objects.get(id=maintenance_report_equipment.new_equipment_id)
            equipment_type = EquipmentType.objects.get(id=equipment.equipment_type_id)

            created_object = MaintenanceReportEquipment.objects.create(
                                created_at = now,
                                updated_at = now,                
                                maintenance_report = maintenance_report,
                                equipment_type = equipment_type,
                                equipment_order = maintenance_report_equipment.equipment_order,
                                old_equipment = equipment,
                                new_equipment = equipment,
                                condition = equipment_type.report_template,
                                classification = equipment.classification,
                            )

def get_acitve_tab(old_equipment_id, new_equipment_id):
    if old_equipment_id is None:
        return 0 #Add
    elif new_equipment_id is None:
        return 2 #Remove
    elif old_equipment_id != new_equipment_id:
        return 1 #Change
    else:
        return 0 #Update



def get_equipment_last_location(maintenance_report, equipment):
    """
    Determine the last known location of equipment BEFORE the given maintenance report.

    Logic:
    - Look at the most recent "new_equipment" event (deployment)
    - Look at the most recent "old_equipment" event (removal)
    - Whichever event is more recent determines the current state:

        - If latest event is "new_equipment" -> equipment is at that station
        - If latest event is "old_equipment" -> equipment is not currently deployed anywhere (return None)

    Note:
    - Exclude the current maintenance report to avoid self-referencing.
    """

    # Latest deployment event (equipment installed somewhere)
    latest_new = (
        MaintenanceReportEquipment.objects
        .filter(new_equipment_id=equipment.id)
        .exclude(maintenance_report_id=maintenance_report.id)
        # Order by newest first, with tie-breakers
        .order_by('-maintenance_report__visit_date', '-maintenance_report_id', '-id')
        .first()
    )

    # Latest removal event (equipment removed from somewhere)
    latest_old = (
        MaintenanceReportEquipment.objects
        .filter(old_equipment_id=equipment.id)
        .exclude(maintenance_report_id=maintenance_report.id)
        .order_by('-maintenance_report__visit_date', '-maintenance_report_id', '-id')
        .first()
    )

    # Case 1: Both deployment and removal events exist
    if latest_new and latest_old:
        new_date = latest_new.maintenance_report.visit_date
        old_date = latest_old.maintenance_report.visit_date

        # If deployment is more recent -> equipment is at that station
        if new_date > old_date:
            return latest_new.maintenance_report.station

        # If removal is more recent -> equipment is not deployed anywhere
        if old_date > new_date:
            return None

        # If same date, break tie using report ID (higher ID = later entry)
        if latest_new.maintenance_report_id > latest_old.maintenance_report_id:
            return latest_new.maintenance_report.station

        return None

    # Case 2: Only deployment exists -> equipment is at that station
    if latest_new:
        return latest_new.maintenance_report.station

    # Case 3: Only removal exists -> equipment is not deployed anywhere
    if latest_old:
        return None

    # Case 4: No history at all -> never deployed
    return None



def recalculate_equipment_from_history(equipment):
    """
    Rebuild the current Equipment state from MaintenanceReportEquipment history.

    Rules:
    - first_deploy_date:
        Sticky field. Only initialize it if currently empty.
    - last_deploy_date:
        The most recent maintenance report visit_date after the first deployment
        where this equipment was assigned again in a real deployment event.
    - location:
        Current station where the equipment is deployed, or None if not deployed.
    - classification:
        Last known classification from the latest row where this equipment is
        present as the assigned equipment.
    """

    rows = list(
        MaintenanceReportEquipment.objects
        .filter(
            Q(new_equipment_id=equipment.id) | Q(old_equipment_id=equipment.id)
        )
        .select_related('maintenance_report', 'maintenance_report__station')
        .order_by(
            'maintenance_report__visit_date',
            'maintenance_report__initial_time',
            'maintenance_report_id',
            'id',
        )
    )

    calculated_first_deploy_date = None
    calculated_last_deploy_date = None
    current_location = None
    current_classification = equipment.classification

    # This is the key fix:
    # if the equipment already has a first_deploy_date stored,
    # then any later real deployment should be allowed to set last_deploy_date
    had_prior_deployment = equipment.first_deploy_date is not None

    for row in rows:
        report = row.maintenance_report
        station = report.station

        is_old = row.old_equipment_id == equipment.id
        is_new = row.new_equipment_id == equipment.id

        # --------------------------------------------------------
        # Case A: Update row
        # old_equipment == new_equipment == this equipment
        #
        # Same equipment remains assigned. Do not treat as redeployment.
        # --------------------------------------------------------
        if is_old and is_new:
            if calculated_first_deploy_date is None:
                calculated_first_deploy_date = report.visit_date

            current_location = station

            if row.classification is not None:
                current_classification = row.classification

        # --------------------------------------------------------
        # Case B: Real deployment / reassignment row
        # new_equipment == this equipment, old_equipment is null/different
        # --------------------------------------------------------
        elif is_new:
            if calculated_first_deploy_date is None:
                calculated_first_deploy_date = report.visit_date

                # If the equipment already had a stored first_deploy_date,
                # then this is not its first-ever deployment in business terms.
                # Treat it as a later deployment and update last_deploy_date.
                if had_prior_deployment and equipment.first_deploy_date != report.visit_date:
                    calculated_last_deploy_date = report.visit_date
            else:
                # Any later real deployment in the rebuilt history updates last_deploy_date
                calculated_last_deploy_date = report.visit_date

            current_location = station

            if row.classification is not None:
                current_classification = row.classification

        # --------------------------------------------------------
        # Case C: Removal row
        # old_equipment == this equipment, new_equipment is null/different
        # --------------------------------------------------------
        elif is_old:
            if current_location == station:
                current_location = None

    update_fields = []

    # Sticky first deploy date
    if equipment.first_deploy_date is None and calculated_first_deploy_date is not None:
        equipment.first_deploy_date = calculated_first_deploy_date
        update_fields.append('first_deploy_date')

    if equipment.last_deploy_date != calculated_last_deploy_date:
        equipment.last_deploy_date = calculated_last_deploy_date
        update_fields.append('last_deploy_date')

    if equipment.location != current_location:
        equipment.location = current_location
        update_fields.append('location')

    if equipment.classification != current_classification:
        equipment.classification = current_classification
        update_fields.append('classification')

    if update_fields:
        equipment.save(update_fields=update_fields)



def update_maintenance_report_equipment_type(maintenance_report, equipment_type, equipment_order, equipment_data):
    """
    Create, update, or delete a MaintenanceReportEquipment row for a given
    maintenance report / equipment type / equipment order combination.

    Key behavior:
    - Handles create, update, and delete of the row
    - Tracks BOTH previous and new equipment involved
    - After any change, recalculates ALL affected equipment from history
      to ensure location and deployment dates are correct

    This avoids stale state when:
    - equipment is removed
    - equipment is swapped
    - a row is deleted
    """

    # 1. Resolve incoming equipment objects from IDs
    new_equipment = None
    old_equipment = None

    if equipment_data.get('new_equipment_id'):
        new_equipment = Equipment.objects.get(id=equipment_data['new_equipment_id'])

    if equipment_data.get('old_equipment_id'):
        old_equipment = Equipment.objects.get(id=equipment_data['old_equipment_id'])

    condition = equipment_data.get('condition')
    classification = equipment_data.get('classification')

    # 2. Determine if this is a delete case
    #    (no equipment provided → row should not exist)
    delete_case = old_equipment is None and new_equipment is None

    # 3. Track PREVIOUS equipment before modifying the row
    #    (important for recalculation later)
    previous_old_equipment = None
    previous_new_equipment = None

    # This will be used when the row previously had a new_equipment,
    # but the incoming update removes it by setting new_equipment to None.
    removed_new_equipment = None

    try:
        # Try to fetch existing row
        maintenance_report_equipment = MaintenanceReportEquipment.objects.get(
            maintenance_report=maintenance_report,
            equipment_type_id=equipment_type.id,
            equipment_order=equipment_order,
        )

        # Capture previous state BEFORE making changes
        previous_old_equipment = maintenance_report_equipment.old_equipment
        previous_new_equipment = maintenance_report_equipment.new_equipment

        # If the existing row had a new_equipment, but the incoming update
        # has no new_equipment, then that previous new_equipment was removed.
        #
        # Example:
        #   before update:
        #       previous_new_equipment = Equipment A
        #
        #   incoming update:
        #       new_equipment = None
        #
        #   meaning:
        #       Equipment A was removed.
        if previous_new_equipment is not None and new_equipment is None:
            removed_new_equipment = previous_new_equipment

        # 4. Handle DELETE
        if delete_case:
            # Row is no longer needed → remove it
            maintenance_report_equipment.delete()

        # 5. Handle UPDATE
        else:
            maintenance_report_equipment.condition = condition
            maintenance_report_equipment.classification = classification
            maintenance_report_equipment.old_equipment = old_equipment
            maintenance_report_equipment.new_equipment = new_equipment
            maintenance_report_equipment.save()

    except ObjectDoesNotExist:

        # 6. Handle CREATE
        if delete_case:
            # Nothing exists and nothing needs to exist → do nothing
            return

        if new_equipment is not None:
            # Create a new row
            maintenance_report_equipment = MaintenanceReportEquipment.objects.create(
                maintenance_report=maintenance_report,
                equipment_type=equipment_type,
                equipment_order=equipment_order,
                condition=condition,
                classification=classification,
                new_equipment=new_equipment,
                old_equipment=old_equipment,
            )
        else:
            # Unexpected state:
            # no existing row and no new equipment to create one
            logger.error(
                "Error updating maintenance report equipment: "
                "no existing row found and no new equipment provided. "
                f"maintenance_report_id={maintenance_report.id}, "
                f"equipment_type_id={equipment_type.id}, "
                f"equipment_order={equipment_order}, "
                f"old_equipment_id={getattr(old_equipment, 'id', None)}, "
                f"new_equipment_id={getattr(new_equipment, 'id', None)}"
            )
            return

    # 7. Collect ALL equipment affected by this change
    #    (both before and after state)
    affected_equipment = {
        eq.id: eq
        for eq in [
            previous_old_equipment,
            previous_new_equipment,
            old_equipment,
            new_equipment,
        ]
        if eq is not None
    }

    # 8. Recalculate each equipment from history
    for eq in affected_equipment.values():
        # This ensures:
        # - location is correct
        # - first_deploy_date is correct
        # - last_deploy_date is correct
        recalculate_equipment_from_history(eq)

        # If this was the previous new_equipment and it was removed,
        # force its last deployed date to this maintenance report visit date.
        #
        # Use the correct field name from your Equipment model.
        # If your model field is last_deploy_date, keep this.
        # If your model field is last_deploy_date, change it below.
        if removed_new_equipment is not None and eq.id == removed_new_equipment.id:
            eq.last_deploy_date = maintenance_report.visit_date
            eq.save(update_fields=["last_deploy_date"])

        # Record audit trail for traceability
        update_change_reason(
            eq,
            f"Source of change: Maintenance Report {maintenance_report.id}, "
            f"{maintenance_report.station.name} - {maintenance_report.visit_date}"
        )



@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_maintenance_report_equipment_type_data(request):
    form_data = json.loads(request.body.decode())

    maintenance_report_id = form_data['maintenance_report_id'] 
    equipment_type_id = form_data['equipment_type_id'] 
    equipment_order = form_data['equipment_order']
    
    if isinstance(equipment_order, tuple):
        equipment_order = equipment_order[0]
    elif not isinstance(equipment_order, str):
        logger.error("Error in equipment order during maintenance report equipment update")
    equipment_data = {
        'new_equipment_id': form_data['new_equipment_id'], 
        'old_equipment_id': form_data['old_equipment_id'], 
        'condition': form_data['condition'], 
        'classification': form_data['classification'], 
    }

    maintenance_report = MaintenanceReport.objects.get(id=maintenance_report_id)
    equipment_type = EquipmentType.objects.get(id=equipment_type_id)

    update_maintenance_report_equipment_type(maintenance_report, equipment_type, equipment_order, equipment_data)
    
    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["POST"]) # Create maintenance report from sratch
@wx_mapped_permission_required
def create_maintenance_report(request):
    now = datetime.datetime.now()
    form_data = json.loads(request.body.decode())

    station = Station.objects.get(id=form_data['station_id'])
    if not StationProfileEquipmentType.objects.filter(station_profile=station.profile):
        response = {"message": f"Station profile {station.profile.name} is not associated with any equipment type."}        
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)


    # Check if a maintenance report with status '-' exists and hard delete it
    maintenance_report = MaintenanceReport.objects.filter(station_id=form_data['station_id'], visit_date=form_data['visit_date'], status='-').first()
    if maintenance_report:
        maintenance_report.delete()

    # Check if a previous maintenance report is not approved
    maintenance_report = MaintenanceReport.objects.filter(station_id=form_data['station_id']).exclude(status__in=['A', '-']).first()
    if maintenance_report:
        response = {"message": f"Previous maintenance reports of {station.name} - {station.code} require approval to create a new one."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    # Check if a more recent maintenance report exists
    maintenance_report = MaintenanceReport.objects.filter(station_id=form_data['station_id'], visit_date__gt=form_data['visit_date']).first()
    if maintenance_report:
        response = {"message": "A more recent maintenance report already exists, and the new report must be the latest."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    # Create a new maintenance report if it doesn't already exist
    try:
        maintenance_report = MaintenanceReport.objects.get(station_id=form_data['station_id'], visit_date=form_data['visit_date'])
        response = {"message": "Maintenance report already exists for chosen station and date."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)
    except ObjectDoesNotExist:
        maintenance_report = MaintenanceReport.objects.create(
            created_at=now,
            updated_at=now,
            station_id=form_data['station_id'],
            responsible_technician_id=form_data['responsible_technician_id'],
            visit_type_id=form_data['visit_type_id'],
            visit_date=form_data['visit_date'],
            initial_time=form_data['initial_time'],
            contacts=get_station_contacts(form_data['station_id']),
        )

        copy_last_maintenance_report_equipments(maintenance_report)

        response = {"maintenance_report_id": maintenance_report.id}
        return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["GET"]) # Ok
@wx_mapped_permission_required
def get_maintenance_report(request, id):
    maintenance_report = MaintenanceReport.objects.get(id=id)

    station, station_profile, technician, visit_type = get_maintenance_report_obj(maintenance_report)

    response = {}
    response['station_information'] = {
        "station_name": station.name,
        "station_host_name": "---",
        "station_ID": station.code,
        "wigos_ID": station.wigos,
        "station_type": 'Automatic' if station.is_automatic else 'Manual',
        "station_profile": station_profile.name,
        "latitude": station.latitude,
        "elevation": station.elevation,
        "longitude": station.longitude,
        "admin_region": station.region.name,
        "transmission_type": "---",
        "transmission_ID": "---",
        "transmission_interval": "---",
        "measurement_interval": "---",
        "data_of_first_operation": station.begin_date,
        "data_of_relocation": station.relocation_date,
    }

    response["station_id"] = station.id
    response["responsible_technician"] = technician.name
    response["responsible_technician_id"] = maintenance_report.responsible_technician_id
    response["visit_date"] = maintenance_report.visit_date
    response["next_visit_date"] = maintenance_report.next_visit_date
    response["initial_time"] = maintenance_report.initial_time
    response["end_time"] = maintenance_report.end_time
    response["visit_type"] = visit_type.name
    response["visit_type_id"] = visit_type.id
    response["station_on_arrival_conditions"] = maintenance_report.station_on_arrival_conditions
    response["current_visit_summary"] = maintenance_report.current_visit_summary
    response["next_visit_summary"] = maintenance_report.next_visit_summary
    response["other_technician_1"] = maintenance_report.other_technician_1_id
    response["other_technician_2"] = maintenance_report.other_technician_2_id
    response["other_technician_3"] = maintenance_report.other_technician_3_id

    response['contacts'] = maintenance_report.contacts  
    response['equipment_types'] = get_maintenance_report_equipment_types(maintenance_report)
    response['steps'] = len(response['equipment_types'])

    if maintenance_report.data_logger_file_name is None:
        response['data_logger_file_name'] = "Upload latest data logger program"
    else:
        response['data_logger_file_name'] = maintenance_report.data_logger_file_name

    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["PUT"]) # Ok
@wx_mapped_permission_required
def update_maintenance_report_condition(request, id):
    now = datetime.datetime.now()

    maintenance_report = MaintenanceReport.objects.get(id=id)
    
    form_data = json.loads(request.body.decode())
    
    maintenance_report.station_on_arrival_conditions = form_data['conditions']

    maintenance_report.updated_at = now
    maintenance_report.save()

    response={}

    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["PUT"]) # Ok
@wx_mapped_permission_required
def update_maintenance_report_contacts(request, id):
    now = datetime.datetime.now()

    maintenance_report = MaintenanceReport.objects.get(id=id)

    form_data = json.loads(request.body.decode())

    maintenance_report.contacts = form_data['contacts']

    maintenance_report.updated_at = now
    maintenance_report.save()

    response={}

    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["POST"]) # Ok
@wx_mapped_permission_required
def update_maintenance_report_datalogger(request, id):
    # print(request.FILES)
    if 'data_logger_file' in request.FILES:
        maintenance_report = MaintenanceReport.objects.get(id=id)

        data_logger_file = request.FILES['data_logger_file'].file
        data_logger_file_name = str(request.FILES['data_logger_file'])
        data_logger_file_content = b64encode(data_logger_file.read()).decode('utf-8')

        maintenance_report.data_logger_file = data_logger_file_content
        maintenance_report.data_logger_file_name = data_logger_file_name
        maintenance_report.updated_at = datetime.datetime.now()
        maintenance_report.save()

        response = {'data_logger_file_name', data_logger_file_name}

        return JsonResponse(response, status=status.HTTP_200_OK)

    # print("Data logger file not uploaded.")
    response={'message': "Data logger file not uploaded."}
    return JsonResponse(response, status=status.HTTP_206_PARTIAL_CONTENT)


@require_http_methods(["PUT"]) # Ok
@wx_mapped_permission_required
def update_maintenance_report_summary(request, id):
    now = datetime.datetime.now()

    maintenance_report = MaintenanceReport.objects.get(id=id)

    form_data = json.loads(request.body.decode())

    if form_data['other_technician_1']:
        other_technician_1 = Technician.objects.get(id=form_data['other_technician_1'])
    else:
        other_technician_1 = None

    if form_data['other_technician_2']:
        other_technician_2 = Technician.objects.get(id=form_data['other_technician_2'])
    else:
        other_technician_2 = None

    if form_data['other_technician_3']:
        other_technician_3 = Technician.objects.get(id=form_data['other_technician_3'])    
    else:
        other_technician_3 = None

    maintenance_report.other_technician_1 = other_technician_1
    maintenance_report.other_technician_2 = other_technician_2
    maintenance_report.other_technician_3 = other_technician_3
    maintenance_report.next_visit_date = form_data['next_visit_date']
    maintenance_report.end_time = form_data['end_time']
    maintenance_report.current_visit_summary = form_data['current_visit_summary']
    maintenance_report.next_visit_summary = form_data['next_visit_summary']
    maintenance_report.status = form_data['status']

    maintenance_report.updated_at = now
    maintenance_report.save()

    response={}

    return JsonResponse(response, status=status.HTTP_200_OK)


@api_view(['GET'])
def raw_data_last_24h(request, station_id):
    station = Station.objects.get(pk=station_id)
    response_dict = {}

    query = f"""
        WITH data AS (
            SELECT to_char((datetime + interval '{station.utc_offset_minutes} minutes') at time zone 'utc', 'YYYY-MM-DD HH24:MI:SS') as datetime,
                   measured,
                   variable_id
            FROM raw_data
            WHERE station_id=%s
              AND datetime >= now() - '1 day'::interval
              AND measured != {settings.MISSING_VALUE})
        SELECT datetime,
               var.name,
               var.symbol,
               unit.name,
               unit.symbol,
               measured
        FROM data
            INNER JOIN wx_variable var ON variable_id=var.id
            LEFT JOIN wx_unit unit ON var.unit_id=unit.id
        ORDER BY datetime, var.name
    """

    with connection.cursor() as cursor:

        cursor.execute(query, [station.id])

        rows = cursor.fetchall()

        for row in rows:

            if row[0] not in response_dict.keys():
                response_dict[row[0]] = []

            obj = {
                'value': row[5],
                'variable': {
                    'name': row[1],
                    'symbol': row[2],
                    'unit_name': row[3],
                    'unit_symbol': row[4]
                }
            }
            response_dict[row[0]].append(obj)

    return JsonResponse(response_dict)


class StationsMapView(LoginRequiredMixin, TemplateView):
    template_name = "wx/station_map.html"


@method_decorator(wx_mapped_permission_required, name="dispatch")
class StationMetadataView(LoginRequiredMixin, TemplateView):
    template_name = "wx/station_metadata.html"
    model = Station
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_name'] = Station.objects.exclude(is_reference=True).values('pk', 'name')  # Fetch only pk and name

        context['is_metadata'] = True

        return context

@api_view(['GET'])
def latest_data(request, variable_id):
    result = []

    query = """
        SELECT CASE WHEN var.variable_type ilike 'code' THEN latest.last_data_code ELSE latest.last_data_value::varchar END as value,
               sta.longitude,
               sta.latitude,
               unit.symbol
        FROM wx_stationvariable latest
        INNER JOIN wx_variable var ON latest.variable_id=var.id
        INNER JOIN wx_station sta ON latest.station_id=sta.id
        LEFT JOIN wx_unit unit ON var.unit_id=unit.id
        WHERE latest.variable_id=%s 
          AND latest.last_data_value is not null
          AND latest.last_data_datetime = ( SELECT MAX(most_recent.last_data_datetime)
                                            FROM wx_stationvariable most_recent
                                            WHERE most_recent.station_id=latest.station_id 
                                                AND most_recent.last_data_value is not null)
        """

    with connection.cursor() as cursor:
        cursor.execute(query, [variable_id])

        rows = cursor.fetchall()

        for row in rows:
            obj = {
                'value': row[0],
                'longitude': row[1],
                'latitude': row[2],
                'symbol': row[3],
            }

            result.append(obj)

    return Response(result, status=status.HTTP_200_OK)


class StationImageViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    parser_class = (FileUploadParser,)
    queryset = StationImage.objects.all()
    serializer_class = serializers.StationImageSerializer

    def get_queryset(self):
        station_id = self.request.query_params.get('station_id', None)

        queryset = StationImage.objects.all()

        if station_id is not None:
            queryset = queryset.filter(station__id=station_id)

        return queryset


class StationFileViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    parser_class = (FileUploadParser,)
    queryset = StationFile.objects.all()
    serializer_class = serializers.StationFileSerializer

    def get_queryset(self):
        station_id = self.request.query_params.get('station_id', None)

        queryset = StationFile.objects.all()

        if station_id is not None:
            queryset = queryset.filter(station__id=station_id)

        return queryset


class ExtremesMeansView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = 'wx/products/extremes_means.html'
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['station_list'] = Station.objects.exclude(is_reference=True).values('id', 'name', 'code')

        return context



def get_months():
    months = {
      1: 'January',
      2: 'February',
      3: 'March',
      4: 'April',
      5: 'May',
      6: 'June',
      7: 'July',
      8: 'August',
      9: 'September',
      10: 'October',
      11: 'November',
      12: 'December',
    }

    return months


def get_interval_in_seconds(interval_id):
    if interval_id is None:
        return None
    interval = Interval.objects.get(id=int(interval_id))
    return interval.seconds


@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_reference_station(request):
    station_id = request.GET.get('station_id', None)
    new_reference_station_id = request.GET.get('new_reference_station_id', None)

    station = Station.objects.get(id=station_id)
    station.reference_station_id = new_reference_station_id
    station.save()

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)



@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_global_threshold(request):
    qc_method = request.GET.get('qc_method', None)
    is_automatic = request.GET.get('is_automatic', None)
    variable_name = request.GET.get('variable_name', None)
    variable = Variable.objects.get(name=variable_name)

    is_automatic = is_automatic == "true"

    if qc_method=='range':
        range_min = request.GET.get('range_min', None)    
        range_max = request.GET.get('range_max', None)

        if is_automatic:
            variable.range_min_hourly = range_min
            variable.range_max_hourly = range_max
        else:
            variable.range_min = range_min
            variable.range_max = range_max

    elif qc_method=='step':
        step = request.GET.get('step', None)

        if is_automatic:
            variable.step_hourly = step
        else:
            variable.step = step

    elif qc_method=='persist':
        minimum_variance = request.GET.get('minimum_variance', None)    
        window = request.GET.get('window', None)

        if is_automatic:
            variable.persistence_hourly = minimum_variance
            variable.persistence_window_hourly = window
        else:
            variable.persistence = minimum_variance
            variable.persistence_window = window

    variable.save()

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_global_thresholds(request):
    """List the range, step, and persist values for every variable/mode."""
    fields = (
        "id", "name",
        "range_min", "range_max", "step", "persistence", "persistence_window",
        "range_min_hourly", "range_max_hourly", "step_hourly",
        "persistence_hourly", "persistence_window_hourly",
    )
    variables = Variable.objects.order_by("name").values(*fields)

    return JsonResponse({
        "variables": [
            {
                "id": variable["id"],
                "name": variable["name"],
                "manual": {
                    "range_min": variable["range_min"],
                    "range_max": variable["range_max"],
                    "step": variable["step"],
                    "minimum_variance": variable["persistence"],
                    "window": variable["persistence_window"],
                },
                "automatic": {
                    "range_min": variable["range_min_hourly"],
                    "range_max": variable["range_max_hourly"],
                    "step": variable["step_hourly"],
                    "minimum_variance": variable["persistence_hourly"],
                    "window": variable["persistence_window_hourly"],
                },
            }
            for variable in variables
        ]
    })



@api_view(['GET'])
def range_threshold_view(request): # Get global ranges for synop and daily data captures
    if request.method == 'GET':

        # Query
        get_range_threshold_query = f"""
            SELECT id
                ,range_max
                ,range_min
            from wx_variable
        """

        result = {}

        with psycopg2.connect(settings.SURFACE_CONNECTION_STRING) as conn:
            with conn.cursor() as cursor:
                cursor.execute(get_range_threshold_query)

                rows = cursor.fetchall()

                for row in rows:
                    result[row[0]] = {'max': row[1], 'min': row[2]}

    return Response(result, status=status.HTTP_200_OK)



def get_range_threshold_list(station_id, variable_id, is_reference=False):
    threshold_list = []
    months = get_months()
    for month_id in sorted(months.keys()):
        month = months[month_id]
        try:
            threshold = QcRangeThreshold.objects.get(station_id=station_id, variable_id=variable_id, month=month_id)
            threshold_entry = {
                'month': month_id,
                'min': str(threshold.range_min) if threshold.range_min is not None else '---',
                'max': str(threshold.range_max) if threshold.range_max is not None else '---',
            }
        except ObjectDoesNotExist:
            if is_reference:
                try:
                    threshold = QcRangeThreshold.objects.get(station_id=station_id, variable_id=variable_id, month=month_id)
                    threshold_entry = {
                        'month': month_id,
                        'min': str(threshold.range_min)+'*' if threshold.range_min is not None else '---',
                        'max': str(threshold.range_max)+'*' if threshold.range_max is not None else '---',
                    }
                except ObjectDoesNotExist:
                    threshold_entry = {
                        'month': month_id,
                        'min': '---',
                        'max': '---',
                    }
            else:
                threshold_entry = {
                    'month': month_id,
                    'min': '---',
                    'max': '---',
                }
        threshold_list.append(threshold_entry)
    return threshold_list


def get_range_threshold_in_list(threshold_list, month_id):
    if threshold_list:
        for threshold_entry in threshold_list:
            if threshold_entry['month'] == month_id:
                return threshold_entry

    threshold_entry = {'month': month_id, 'min': '---', 'max': '---'}
    return threshold_entry


def format_range_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable_name):
    months = get_months()

    formated_thresholds = []
    for month_id in sorted(months.keys()):
        month_name = months[month_id]

        custom_entry = get_range_threshold_in_list(custom_thresholds, month_id)
        reference_entry = get_range_threshold_in_list(reference_thresholds, month_id)

        formated_threshold = {
            'variable_name': variable_name,
            'month_name': month_name,
            'global':{
                'children':{
                    'g_min': global_thresholds['min'],
                    'g_max': global_thresholds['max'],
                }
            },
            'reference':{
                'children':{
                    'r_min': reference_entry['min'],
                    'r_max': reference_entry['max'],
                }
            },
            'custom':{
                'children':{
                    'c_min': custom_entry['min'],
                    'c_max': custom_entry['max'],
                }
            }
        }
        formated_thresholds.append(formated_threshold)

    return formated_thresholds


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_range_threshold(request):
    station_id = request.GET.get('station_id', None)
    if station_id is None:
        response = {'message': "Field Station can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)

    
    variable_ids = request.GET.get('variable_ids', None)
    if variable_ids is None:
        response = {'message': "Field Variables can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST) 

    station = Station.objects.get(id=int(station_id))
    variable_ids = [int(variable_id) for variable_id in variable_ids.split(",")]

    reference_station_id = station.reference_station_id
    if reference_station_id is not None:
        reference_station = Station.objects.get(id=station.reference_station_id)
        reference_station_name = reference_station.name+' - '+reference_station.code
    else:
        reference_station = None
        reference_station_name = None

    data = {
        'reference_station_id': reference_station_id,
        'reference_station_name': reference_station_name,
        'variable_data': {},
    }

    for variable_id in variable_ids:
        variable = Variable.objects.get(id=variable_id)

        custom_thresholds = get_range_threshold_list(station.id, variable.id, is_reference=False)

        if reference_station:
            reference_thresholds = get_range_threshold_list(reference_station.id, variable.id, is_reference=True)
        else:
            reference_thresholds = None

        global_thresholds = {}
        if station.is_automatic:
            global_thresholds['min'] = variable.range_min_hourly
            global_thresholds['max'] = variable.range_max_hourly
        else:
            global_thresholds['min'] = variable.range_min
            global_thresholds['max'] = variable.range_max

        global_thresholds['min'] = '---' if global_thresholds['min'] is None else str(global_thresholds['min'])
        global_thresholds['max'] = '---' if global_thresholds['max'] is None else str(global_thresholds['max'])

        formated_thresholds = format_range_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable.name)

        data['variable_data'][variable.name] = formated_thresholds

    response = {'data': data}
    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["POST"])
@wx_mapped_permission_required

def update_range_threshold(request):
    months = get_months()
    months_ids = {v: k for k, v in months.items()}

    new_min = request.GET.get('new_min')
    new_max = request.GET.get('new_max')
    station_id = request.GET.get('station_id')
    variable_name = request.GET.get('variable_name')
    month_name = request.GET.get('month_name')

    # Validate station and month.
    try:
        station_id = int(station_id)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Invalid station ID.'
        }, status=400)

    month_id = months_ids.get(month_name)

    if month_id is None:
        return JsonResponse({
            'message': 'Invalid month selected.'
        }, status=400)

    if not variable_name:
        return JsonResponse({
            'message': 'Variable name is required.'
        }, status=400)

    # Validate Range values.
    try:
        range_min = parse_optional_float(new_min)
        range_max = parse_optional_float(new_max)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Range threshold values must be valid numbers.'
        }, status=400)

    if range_min is None or range_max is None:
        return JsonResponse({
            'message': 'Both Range minimum and maximum are required.'
        }, status=400)

    if not math.isfinite(range_min) or not math.isfinite(range_max):
        return JsonResponse({
            'message': 'Range thresholds must be finite numbers.'
        }, status=400)

    if range_min > range_max:
        return JsonResponse({
            'message': 'Range minimum cannot exceed maximum.'
        }, status=400)

    # Retrieve the station and variable.
    station = get_object_or_404(Station, pk=station_id)
    variable = get_object_or_404(Variable, name=variable_name)

    # Create or update with both required fields populated.
    QcRangeThreshold.objects.update_or_create(
        station=station,
        variable=variable,
        month=month_id,
        defaults={
            'range_min': range_min,
            'range_max': range_max,
        }
    )

    return JsonResponse({
        'message': 'Range threshold updated successfully.'
    }, status=200)


@require_http_methods(["POST"])
@wx_mapped_permission_required
def delete_range_threshold(request):
    months = get_months()
    months_ids = {v: k for k, v in months.items()}

    station_id = request.GET.get('station_id', None)    
    variable_name = request.GET.get('variable_name', None)    
    month_name = request.GET.get('month_name', None)

    station = Station.objects.get(id=station_id)
    variable = Variable.objects.get(name=variable_name)
    month_id = months_ids[month_name]

    try:
        qcrangethreshold = QcRangeThreshold.objects.get(station_id=station.id, variable_id=variable.id, month=month_id)
        qcrangethreshold.delete()
    except ObjectDoesNotExist:
        pass

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)


def get_step_threshold_entry(station_id, variable_id, is_reference=False):
    try:
        threshold = QcStepThreshold.objects.get(station_id=station_id, variable_id=variable_id)
        threshold_entry = {
            'min': str(threshold.step_min) if threshold.step_min is not None else '---',
            'max': str(threshold.step_max) if threshold.step_max is not None else '---',
        }        
    except ObjectDoesNotExist:
        if is_reference:
            try:
                threshold = QcStepThreshold.objects.get(station_id=station_id, variable_id=variable_id)
                threshold_entry = {
                    'min': str(threshold.step_min)+'*' if threshold.step_min is not None else '---',
                    'max': str(threshold.step_max)+'*' if threshold.step_max is not None else '---',
                }
            except ObjectDoesNotExist:
                threshold_entry = {
                    'min': '---',
                    'max': '---',
                }
        else:
            threshold_entry = {
                'min': '---',
                'max': '---',
            }        

    return threshold_entry


def format_step_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable_name):
    formated_threshold = {
        'variable_name': variable_name,
        'global':{
            'children':{
                'g_min': global_thresholds['min'],
                'g_max': global_thresholds['max'],
            }
        },
        'reference':{
            'children':{
                'r_min': reference_thresholds['min'],
                'r_max': reference_thresholds['max'],
            }
        },
        'custom':{
            'children':{
                'c_min': custom_thresholds['min'],
                'c_max': custom_thresholds['max'],
            }
        }
    }
    return [formated_threshold]


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_step_threshold(request):
    station_id = request.GET.get('station_id', None)
    if station_id is None:
        response = {'message': "Field Station can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)
    
    variable_ids = request.GET.get('variable_ids', None)
    if variable_ids is None:
        response = {'message': "Field Variables can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)   

    station = Station.objects.get(id=int(station_id))
    variable_ids = [int(variable_id) for variable_id in variable_ids.split(",")]

    reference_station_id = station.reference_station_id
    if reference_station_id is not None:
        reference_station = Station.objects.get(id=station.reference_station_id)
        reference_station_name = reference_station.name+' - '+reference_station.code
    else:
        reference_station = None
        reference_station_name = None

    data = {
        'reference_station_id': reference_station_id,
        'reference_station_name': reference_station_name,
        'variable_data': {},
    }

    for variable_id in variable_ids:
        variable = Variable.objects.get(id=variable_id)

        custom_thresholds = get_step_threshold_entry(station.id, variable.id, is_reference=False)
        
        if reference_station:
            reference_thresholds = get_step_threshold_entry(reference_station.id, variable.id, is_reference=True)
        else:
            reference_thresholds = {'min': '---', 'max': '---'}

        global_thresholds = {}
        if station.is_automatic:
            global_thresholds['min'] = -variable.step_hourly if variable.step_hourly else variable.step_hourly
            global_thresholds['max'] = variable.step_hourly
        else:
            global_thresholds['min'] = -variable.step if variable.step else variable.step
            global_thresholds['max'] = variable.step

        global_thresholds['min'] = '---' if global_thresholds['min'] is None else str(global_thresholds['min'])
        global_thresholds['max'] = '---' if global_thresholds['max'] is None else str(global_thresholds['max'])

        formated_thresholds = format_step_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable.name)

        data['variable_data'][variable.name] = formated_thresholds

    response = {'data': data}
    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_step_threshold(request):
    new_min = request.GET.get('new_min')
    new_max = request.GET.get('new_max')
    station_id = request.GET.get('station_id')
    variable_name = request.GET.get('variable_name')

    # Validate station ID.
    try:
        station_id = int(station_id)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Invalid station ID.'
        }, status=400)

    if not variable_name:
        return JsonResponse({
            'message': 'Variable name is required.'
        }, status=400)

    # Validate Step values.
    try:
        step_min = parse_optional_float(new_min)
        step_max = parse_optional_float(new_max)
    except (TypeError, ValueError):
        return JsonResponse({
            'message': 'Step threshold values must be valid numbers.'
        }, status=400)

    if step_min is None or step_max is None:
        return JsonResponse({
            'message': 'Both Step minimum and maximum are required.'
        }, status=400)

    if not math.isfinite(step_min) or not math.isfinite(step_max):
        return JsonResponse({
            'message': 'Step thresholds must be finite numbers.'
        }, status=400)

    if step_min > step_max:
        return JsonResponse({
            'message': 'Step minimum cannot exceed maximum.'
        }, status=400)

    # Retrieve the station and variable.
    station = get_object_or_404(Station, pk=station_id)
    variable = get_object_or_404(Variable, name=variable_name)

    # Create or update with both required fields populated.
    QcStepThreshold.objects.update_or_create(
        station=station,
        variable=variable,
        defaults={
            'step_min': step_min,
            'step_max': step_max,
        }
    )

    return JsonResponse({
        'message': 'Step threshold updated successfully.'
    }, status=200)


@require_http_methods(["POST"])
@wx_mapped_permission_required
def delete_step_threshold(request):
    station_id = request.GET.get('station_id', None)    
    variable_name = request.GET.get('variable_name', None)    

    station = Station.objects.get(id=station_id)
    variable = Variable.objects.get(name=variable_name)

    try:
        qcstepthreshold = QcStepThreshold.objects.get(station_id=station.id, variable_id=variable.id)        
        qcstepthreshold.delete()
    except ObjectDoesNotExist:
        pass

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)


def get_persist_threshold_entry(station_id, variable_id, is_reference=False):
    try:
        threshold = QcPersistThreshold.objects.get(station_id=station_id, variable_id=variable_id)
        threshold_entry = {
            'var': str(threshold.minimum_variance) if threshold.minimum_variance is not None else '---',
            'win': str(threshold.window) if threshold.window is not None else '---',
        }        
    except ObjectDoesNotExist:
        if is_reference:
            try:
                threshold = QcPersistThreshold.objects.get(station_id=station_id, variable_id=variable_id)
                threshold_entry = {
                    'var': str(threshold.minimum_variance)+'*' if threshold.minimum_variance is not None else '---',
                    'win': str(threshold.window)+'*' if threshold.window is not None else '---',
                }
            except ObjectDoesNotExist:
                threshold_entry = {
                    'var': '---',
                    'win': '---',
                }
        else:
            threshold_entry = {
                'var': '---',
                'win': '---',
            }        

    return threshold_entry


def format_persist_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable_name):
    formated_threshold = {
        'variable_name': variable_name,
        'global':{
            'children':{
                'g_var': global_thresholds['var'],
                'g_win': global_thresholds['win'],
            }
        },
        'reference':{
            'children':{
                'r_var': reference_thresholds['var'],
                'r_win': reference_thresholds['win'],
            }
        },
        'custom':{
            'children':{
                'c_var': custom_thresholds['var'],
                'c_win': custom_thresholds['win'],
            }
        }
    }
    return [formated_threshold]


@require_http_methods(["GET"])
@wx_mapped_permission_required
def get_persist_threshold(request):
    station_id = request.GET.get('station_id', None)
    if station_id is None:
        response = {'message': "Field Station can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)
    
    variable_ids = request.GET.get('variable_ids', None)
    if variable_ids is None:
        response = {'message': "Field Variables can not be empty."}
        return JsonResponse(response, status=status.HTTP_400_BAD_REQUEST)   

    station = Station.objects.get(id=int(station_id))
    variable_ids = [int(variable_id) for variable_id in variable_ids.split(",")]

    reference_station_id = station.reference_station_id
    if reference_station_id is not None:
        reference_station = Station.objects.get(id=station.reference_station_id)
        reference_station_name = reference_station.name+' - '+reference_station.code
    else:
        reference_station = None
        reference_station_name = None

    data = {
        'reference_station_id': reference_station_id,
        'reference_station_name': reference_station_name,
        'variable_data': {},
    }

    for variable_id in variable_ids:
        variable = Variable.objects.get(id=variable_id)

        custom_thresholds = get_persist_threshold_entry(station.id, variable.id, is_reference=False)
        
        if reference_station:
            reference_thresholds = get_persist_threshold_entry(reference_station.id, variable.id, is_reference=True)
        else:
            reference_thresholds = {'var': '---', 'win': '---'}

        global_thresholds = {}
        if station.is_automatic:
            global_thresholds['var'] = variable.persistence_hourly
            global_thresholds['win'] = variable.persistence_window_hourly
        else:
            global_thresholds['var'] = variable.persistence
            global_thresholds['win'] = variable.persistence_window

        global_thresholds['var'] = '---' if global_thresholds['var'] is None else str(global_thresholds['var'])
        global_thresholds['win'] = '---' if global_thresholds['win'] is None else str(global_thresholds['win'])

        formated_thresholds = format_persist_thresholds(global_thresholds, reference_thresholds, custom_thresholds, variable.name)

        data['variable_data'][variable.name] = formated_thresholds

    response = {'data': data}
    return JsonResponse(response, status=status.HTTP_200_OK)    


@require_http_methods(["POST"])
@wx_mapped_permission_required
def update_persist_threshold(request):
    """
    Update or create a custom persist threshold.

    This fixes the old issue where existing QcPersistThreshold rows were
    fetched but their minimum_variance and window values were not updated
    before saving.
    """

    new_var = request.GET.get('new_var', None)
    new_win = request.GET.get('new_win', None)
    station_id = request.GET.get('station_id', None)
    variable_name = request.GET.get('variable_name', None)

    if station_id is None:
        return JsonResponse({
            'detail': 'Field Station can not be empty.'
        }, status=status.HTTP_400_BAD_REQUEST)

    if variable_name is None:
        return JsonResponse({
            'detail': 'Field Variable can not be empty.'
        }, status=status.HTTP_400_BAD_REQUEST)

    if new_var in [None, '']:
        return JsonResponse({
            'detail': 'Minimum variance can not be empty.'
        }, status=status.HTTP_400_BAD_REQUEST)

    if new_win in [None, '']:
        return JsonResponse({
            'detail': 'Window can not be empty.'
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        new_var = float(new_var)
    except (TypeError, ValueError):
        return JsonResponse({
            'detail': 'Minimum variance must be a valid number.'
        }, status=status.HTTP_400_BAD_REQUEST)

    try:
        new_win = int(new_win)
    except (TypeError, ValueError):
        return JsonResponse({
            'detail': 'Window must be a valid whole number.'
        }, status=status.HTTP_400_BAD_REQUEST)

    station = Station.objects.get(id=station_id)
    variable = Variable.objects.get(name=variable_name)

    qcpersistthreshold, created = QcPersistThreshold.objects.get_or_create(
        station_id=station.id,
        variable_id=variable.id,
        defaults={
            'minimum_variance': new_var,
            'window': new_win,
        }
    )

    # Important:
    # Even if the row already existed, update the values before saving.
    qcpersistthreshold.minimum_variance = new_var
    qcpersistthreshold.window = new_win
    qcpersistthreshold.save()

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)


@require_http_methods(["POST"])
@wx_mapped_permission_required
def delete_persist_threshold(request):
    station_id = request.GET.get('station_id', None)    
    variable_name = request.GET.get('variable_name', None)    

    station = Station.objects.get(id=station_id)
    variable = Variable.objects.get(name=variable_name)

    try:
        qcpersistthreshold = QcPersistThreshold.objects.get(station_id=station.id, variable_id=variable.id)        
        qcpersistthreshold.delete()
    except ObjectDoesNotExist:
        pass

    response = {}
    return JsonResponse(response, status=status.HTTP_200_OK)

# ##################################################################################
# EXTREMES AND MEANS
_TWO_DECIMALS = Decimal('0.01')


def _em_decimal(value):
    """Convert stored daily-summary numerics without losing valid zero values."""
    if value is None:
        return None
    try:
        result = Decimal(str(value))
    except (TypeError, ValueError, InvalidOperation):
        return None
    return result if result.is_finite() else None


def _em_new_metric():
    return {'total': Decimal(0), 'count': 0, 'high': None, 'low': None,
            'high_years': set(), 'low_years': set()}


def _em_new_bucket():
    # All four stored daily statistics are aggregated independently. For
    # example, missing avg_value does not invalidate a real min_value.
    return {'metrics': {name: _em_new_metric()
                        for name in ('avg_value', 'max_value', 'min_value', 'sum_value')},
            'mean_years': set(), 'total_years': set()}


def _em_add(bucket, year, row):
    """Accumulate one calendar day's stored daily_summary measurements.

    Compare unrounded values: rounding before comparing could falsely declare
    two different extremes a tie. Preserve all tied years, not just one row.
    """
    for name, value in row.items():
        metric_value = _em_decimal(value)
        if metric_value is None:
            continue
        metric = bucket['metrics'][name]
        metric['total'] += metric_value
        metric['count'] += 1
        if metric['high'] is None or metric_value > metric['high']:
            metric['high'] = metric_value
            metric['high_years'] = {year}
        elif metric_value == metric['high']:
            metric['high_years'].add(year)
        if metric['low'] is None or metric_value < metric['low']:
            metric['low'] = metric_value
            metric['low_years'] = {year}
        elif metric_value == metric['low']:
            metric['low_years'].add(year)
        if name == 'avg_value':
            bucket['mean_years'].add(year)
        if name == 'sum_value':
            bucket['total_years'].add(year)


def _em_display_number(value):
    """Return numeric JSON values rounded to two decimals, without altering ties."""
    if value is None:
        return None
    return float(value.quantize(_TWO_DECIMALS, rounding=ROUND_HALF_UP))


def _em_year_label(years):
    """Show earliest tied year + count; the response also includes all ties.

    Dry days can have 20+ years sharing a zero minimum total. Rendering every
    tied year in a table cell would make a multi-variable report unreadable.
    """
    ordered = sorted(years)
    if not ordered:
        return None, []
    label = str(ordered[0])
    if len(ordered) > 1:
        label += ' (+%d)' % (len(ordered) - 1)
    return label, ordered


def _em_bucket_result(bucket, is_accumulation, aggregation_type):
    """Serialize one day-of-month bucket (or the entire selected month).

    'mean_value' is the mean of *daily avg_value* records, NOT AVG(raw_data).
    This gives each valid station/day one vote, not each sensor observation.
    'mean_total' is separately the mean daily sum_value for accumulations.
    """
    metrics = bucket['metrics']
    daily_mean = metrics['avg_value']
    daily_max = metrics['max_value']
    daily_min = metrics['min_value']
    daily_total = metrics['sum_value']
    result = {}

    for key, metric in (
        ('mean', daily_mean), ('max', daily_max), ('min', daily_min),
        ('total', daily_total),
    ):
        if key in ('mean', 'total'):
            result['mean_value' if key == 'mean' else 'mean_total'] = (
                _em_display_number(metric['total'] / metric['count'])
                if metric['count'] else None
            )
        result['high_' + key] = _em_display_number(metric['high'])
        result['low_' + key] = _em_display_number(metric['low'])
        high_label, high_ties = _em_year_label(metric['high_years'])
        low_label, low_ties = _em_year_label(metric['low_years'])
        result['high_' + key + '_years'] = high_label
        result['high_' + key + '_ties'] = high_ties
        result['low_' + key + '_years'] = low_label
        result['low_' + key + '_ties'] = low_ties

    # Explicit field names for the observed absolute extremes. These aliases
    # let the UI say 'Highest max' / 'Lowest min' instead of an ambiguous 'high'.
    result['high_max'] = _em_display_number(daily_max['high'])
    result['low_min'] = _em_display_number(daily_min['low'])
    result['high_max_years'], result['high_max_ties'] = _em_year_label(daily_max['high_years'])
    result['low_min_years'], result['low_min_ties'] = _em_year_label(daily_min['low_years'])

    # 'Years' counts the independent years contributing the operation's
    # primary daily statistic. Some other statistic may have more/fewer years.
    contributing_years = sorted(bucket['total_years'] if is_accumulation
                                else bucket['mean_years'])
    result['years'] = len(contributing_years)
    # The plain Years column displays only a count. The frontend now uses this
    # explicit list for hover details and CSV export. A test instance with only
    # one populated year should correctly say which year it was; no missing
    # months or placeholder rows are added to the list.
    result['years_list'] = contributing_years

    # Preserve old field aliases for any other consumers of the endpoint;
    # the NEW frontend uses the explicit names in metadata.columns instead.
    result['value'] = result['mean_total'] if is_accumulation else result['mean_value']
    if aggregation_type == 'Minimum':
        alias_key = 'low_min'
    elif is_accumulation:
        alias_key = 'high_total'
    else:
        alias_key = 'high_max'
    result['agg_value'] = result[alias_key]
    alias_years = result.get(alias_key + '_ties') or []
    result['year'] = alias_years[0] if alias_years else None
    return result


def _em_metadata(variable):
    """Describe columns once so the Vue table remains metadata-driven."""
    aggregation_type = (variable.sampling_operation.name
                        if variable.sampling_operation is not None else None)
    is_accumulation = aggregation_type == 'Accumulation'

    # Every variable gets a comparable six-column daily-mean section.
    columns = ['mean_value', 'high_mean', 'high_mean_years',
               'low_mean', 'low_mean_years', 'years']
    headers = ['Mean', 'Highest avg', 'Year(s)', 'Lowest avg', 'Year(s)', 'Years']
    groups = [{'label': 'Daily averages', 'colspan': 6, 'tone': 'mean'}]

    if is_accumulation:
        # Daily precipitation/other accumulations: compare totals from
        # sum_value. Do not substitute the mean of individual samples.
        columns += ['mean_total', 'high_total', 'high_total_years',
                    'low_total', 'low_total_years']
        headers += ['Mean total', 'Greatest total', 'Year(s)', 'Lowest total', 'Year(s)']
        groups += [{'label': 'Daily totals', 'colspan': 5, 'tone': 'total'}]
    else:
        columns += ['high_max', 'high_max_years', 'low_min', 'low_min_years']
        headers += ['Highest max', 'Year(s)', 'Lowest min', 'Year(s)']
        groups += [{'label': 'Observed extremes', 'colspan': 4, 'tone': 'extreme'}]

    return {
        'name': variable.symbol,
        'id': variable.id,
        'unit': variable.unit.name if variable.unit is not None else '',
        'unit_symbol': variable.unit.symbol if variable.unit is not None else '',
        'aggregation': aggregation_type,
        'colspan': len(columns),
        'headers': headers,
        'columns': columns,
        'groups': groups,
        'method': 'daily_summary; unweighted valid station-days',
    }, is_accumulation, aggregation_type


@api_view(['GET'])
def daily_means_data_view(request):
    """Extremes and Means grouped by day-of-month over selected years.

    Response contract stays station / params / variables. Metadata describes
    columns dynamically, so existing Vue rendering can adapt per variable.
    """
    try:
        station_id = int(request.GET.get('station_id', ''))
        month = int(request.GET.get('month', ''))
        raw_variable_ids = json.loads(request.GET.get('variable_id_list', ''))

        if month < 1 or month > 12 or station_id <= 0:
            raise ValueError('Invalid station or month.')

        if not isinstance(raw_variable_ids, list) or not raw_variable_ids:
            raise ValueError('Select at least one variable.')

        # Reject booleans, floats, strings and duplicates without silently
        # broadening the query; use a deterministic user-selected order.
        if any(type(value) is not int or value < 0 for value in raw_variable_ids):
            raise ValueError('Variable IDs must be a non-negative integer.')

        variable_ids = list(dict.fromkeys(raw_variable_ids))
    except (TypeError, ValueError, json.JSONDecodeError):
        return JsonResponse(
            {'message': 'A valid station, month and variable_id_list are required.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    raw_begin = request.GET.get('begin_year')
    raw_end = request.GET.get('end_year')
    if bool(raw_begin) != bool(raw_end):
        return JsonResponse(
            {'message': 'Provide both begin_year and end_year, or neither.'},
            status=status.HTTP_400_BAD_REQUEST,
        )

    begin_year = end_year = None
    if raw_begin is not None and raw_end is not None:
        try:
            begin_year = int(raw_begin)
            end_year = int(raw_end)
            if begin_year < 1 or end_year > 9998 or begin_year > end_year:
                raise ValueError('Invalid year range.')
        except ValueError:
            return JsonResponse(
                {'message': 'Invalid reporting years: start must be no later than end.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
    period = '%d - %d' % (begin_year, end_year) if begin_year is not None else 'All years'

    # Avoid N+1 model lookups for sampling operation/unit, especially when
    # users select a large group of station variables.
    station = Station.objects.select_related('region').filter(pk=station_id).first()
    if station is None:
        return JsonResponse({'message': 'Station not found.'}, status=status.HTTP_404_NOT_FOUND)

    variable_lookup = {
        variable.id: variable
        for variable in Variable.objects.filter(pk__in=variable_ids)
                                      .select_related('sampling_operation', 'unit')
    }
    missing_ids = [identifier for identifier in variable_ids if identifier not in variable_lookup]
    if missing_ids:
        return JsonResponse(
            {'message': 'Unknown variable ID(s): ' + ', '.join(map(str, missing_ids))},
            status=status.HTTP_400_BAD_REQUEST,
        )

    variable_dict = {}
    variable_symbol_dict = {}
    variable_config = {}
    for variable_id in variable_ids:
        variable = variable_lookup[variable_id]
        metadata, is_accumulation, aggregation_type = _em_metadata(variable)
        variable_dict[variable_id] = {'metadata': metadata, 'data': {}, 'summary': {}}
        variable_symbol_dict[variable.symbol] = variable.name
        variable_config[variable_id] = (is_accumulation, aggregation_type)

    params = {'station_id': station_id, 'variable_ids': variable_ids, 'month': month}
    year_where = ''
    if begin_year is not None:
        # day is a reporting DATE/local-calendar day, not an observation time.
        # Use an index-friendly half-open year range for bounded reports.
        year_where = 'AND day >= %(first_day)s AND day < %(end_day_exclusive)s'
        params['first_day'] = date(begin_year, 1, 1)
        params['end_day_exclusive'] = date(end_year + 1, 1, 1)

    # One database round trip for all selected variables. No Pandas required.
    # EXTRACT(MONTH FROM day) is necessary for all-years seasonal comparisons;
    # station+variable+day indexes can still help narrow eligible rows.
    sql = f"""
        SELECT day, variable_id, min_value, max_value,
               avg_value, sum_value, num_records
        FROM daily_summary
        WHERE station_id = %(station_id)s
          AND variable_id = ANY(%(variable_ids)s)
          AND EXTRACT(MONTH FROM day) = %(month)s
          {year_where}
        ORDER BY variable_id, day
    """
    
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        rows = cursor.fetchall()

    daily_buckets = defaultdict(dict)
    month_buckets = {identifier: _em_new_bucket() for identifier in variable_ids}
    for summary_day, variable_id, min_value, max_value, avg_value, sum_value, num_records in rows:
        # Some summary generators store placeholder rows for days with no
        # observations. A zero record count must never contribute a synthetic
        # zero total or an extreme. If legacy num_records is NULL, the actual
        # non-null measurement columns determine whether it contributes.
        if num_records is not None and num_records <= 0:
            continue
        year, calendar_day = summary_day.year, summary_day.day
        metric_row = {
            'avg_value': avg_value,
            'min_value': min_value,
            'max_value': max_value,
            'sum_value': sum_value,
        }
        by_day = daily_buckets[variable_id]
        if calendar_day not in by_day:
            by_day[calendar_day] = _em_new_bucket()
        _em_add(by_day[calendar_day], year, metric_row)
        _em_add(month_buckets[variable_id], year, metric_row)

    for variable_id in variable_ids:
        is_accumulation, aggregation_type = variable_config[variable_id]
        bucket_days = daily_buckets.get(variable_id, {})
        variable_dict[variable_id]['data'] = {
            day: _em_bucket_result(bucket, is_accumulation, aggregation_type)
            for day, bucket in sorted(bucket_days.items())
        }
        if bucket_days:
            variable_dict[variable_id]['summary'] = _em_bucket_result(
                month_buckets[variable_id], is_accumulation, aggregation_type
            )

    result = {
        'variables': variable_dict,
        'station': {
            'name': station.name,
            'admin_region': station.region.name if station.region is not None else '',
            'latitude': station.latitude,
            'longitude': station.longitude,
            'elevation': station.elevation,
            'variables': variable_symbol_dict,
        },
        'params': {
            'month': month,
            'period': period,
            'begin_year': begin_year,
            'end_year': end_year,
        },
    }
    return JsonResponse(result, status=status.HTTP_200_OK)

# ##################################################################################


class DataInventoryView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/data_inventory.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        context['variable_list'] = Variable.objects.all()

        return context


@api_view(['GET'])
def get_data_inventory(request):
    start_year = request.GET.get('start_date', None)
    end_year = request.GET.get('end_date', None)
    is_automatic = request.GET.get('is_automatic', None)

    result = []

    query = """
        WITH yearly_data AS (
            SELECT
                EXTRACT(YEAR FROM station_data.datetime AT TIME ZONE 'UTC')::int AS year,
                station_data.station_id,

                -- Include all existing daily percentages, including zeros.
                SUM(COALESCE(station_data.record_count_percentage, 0))::numeric
                    AS total_percentage,

                -- Count distinct variables represented in the year.
                COUNT(DISTINCT station_data.variable_id) AS variable_count

            FROM wx_stationdataminimuminterval AS station_data

            WHERE EXTRACT(YEAR FROM station_data.datetime AT TIME ZONE 'UTC') >= %(start_year)s
              AND EXTRACT(YEAR FROM station_data.datetime AT TIME ZONE 'UTC') <= %(end_year)s

            GROUP BY
                1,
                station_data.station_id
        )

        SELECT
            yearly_data.year,
            station.id,
            station.name,
            station.code,
            station.is_automatic,
            station.begin_date,
            region.name,

            TRUNC(
                yearly_data.total_percentage
                / NULLIF(
                    yearly_data.variable_count * (
                        -- Always use the full calendar year (365 or 366 days).
                        MAKE_DATE(yearly_data.year + 1, 1, 1)
                        - MAKE_DATE(yearly_data.year, 1, 1)
                    ),
                    0
                ),
                2
            ) AS avg_record_count

        FROM yearly_data

        JOIN wx_station AS station
            ON station.id = yearly_data.station_id

        JOIN wx_administrativeregion AS region
            ON region.id = station.region_id

        WHERE station.is_automatic = %(is_automatic)s

          -- Exclude future years based on the station's local date.
          AND yearly_data.year <= EXTRACT(
              YEAR FROM (
                  (NOW() AT TIME ZONE 'UTC')
                  + station.utc_offset_minutes * INTERVAL '1 minute'
              )
          )

        ORDER BY
            region.name,
            station.name;
    """

    with connection.cursor() as cursor:
        cursor.execute(
            query,
            {
                "start_year": start_year,
                "end_year": end_year,
                "is_automatic": is_automatic,
            }
        )
        rows = cursor.fetchall()

        for row in rows:
            obj = {
                'year': row[0],
                'station': {
                    'id': row[1],
                    'name': row[2],
                    'code': row[3],
                    'is_automatic': row[4],
                    'begin_date': row[5],
                    'region': row[6],
                },
                'percentage': row[7],
            }
            result.append(obj)

    return Response(result, status=status.HTTP_200_OK)



@api_view(['GET'])
def get_station_variable_month_data_inventory(request):
    year = request.GET.get('year', None)
    station_id = request.GET.get('station_id', None)

    if station_id is None:
        return JsonResponse(
            {"message": "Invalid request. Station id must be provided"},
            status=status.HTTP_400_BAD_REQUEST
        )

    result = []

    query = """
        WITH monthly_data AS (
            SELECT
                DATE_TRUNC(
                    'month',
                    station_data.datetime AT TIME ZONE 'UTC'
                )::date AS month_start,

                station_data.variable_id,

                -- Include all existing daily percentages, including zeros.
                SUM(COALESCE(station_data.record_count_percentage, 0))::numeric
                    AS total_percentage

            FROM wx_stationdataminimuminterval AS station_data

            WHERE EXTRACT(YEAR FROM station_data.datetime AT TIME ZONE 'UTC') = %(year)s
              AND station_data.station_id = %(station_id)s

            GROUP BY
                1,
                station_data.variable_id
        )

        SELECT
            EXTRACT(MONTH FROM md.month_start) AS month,
            variable.id,
            variable.name,
            measurementvariable.name,

            TRUNC(
                md.total_percentage
                / NULLIF(
                    -- Always use the total days in the calendar month.
                    (md.month_start + INTERVAL '1 month')::date
                    - md.month_start,
                    0
                ),
                2
            ) AS percentage

        FROM monthly_data AS md

        JOIN wx_variable AS variable
            ON md.variable_id = variable.id

        JOIN wx_station AS station
            ON station.id = %(station_id)s

        LEFT JOIN wx_measurementvariable AS measurementvariable
            ON measurementvariable.id = variable.measurement_variable_id

        -- Exclude future months based on the station's local date.
        WHERE md.month_start <= (
            (NOW() AT TIME ZONE 'UTC')
            + station.utc_offset_minutes * INTERVAL '1 minute'
        )::date

        ORDER BY
            month,
            variable.name;
    """

    with connection.cursor() as cursor:
        cursor.execute(
            query,
            {
                "year": year,
                "station_id": station_id,
            }
        )
        rows = cursor.fetchall()

        for row in rows:
            obj = {
                'month': row[0],
                'variable': {
                    'id': row[1],
                    'name': row[2],
                    'measurement_variable_name': (
                        row[3] if row[3] is None
                        else row[3].lower().replace(' ', '-')
                    ),
                },
                'percentage': row[4],
            }
            result.append(obj)

    return Response(result, status=status.HTTP_200_OK)


@api_view(['GET'])
def get_station_variable_day_data_inventory(request):
    year = request.GET.get('year', None)
    month = request.GET.get('month', None)
    station_id = request.GET.get('station_id', None)
    variable_id = request.GET.get('variable_id', None)

    # validate input
    if not (year and month and station_id and variable_id):
        return Response(
            {"error": "year, month, station_id, and variable_id must be provided"},
            status=400
        )

    # cast to int
    year = int(year)
    month = int(month)
    station_id = int(station_id)
    variable_id = int(variable_id)

    try:
        # kick off async task
        task = data_inventory_month_view.delay(int(year), int(month), int(station_id), int(variable_id))

        return Response({"task_id": task.id}, status=202)

    except Exception as e:
        return Response({"error": str(e)}, status=500)


# check the status of celery tasks
@api_view(['GET'])
def get_task_status(request, task_id):
    result = AsyncResult(task_id)

    if result.state == "PENDING":
        return Response({"status": "pending"}, status=202)

    elif result.state == "SUCCESS":
        return Response({"status": "completed", "data": result.result}, status=200)

    elif result.state == "FAILURE":
        return Response({"status": "failed", "error": str(result.result)}, status=500)

    else:
        return Response({"status": result.state}, status=202)


class UserInfo(views.APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        username = request.user.username
        return Response({'username': username})


class AvailableDataView(views.APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request):
        try:
            json_data = json.loads(request.body)

            initial_date = json_data['initial_date']
            final_date = json_data['final_date']
            data_source = json_data['data_source']
            sv_list = [(row['station_id'], row['variable_id']) for row in json_data['series']]

            if (data_source=="monthly_summary"):
                initial_date = initial_date[:-2]+'01'
                final_date = final_date[:-2]+'01'
            elif (data_source=="yearly_summary"):
                initial_date = initial_date[:-5]+'01-01'
                final_date = final_date[:-5]+'01-01'

            initial_datetime = datetime.datetime.strptime(initial_date, '%Y-%m-%d')
            final_datetime = datetime.datetime.strptime(final_date, '%Y-%m-%d')

            num_days = (final_datetime-initial_datetime).days + 1            

            ret_data =  {
                'initial_date': initial_date,
                'final_date': final_date,
                'data_source': data_source,
                'sv_list': sv_list
            }

            query = f"""
                WITH series AS (
                    SELECT station_id, variable_id
                    FROM UNNEST(ARRAY{sv_list}) AS t(station_id int, variable_id int)
                ),
                daily_summ AS(
                    SELECT
                        MIN(day) AS first_day
                        ,MAX(day) AS last_day
                        ,station_id
                        ,variable_id
                        ,100*COUNT(*)/{num_days}::float AS percentage
                    FROM daily_summary
                    WHERE day >= '{initial_date}'
                      AND day <= '{final_date}'
                      AND (station_id, variable_id) IN (SELECT station_id, variable_id FROM series)
                    GROUP BY station_id, variable_id
                )
                SELECT
                    daily_summ.first_day 
                    ,daily_summ.last_day
                    ,series.station_id
                    ,series.variable_id
                    ,COALESCE(daily_summ.percentage, 0)
                FROM series
                LEFT JOIN daily_summ ON daily_summ.station_id = series.station_id AND daily_summ.variable_id = series.variable_id
            """

            result = []

            with connection.cursor() as cursor:
                cursor.execute(query)
                rows = cursor.fetchall()
                for row in rows:
                    new_entry = {
                        'first_date': row[0],
                        'last_date': row[1],
                        'station_id': row[2],
                        'variable_id': row[3],
                        'percentage': round(row[4], 1)
                    }

                    result.append(new_entry)

            return JsonResponse({'data': result}, status=status.HTTP_200_OK)
        except json.JSONDecodeError:
            return Response({'error': 'Invalid JSON format'}, status=status.HTTP_400_BAD_REQUEST)


class IntervalViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Interval.objects.all().order_by('seconds')
    serializer_class = serializers.IntervalSerializer


@csrf_exempt
@wx_mapped_permission_required
def synop_pressure_calc(request):
    if request.method == 'POST':
        station_id = tuple([request.GET['station_id']])
        data = json.loads(request.body)  # Parse JSON data
        pressure_value = float(data.get('pressure_value')) 
        date_value = data.get('date')

        station = Station.objects.get(pk=station_id[0]) 

        station_tz = pytz.FixedOffset(station.utc_offset_minutes)

        # Convert the string to a datetime object:
        dt_object = datetime.datetime.strptime(
            date_value,
            "%Y-%m-%d %H:%M"
        )

        local_datetime = station_tz.localize(dt_object)

        utc_datetime = local_datetime.astimezone(pytz.UTC)

        dt_24_hours_ago = utc_datetime - datetime.timedelta(days=1)

        # Format the resulting datetime object back into a string:
        formatted_date_string = dt_24_hours_ago.strftime("%Y-%m-%dT%H:%MZ")

        pressure_variable_id = (61,)

        # grab the query output for the Station pressure at sea level
        dataset = get_station_raw_data('variable', pressure_variable_id, None, formatted_date_string, formatted_date_string,
                                           station_id)

        if dataset['results']:
            pressure_data = dataset['results']['Pressure at Sea Level (hPa)']

            # Since there's only one station, get the first (and only) key
            station_name = next(iter(pressure_data))

            value = pressure_data[station_name]['data'][0]['value']  

            # return the pressure difference
            # "value" is the pressure from 24 hrs ago
            # "pressure_value" is the current pressure
            pressure_difference = round((pressure_value - value), 1) if pressure_value != -99.9 and value != -99.9 else -99.9
        else:
            pressure_difference = 'no data'

        # display the error message
        if dataset['messages']:
            logger.error(f"An error occured whilst retrieving 24hr baromatric change value: {dataset['messages']}")
        
    return JsonResponse({'dataset': pressure_difference}, status=status.HTTP_200_OK)



@csrf_exempt
@wx_mapped_permission_required
def synop_precip_calc(request):

    if request.method == 'POST':
        # Get the station and request payload.
        station_id = int(request.GET['station_id'])
        data = json.loads(request.body)

        # Current precipitation value entered in the Synop form.
        precip_value = float(data.get('precipitation_value'))

        # Selected station-local datetime from the frontend.
        # Expected format: YYYY-MM-DD HH:MM
        date_value = data.get('date')

        # Fetch the station so we can use its configured UTC offset.
        station = Station.objects.get(pk=station_id)

        # Build the station's fixed timezone from its UTC offset.
        #
        # Example:
        #   station.utc_offset_minutes = -360
        #   station_tz = UTC-06:00
        station_tz = pytz.FixedOffset(station.utc_offset_minutes)

        # Parse the incoming datetime.
        #
        # At this point it is still naive:
        #   2026-09-06 13:00:00
        local_datetime = datetime.datetime.strptime(
            date_value,
            "%Y-%m-%d %H:%M"
        )

        # Interpret the naive datetime as station-local time.
        #
        # Example:
        #   2026-09-06 13:00:00
        # becomes:
        #   2026-09-06 13:00:00-06:00
        local_datetime = station_tz.localize(local_datetime)

        # Convert the station-local datetime to UTC.
        #
        # Example:
        #   2026-09-06 13:00:00-06:00
        # becomes:
        #   2026-09-06 19:00:00+00:00
        utc_datetime = local_datetime.astimezone(pytz.UTC)

        # Calculate the start of the previous 24-hour period.
        dt_24_hours_ago = utc_datetime - datetime.timedelta(days=1)

        precipitation_variable_id = 0

        # Retrieve non-daily precipitation observations from the
        # previous 24-hour period.
        #
        # We intentionally use:
        #
        #   datetime >  dt_24_hours_ago
        #   datetime <  utc_datetime
        #
        # The current observation is excluded because precip_value,
        # which represents the value currently entered in the form,
        # is added separately below.
        #
        # This prevents an existing value at the current hour from
        # being counted twice when the user edits it.
        sql_string = """
            SELECT measured
            FROM raw_data
            WHERE station_id = %s
            AND variable_id = %s
            AND is_daily = FALSE
            AND datetime > %s
            AND datetime < %s
        """

        with connection.cursor() as cursor:
            cursor.execute(
                sql_string,
                [
                    station_id,
                    precipitation_variable_id,
                    dt_24_hours_ago,
                    utc_datetime,
                ]
            )

            rows = cursor.fetchall()

        # Sum the precipitation observations from the previous 24 hours,
        # ignoring missing values, then add the current value entered
        # in the Synop form.
        precip_24_hr = (
            sum(
                row[0]
                for row in rows
                if row[0] != settings.MISSING_VALUE
            )
            + precip_value
        )

    return JsonResponse({'dataset': precip_24_hr}, status=status.HTTP_200_OK)



@api_view(['POST'])
@wx_mapped_permission_required
def synop_update(request):
    try:
        date_str = request.GET.get('date')
        station_id = request.GET.get('station_id')
        hours_dict = request.data.get('table')

        if not date_str or not station_id or not hours_dict:
            return JsonResponse({"error": "Missing required fields"}, status=400)

        day = datetime.datetime.strptime(date_str, '%Y-%m-%d')

        station = get_object_or_404(Station, id=station_id)

        variables = Variable.objects.in_bulk()

        now_utc = datetime.datetime.now(pytz.UTC)

        # allow for saving 15 min before the intended time
        # eg: data for 1400 can be saved at 1345
        now_utc += datetime.timedelta(minutes=15)

        datetime_offset = pytz.FixedOffset(station.utc_offset_minutes)
        seconds = 3600

        records_list = []

        for hour, hour_data in hours_dict.items():
            data_datetime = day.replace(hour=int(hour))
            data_datetime = datetime_offset.localize(data_datetime)

            if data_datetime <= now_utc and hour_data:
                remarks = hour_data.pop('remarks', None)

                observer = hour_data.pop('observer', None)

                hour_data.pop('action', None)

                for variable_id, measurement in hour_data.items():
                    variable = variables.get(int(variable_id))

                    if measurement is None:
                        measurement_value = settings.MISSING_VALUE
                        measurement_code = settings.MISSING_VALUE_CODE
                    else:
                        if variable and variable.variable_type == 'Numeric':
                            try:
                                measurement_value = float(measurement)
                                measurement_code = measurement
                            except Exception:
                                measurement_value = settings.MISSING_VALUE
                                measurement_code = settings.MISSING_VALUE_CODE
                        else:
                            measurement_value = settings.MISSING_VALUE
                            measurement_code = measurement

                    records_list.append((
                        station_id, variable_id, seconds, data_datetime,
                        measurement_value, 1, None, None, None, None,
                        None, None, None, None, False, remarks,
                        observer, measurement_code
                    ))

        task = save_synop_form.delay(
            records_list,
            date_str,  # safer than datetime
            station_id,
            station.utc_offset_minutes
        )

        return JsonResponse({"taskId": task.id}, status=200)

    except Exception as e:
        logger.error(repr(e))
        return JsonResponse({"error": "Failed to start synop update task"}, status=500)



def get_synop_data(station, date, utc_offset_minutes=0):
    datetime_offset = pytz.FixedOffset(utc_offset_minutes)
    request_datetime = datetime_offset.localize(date)

    start_datetime = request_datetime
    end_datetime = request_datetime + datetime.timedelta(days=1)

    with psycopg2.connect(settings.SURFACE_CONNECTION_STRING) as conn:
        with conn.cursor() as cursor:
            query = f"""
                SELECT 
                    (datetime + INTERVAL '{utc_offset_minutes} MINUTES') AT TIME ZONE 'utc',
                    variable_id,
                    CASE WHEN var.variable_type = 'Numeric' THEN measured::VARCHAR
                        ELSE code
                    END AS value,
                    remarks,
                    observer
                FROM raw_data
                JOIN wx_variable var ON raw_data.variable_id=var.id
                WHERE station_id = {station.id}
                    AND datetime >= '{start_datetime}'
                    AND datetime < '{end_datetime}'
                    AND is_daily = FALSE
                """

            cursor.execute(query)
            data = cursor.fetchall()

            # passing the timezone information in the response. This will be the timezone information for each station, not the country
            timezoneOffsetStr = str(datetime.timedelta(minutes=(utc_offset_minutes)))
    
    # get station wis2publishing id and status
    wis2box_publish = (
        Wis2BoxPublish.objects
        .filter(station_id=station.id)
        .values("id", "publishing")
        .first()
    )

    if wis2box_publish is None:
        wis2box_publish = {
            "id": None,
            "publishing": False,
        }



    return data, utc_offset_minutes, timezoneOffsetStr, wis2box_publish


@api_view(['GET'])
@wx_mapped_permission_required
def synop_load(request):
    try:
        date = datetime.datetime.strptime(request.GET['date'], '%Y-%m-%d')
        station = Station.objects.get(id=request.GET['station_id'])
    except ValueError as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    response = get_synop_data(station, date, station.utc_offset_minutes)

    return JsonResponse(response, status=status.HTTP_200_OK, safe=False)


@api_view(['POST'])
@wx_mapped_permission_required
def synop_delete(request):
    # ---------------------------------------------------------------------
    # 1. Extract and validate request data
    # ---------------------------------------------------------------------
    request_date_str = request.GET.get('date')
    hour = request.GET.get('hour')
    station_id = request.GET.get('station_id')
    variable_id_list = request.data.get('variable_ids')

    if (
        request_date_str is None
        or hour is None
        or station_id is None
        or variable_id_list is None
    ):
        return JsonResponse(
            {
                "message": (
                    "Invalid request. 'date', 'hour', 'station_id', "
                    "and 'variable_ids' must be provided."
                )
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    # Validate hour and station ID.
    try:
        hour = int(hour)
        station_id = int(station_id)
    except (TypeError, ValueError):
        return JsonResponse(
            {"message": "Invalid hour or station_id."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if hour < 0 or hour > 23:
        return JsonResponse(
            {"message": "Hour must be between 0 and 23."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # Validate selected date.
    try:
        request_date = datetime.datetime.strptime(
            request_date_str,
            '%Y-%m-%d'
        )
    except ValueError:
        return JsonResponse(
            {
                "message": (
                    "Invalid date format. "
                    "The expected date format is 'YYYY-MM-DD'"
                )
            },
            status=status.HTTP_400_BAD_REQUEST
        )

    # Validate variable IDs.
    try:
        variable_id_list = [int(v) for v in variable_id_list]
    except (TypeError, ValueError):
        return JsonResponse(
            {"message": "All variable IDs must be integers."},
            status=status.HTTP_400_BAD_REQUEST
        )

    if not variable_id_list:
        return JsonResponse(
            {"message": "At least one variable ID must be provided."},
            status=status.HTTP_400_BAD_REQUEST
        )

    # ---------------------------------------------------------------------
    # 2. Build the selected station-local datetime
    # ---------------------------------------------------------------------
    station = get_object_or_404(Station, id=station_id)

    station_tz = pytz.FixedOffset(station.utc_offset_minutes)

    # request_date is currently a naive local calendar date.
    #
    # Example:
    #   request_date = 2026-09-06 00:00
    #   hour         = 13
    #
    # becomes:
    #   2026-09-06 13:00
    local_datetime = request_date.replace(
        hour=hour,
        minute=0,
        second=0,
        microsecond=0,
    )

    # Interpret the datetime as station-local time.
    #
    # Example for Belize:
    #   2026-09-06 13:00
    # becomes:
    #   2026-09-06 13:00-06:00
    request_datetime = station_tz.localize(local_datetime)

    # Daily summary tasks use the station's local calendar date,
    # not the PostgreSQL/session representation of the timestamp.
    local_date = request_date.date()

    # ---------------------------------------------------------------------
    # 3. Find only the Timescale chunks around the requested datetime
    # ---------------------------------------------------------------------
    # Keep the existing +/- 10 day window so that deletion and normal
    # last_data_* repair operate only against nearby chunks instead of
    # scanning the full raw_data hypertable.
    request_start_range_dt = request_datetime - datetime.timedelta(days=10)
    request_end_range_dt = request_datetime + datetime.timedelta(days=10)

    queries = {
        "grab_relevant_chunks": """
            SELECT show_chunks(
                'raw_data',
                newer_than => %s,
                older_than => %s
            )
        """,

        "create_daily_summary": """
            INSERT INTO wx_dailysummarytask (
                station_id,
                date,
                created_at,
                updated_at
            )
            VALUES (%s, %s, now(), now())
            ON CONFLICT DO NOTHING
        """,

        "create_hourly_summary": """
            INSERT INTO wx_hourlysummarytask (
                station_id,
                datetime,
                created_at,
                updated_at
            )
            VALUES (%s, %s, now(), now())
            ON CONFLICT DO NOTHING
        """,

        # After deletion, determine which StationVariable records actually
        # pointed to one of the deleted observations.
        "get_affected_stationvariables": """
            SELECT variable_id
            FROM wx_stationvariable
            WHERE station_id = %s
              AND variable_id = ANY(%s)
              AND last_data_datetime = %s
        """,

        # Used only as a fallback when no remaining observation for a
        # variable exists inside the nearby chunks.
        #
        # At that point any remaining latest observation must be older
        # than the chunk window, so this upper bound still gives Timescale
        # useful chunk pruning.
        "get_older_last_data": """
            SELECT DISTINCT ON (variable_id)
                variable_id,
                measured,
                code,
                datetime
            FROM raw_data
            WHERE station_id = %s
              AND variable_id = ANY(%s)
              AND datetime < %s
            ORDER BY variable_id, datetime DESC
        """,

        "update_stationvariable": """
            UPDATE wx_stationvariable
            SET last_data_datetime = %s,
                last_data_value = %s,
                last_data_code = %s
            WHERE station_id = %s
              AND variable_id = %s
        """,

        "clear_stationvariable": """
            UPDATE wx_stationvariable
            SET last_data_datetime = NULL,
                last_data_value = NULL,
                last_data_code = NULL
            WHERE station_id = %s
              AND variable_id = ANY(%s)
        """,
    }

    deleted_total = 0
    deleted_variable_ids = set()

    with psycopg2.connect(settings.SURFACE_CONNECTION_STRING) as conn:
        with conn.cursor() as cursor:

            # -------------------------------------------------------------
            # 4. Find relevant chunks
            # -------------------------------------------------------------
            cursor.execute(
                queries["grab_relevant_chunks"],
                [
                    request_start_range_dt,
                    request_end_range_dt,
                ]
            )

            chunks = [row[0] for row in cursor.fetchall()]

            # -------------------------------------------------------------
            # 5. Delete the selected Synop observations
            # -------------------------------------------------------------
            # Work directly against the relevant chunks for efficiency.
            #
            # is_daily = FALSE is important because a daily/monthly
            # observation can exist at the exact same timestamp,
            # particularly at 00:00.
            for chunk in chunks:
                chunk_identifier = psycopg2.sql.Identifier(*chunk.split('.', 1))

                delete_query = psycopg2.sql.SQL("""
                    DELETE FROM {raw_data_chunk}
                    WHERE station_id = %s
                      AND variable_id = ANY(%s)
                      AND datetime = %s
                      AND is_daily = FALSE
                    RETURNING variable_id
                """).format(
                    raw_data_chunk=chunk_identifier
                )

                cursor.execute(
                    delete_query,
                    [
                        station_id,
                        variable_id_list,
                        request_datetime,
                    ]
                )

                deleted_rows = cursor.fetchall()

                deleted_total += len(deleted_rows)
                deleted_variable_ids.update(
                    row[0] for row in deleted_rows
                )

            # Nothing was actually deleted, so there is no summary or
            # StationVariable state that needs to be repaired.
            if not deleted_variable_ids:
                return Response(
                    {
                        "deleted_rows": 0,
                        "message": "No matching Synop observations were found."
                    },
                    status=status.HTTP_200_OK
                )

            # -------------------------------------------------------------
            # 6. Queue summary recalculation
            # -------------------------------------------------------------

            # Daily summaries operate on the station-local calendar date.
            cursor.execute(
                queries["create_daily_summary"],
                [station_id, local_date]
            )

            # Hourly summaries operate on the actual aware datetime.
            cursor.execute(
                queries["create_hourly_summary"],
                [station_id, request_datetime]
            )

            # -------------------------------------------------------------
            # 7. Determine which last_data_* records were affected
            # -------------------------------------------------------------
            # Only variables for which we actually deleted data are checked.
            cursor.execute(
                queries["get_affected_stationvariables"],
                [
                    station_id,
                    list(deleted_variable_ids),
                    request_datetime,
                ]
            )

            affected_variable_ids = {
                row[0] for row in cursor.fetchall()
            }

            if affected_variable_ids:

                # ---------------------------------------------------------
                # 8. Find latest remaining values in the nearby chunks
                # ---------------------------------------------------------
                # Each chunk returns its latest observation for each
                # affected variable. Python then chooses the newest result
                # across all of those chunks.
                latest_by_variable = {}

                for chunk in chunks:
                    chunk_identifier = psycopg2.sql.Identifier(*chunk.split('.', 1))

                    latest_query = psycopg2.sql.SQL("""
                        SELECT DISTINCT ON (variable_id)
                            variable_id,
                            measured,
                            code,
                            datetime
                        FROM {raw_data_chunk}
                        WHERE station_id = %s
                          AND variable_id = ANY(%s)
                        ORDER BY variable_id, datetime DESC
                    """).format(
                        raw_data_chunk=chunk_identifier
                    )

                    cursor.execute(
                        latest_query,
                        [
                            station_id,
                            list(affected_variable_ids),
                        ]
                    )

                    for (
                        variable_id,
                        measured,
                        code,
                        data_datetime,
                    ) in cursor.fetchall():

                        existing = latest_by_variable.get(variable_id)

                        if (
                            existing is None
                            or data_datetime > existing["datetime"]
                        ):
                            latest_by_variable[variable_id] = {
                                "measured": measured,
                                "code": code,
                                "datetime": data_datetime,
                            }

                # ---------------------------------------------------------
                # 9. Fallback for variables with no nearby observations
                # ---------------------------------------------------------
                unresolved_variable_ids = (
                    affected_variable_ids
                    - set(latest_by_variable.keys())
                )

                # Normally the latest remaining value will be found in the
                # nearby chunks. If it is not, the previous observation may
                # simply be older than 10 days.
                #
                # Only those unresolved variables fall back to raw_data,
                # preserving the chunk-based fast path for normal deletes.
                if unresolved_variable_ids:
                    cursor.execute(
                        queries["get_older_last_data"],
                        [
                            station_id,
                            list(unresolved_variable_ids),
                            request_start_range_dt,
                        ]
                    )

                    for (
                        variable_id,
                        measured,
                        code,
                        data_datetime,
                    ) in cursor.fetchall():
                        latest_by_variable[variable_id] = {
                            "measured": measured,
                            "code": code,
                            "datetime": data_datetime,
                        }

                # ---------------------------------------------------------
                # 10. Update StationVariable.last_data_*
                # ---------------------------------------------------------
                for variable_id, latest in latest_by_variable.items():
                    cursor.execute(
                        queries["update_stationvariable"],
                        [
                            latest["datetime"],
                            latest["measured"],
                            latest["code"],
                            station_id,
                            variable_id,
                        ]
                    )

                # ---------------------------------------------------------
                # 11. Clear last_data_* when no raw_data remains
                # ---------------------------------------------------------
                no_remaining_data_ids = (
                    affected_variable_ids
                    - set(latest_by_variable.keys())
                )

                if no_remaining_data_ids:
                    cursor.execute(
                        queries["clear_stationvariable"],
                        [
                            station_id,
                            list(no_remaining_data_ids),
                        ]
                    )

        conn.commit()

    return Response(
        {
            "deleted_rows": deleted_total,
            "message": f"Deleted {deleted_total} database row(s).",
        },
        status=status.HTTP_200_OK
    )


class MonthlyFormView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/data/monthly_form.html"
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # get station information
        context['station_list'] = Station.objects.filter(is_automatic=False, is_active=True, is_reference=False).values('id', 'name', 'code')

        # retrieves the ag_grid_config, the id's of columns which should be numbers and a dict of col id's mapped to wmocodevalues
        context['ag_grid_config'], context['num_validate_ids'], context['variable_ids'] = get_monthly_capture_config()

        # Get parameters from request or set default values
        station_id = self.request.GET.get('station_id', 'null')
        context['station_id'] = station_id
        # context['date'] = date

        # changing the date so that if reflects that users timezone
        offset = datetime.timedelta(minutes=(settings.TIMEZONE_OFFSET))
        fixed_tz = pytz.FixedOffset(settings.TIMEZONE_OFFSET)
        dt_object = datetime.datetime.now(pytz.UTC).astimezone(fixed_tz)

        # This will store it as a string like "2026-05"
        context['date'] = dt_object.strftime('%Y-%m')

        context['timezone_offset'] = offset

        return context



def get_monthly_capture_config():
    # variable symbols group in order of the physical monthly entry form
    variable_symbols = [
        'PRECIP', 'TEMPMAX', 'TEMPMIN', 'TEMPAVG', 
        'WNDMIL', 'WINDRUN', 'SUNSHNHR', 'EVAPINI', 
        'EVAPRES', 'EVAPPAN', 'TEMP', 'TEMPWB', 
        'TSOIL1', 'TSOIL4', 'DYTHND', 'DYFOG', 
        'DYHAIL', 'DYGAIL', 'TOTRAD', 'RH@TMAX', 
        'RHMAX', 'RHMIN'
    ]

    col_widths = [
        110, 110, 110, 110, 
        110, 110, 110, 110, 
        110, 110, 110, 110, 
        110, 110, 110, 110, 
        110, 110, 110, 110, 
        110, 110
    ]

    var_class_dict = {
        "temp-cols-group": ['TEMP', 'TEMPMAX', 'TEMPMIN', 'TEMPAVG', 'TEMPWB'],
        "precip-cols-group": ['PRECIP', 'EVAPRES', 'EVAPPAN', 'EVAPINI'],
        "misc-cols-group": ['DYHAIL', 'DYGAIL', 'DYTHND', 'DYFOG', 'SUNSHNHR', 'TOTRAD'],
        "hum-cols-group": ['RH@TMAX', 'RHMAX', 'RHMIN'],
        "wind-cols-group": ['WNDMIL', 'WINDRUN'],
        "soil-cols-group": ['TSOIL1', 'TSOIL4'],
    }

    # Get wmo code values to use in dropdown for code variables
    wmocodevalue_list = WMOCodeValue.objects.values('value', 'code_table_id')
    wmocodevalue_dict = {}
    for item in wmocodevalue_list:
        code_table_id = item['code_table_id']

        if code_table_id not in wmocodevalue_dict:
            wmocodevalue_dict[code_table_id] = []

        wmocodevalue_dict[code_table_id].append(item['value'])

    # Reverse mapping from symbol to class name
    symbol_to_class = {}
    for class_name, symbols in var_class_dict.items():
        for symbol in symbols:
            symbol_to_class[symbol] = class_name

    # Get a variable list using the order of variable_ids list and also check for symbols which are missing of don't exist
    variable_dict = {variable.symbol: variable for variable in Variable.objects.filter(symbol__in=variable_symbols)}
    if missing_symbols := [
        symbol for symbol in variable_symbols if symbol not in variable_dict
    ]:
        raise ValueError(f"Unable to Load the synop capture form. The following variable symbols are missing in the database: {missing_symbols}")
    
    variable_list = [variable_dict[variable_symbol] for variable_symbol in variable_symbols]

    # loadig the context with the required information to display the headers (id, name, code, col_width)
    context = [
        {
            "id": var.pk, 
            "name": var.name, 
            "synoptic_code": var.synoptic_code_form, 
            "var_type": var.variable_type.lower(),
            "col_width": col_widths[variable_list.index(var)],
            "col_class": symbol_to_class.get(var.symbol),
            "dropdown_codes": wmocodevalue_dict.get(var.code_table_id, []),
        } 
        for var in variable_list
        
    ]
    context.extend(
        (
            {
                "id": "remarks",
                "name": "Remarks",
                "synoptic_code": None,
                "col_width": 200,
                "col_class": "misc-cols-group",
            },
            {
                "id": "observer",
                "name": "Observer",
                "synoptic_code": None,
                "col_width": 250,
                "col_class": "misc-cols-group",
            },
        )
    )

    # get the id's of all variables which columns are numeric, the id's are stored as strings
    num_validate_ids = [str(var.pk) for var in variable_list if var.variable_type.lower() == "numeric"]
    # getting the id's of all variables
    variable_ids = [str(var.pk) for var in variable_list]

    return context, num_validate_ids, variable_ids



# wis2box dashboard page
class WIS2DashboardView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/wis2dashboard/wis2dashboard.html"
    
    def get_context_data(self, **kwargs):
        return super().get_context_data(**kwargs)


# to grap data for the wis2 dashboard
@wx_mapped_permission_required
def wis2dashboard_records_list(request):
    try:
        search_criteria = request.GET.get('search_criteria', '').strip().lower()
        
        if search_criteria == 'all':
            queryset = Wis2BoxPublish.objects.select_related("station")
        elif search_criteria == 'publishing':
            queryset = Wis2BoxPublish.objects.filter(publishing=True).select_related("station")
        elif search_criteria == 'publish_status':
            queryset = Wis2BoxPublish.objects.filter(publishing=True).select_related("station")
        elif search_criteria == 'not publishing':
            queryset = Wis2BoxPublish.objects.filter(publishing=False).select_related("station")
        elif search_criteria == 'trans pub':
            queryset = Wis2BoxPublish.objects.filter(publishing=True, hybrid=True).select_related("station")
        elif search_criteria == 'trans nonpub':
            queryset = Wis2BoxPublish.objects.filter(publishing=False, hybrid=True).select_related("station")
        else:
            queryset = Wis2BoxPublish.objects.select_related("station")
        
        if not queryset.exists():
            logger.info("No records found!")
            return JsonResponse({"error": "No records found"}, status=204)

        records = list(queryset.values(
            "id", 
            "publishing", 
            "station__id", 
            "station__name", 
            "station__wigos", 
            "station__is_automatic", 
            "station__is_synoptic", 
            "publish_success", 
            "publish_fail",
            "hybrid",
            "add_gts",
            "hybrid_station__name"
        ))

        # calculate the total success and fails to create the graph
        publish_success_count = 0
        publish_fail_count = 0

        for record in records:
            if not record['station__wigos']:
                record['station__wigos'] = "WIGOS ID NOT FOUND"

            station_status = []
            # getting the publishing status
            if record['publishing']:
                station_status.append("Publishing")

                # hybrid status
                if record['hybrid']:
                    station_status.append("Hybrid")

                # gts status
                if record['add_gts']:
                    station_status.append("GTS")

                # getting the automatic/manual status
                if record['station__is_automatic']:
                    station_status.append("Automatic")
                else:
                    station_status.append("Manual")

                # synoptic status
                if record['station__is_synoptic']:
                    station_status.append("Synoptic")
                    
            else:
                station_status.append("Not Publishing")

                # hybrid status
                if record['hybrid']:
                    station_status.append("Hybrid")

                # gts status
                if record['add_gts']:
                    station_status.append("GTS")

                # getting the automatic/manual status
                if record['station__is_automatic']:
                    station_status.append("Automatic")
                else:
                    station_status.append("Manual")

                # getting the synoptic status
                if record['station__is_synoptic']:
                    station_status.append("Synoptic")

            # adding the Status to the record object
            record['status'] = station_status

            publish_success_count += record['publish_success']
            publish_fail_count += record['publish_fail']

        if search_criteria == 'publish_status':
            return JsonResponse({"items": records, "publish_success": publish_success_count, "publish_fail": publish_fail_count}, encoder=DjangoJSONEncoder)
        
        return JsonResponse({"items": records}, encoder=DjangoJSONEncoder)

    except Exception as e:
        logger.error(f"An error occured: {e}")
        return JsonResponse({"error": str(e)}, status=500)
    

# to fetch publishig logs information
@wx_mapped_permission_required
def publishingLogs(request, pk):
    if request.method != "GET":
        return HttpResponseNotAllowed(["GET"])  # Only allow GET requests

    logs = Wis2BoxPublishLogs.objects.filter(publish_station__id=pk).values(
        "id", "created_at", "last_modified", "publish_station", 
        "success_log", "log", "wis2message_exist", "wis2message"
    )

    # getting station metadata
    station_metadata = Wis2BoxPublish.objects.filter(id=pk).values("station__name", "station__wigos", "publish_success", "publish_fail", "hybrid", "hybrid_station__name")
    
    return JsonResponse({"logs":list(logs), "station_metadata":list(station_metadata), "timezone_offset":settings.TIMEZONE_OFFSET}, safe=False)  # Convert QuerySet to list


# download wis2 logs
@wx_mapped_permission_required
def downloadWis2Logs(request, pk):
    """
    Downloads log files associated with a specific publish station (identified by pk) as a ZIP file.
    """
    logs = Wis2BoxPublishLogs.objects.filter(publish_station__id=pk)
    
    if not logs.exists():
        return HttpResponse("No logs found", status=404)
    
    temp_dir = tempfile.mkdtemp()
    zip_filename = os.path.join(temp_dir, f"logs_{pk}.zip")
    
    with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for log_entry in logs:
            # Format the timestamp for uniqueness and readability
            timestamp = localtime(log_entry.created_at).strftime("%Y-%m-%d_%H-%M-%S")
            file_name = f"{timestamp}-{log_entry.id}-logfile.txt"
            file_path = os.path.join(temp_dir, file_name)
            
            # Write log content to a temporary file
            with open(file_path, "w", encoding="utf-8") as log_file:
                log_file.write(log_entry.log)
            
            # Add the file to the ZIP archive
            zipf.write(file_path, arcname=file_name)
    
    # Read the ZIP file and prepare it for download
    with open(zip_filename, "rb") as zip_file:
        response = HttpResponse(zip_file.read(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="logs_{pk}.zip"'
    
    # Cleanup temporary files and directory
    for file in os.listdir(temp_dir):
        os.remove(os.path.join(temp_dir, file))
    os.rmdir(temp_dir)
    
    return response


# download wis2 message
@wx_mapped_permission_required
def downloadWis2Message(request, pk):
    """
    Downloads WIS2 messages associated with a specific publish station (identified by pk) as a ZIP file.
    """
    messages = Wis2BoxPublishLogs.objects.filter(publish_station__id=pk, wis2message_exist=True)
    
    if not messages.exists():
        return HttpResponse("No logs found", status=404)
    
    temp_dir = tempfile.mkdtemp()
    zip_filename = os.path.join(temp_dir, f"messages_{pk}.zip")
    
    with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for message in messages:
            # Format the timestamp for uniqueness and readability
            timestamp = localtime(message.created_at).strftime("%Y-%m-%d_%H-%M-%S")
            file_name = f"{timestamp}-{message.id}-messagefile.csv"
            file_path = os.path.join(temp_dir, file_name)
            
            # Write message content to a temporary file
            with open(file_path, "w", encoding="utf-8") as msg_file:
                msg_file.write(message.wis2message)
            
            # Add the file to the ZIP archive
            zipf.write(file_path, arcname=file_name)
    
    # Read the ZIP file and prepare it for download
    with open(zip_filename, "rb") as zip_file:
        response = HttpResponse(zip_file.read(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="messages_{pk}.zip"'
    
    # Cleanup temporary files and directory
    for file in os.listdir(temp_dir):
        os.remove(os.path.join(temp_dir, file))
    os.rmdir(temp_dir)
    
    return response

# to load the form to update local wis2 credential
@method_decorator(wx_mapped_permission_required, name="dispatch")
class LocalWisCredentialsUpdateView(generics.RetrieveUpdateAPIView):
    queryset = LocalWisCredentials.objects.all()
    serializer_class = serializers.LocalWisCredentialsSerializer

    def get_object(self):
        try:
            return LocalWisCredentials.load()  # Ensures only one instance is updated
        except Exception as e:
            logger.error(f'An error occurred while fetching LocalWisCredentials: {e}')
            raise


# to load the form to update regional wis2 credential
@method_decorator(wx_mapped_permission_required, name="dispatch")
class RegionalWisCredentialsUpdateView(generics.RetrieveUpdateAPIView):
    queryset = RegionalWisCredentials.objects.all()
    serializer_class = serializers.RegionalWisCredentialsSerializer

    def get_object(self):
        try:
            return RegionalWisCredentials.load()  # Ensures only one instance is updated
        except Exception as e:
            logger.error(f'An error occurred while fetching RegionalWisCredentials: {e}')
            raise


# to load the form to update the stations publishing settings
@method_decorator(wx_mapped_permission_required, name="dispatch")
class configWis2StationUpdateView(generics.RetrieveUpdateAPIView):
    queryset = Wis2BoxPublish.objects.all()
    serializer_class = serializers.Wis2BoxPublishSerializer

    def get_object(self):
        station_id = self.kwargs.get("pk")  # Get ID from URL
        try:
            return Wis2BoxPublish.objects.get(id=station_id)  # Fetch entry by ID
        except Exception as e:
            logger.error(f'An error occurred while fetching Wis2BoxPublish stations data: {e}')
            raise


# shows all stations which are currently set to wis2 publishing
@method_decorator(wx_mapped_permission_required, name="dispatch")
class Wis2BoxPublishListView(views.APIView):
    def get(self, request):
        # Query all the Wis2BoxPublish objects where publishing is True
        queryset = Wis2BoxPublish.objects.filter(publishing=True)
        
        # Serialize the queryset
        serializer = serializers.Wis2BoxPublishSerializerReadPublishing(queryset, many=True)
        
        # Return the serialized data as a response
        return Response(serializer.data, status=status.HTTP_200_OK)


class publishingOffsetViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Wis2PublishOffset.objects.all()
        

    def get_serializer_class(self):
        return serializers.Wis2PublishOffsetSerializerRead


@csrf_exempt
@wx_mapped_permission_required
def push_to_wis2box(request):
    if request.method == "POST":
        try:
            data = json.loads(request.body)
            station_id = int(data.get("stationId"))

            if not station_id:
                return JsonResponse({}, status=400)

            # attempt station push to wis2box
            wis2push_task = tasks.wis2publish_task_now.delay(station_id)

            return JsonResponse({"celery_task_id":wis2push_task.id}, status=200)
        except Exception as e:
            return JsonResponse({e}, status=500)

    return JsonResponse({}, status=405)  # Method Not Allowed



# updated synop capture form view
class SynopCaptureView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/data/synop_capture_form.html"
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # get synop station information
        context['station_list'] = Station.objects.filter(is_active=True, is_synoptic=True, is_automatic=False, is_reference=False).values('id', 'name', 'code')
        # retrieves the ag_grid_config, the id's of columns which should be numbers and a dict of col id's mapped to wmocodevalues
        context['ag_grid_config'], context['num_validate_ids'], context['variable_ids'] = get_synop_capture_config()

        # Get parameters from request or set default values
        station_id = self.request.GET.get('station_id', 'null')
        context['station_id'] = station_id
         # context['date'] = date

        # changing the date so that if reflects that users timezone
        offset = datetime.timedelta(minutes=(settings.TIMEZONE_OFFSET))
        dt_object = datetime.datetime.now() + offset

        context['date'] = dt_object.date()
        context['timezone_offset'] = offset

        return context    
    

def get_synop_capture_config():
    # List of variables, in order, for synoptic station input form
    # if a var is added/removed, do the same in the col_widths list

    # # variable symbols group in order of their relationship to each other
    # variable_symbols = [
    #     'RH', 'VISBY-km', 'WNDDIR', 'WNDSPD', 'TDEWPNT', 'TEMPWB', 
    #     'TEMP', 'TEMPMAX', 'TEMPMIN', 'PRESSTN', 'PRESSEA', 'BAR24C', 
    #     'PRECIND', 'PRECIP', 'PREC24H', 'PRECDUR', 'STSKY', 'PRSWX',
    #     'W1', 'W2', 'Nh', 'CLDTOT', 'LOWCLHFt', 'CL', 'CM', 'CH', 'DL', 
    #     'DM', 'DH', 'N1', 'C1', 'hhFt1', 'N2', 'C2', 'hhFt2', 'N3', 'C3', 
    #     'hhFt3', 'N4', 'C4', 'hhFt4', 'SpPhenom'
    # ]

    # # column widths in order of the variable_symbols list
    # col_widths = [
    #     200, 220, 200, 200, 200, 250, 250, 255, 250, 200, 
    #     250, 250, 200, 200, 250, 250, 200, 200, 200, 200, 
    #     250, 200, 200, 200, 200, 200, 200, 200, 200, 200, 
    #     200, 200, 200, 200, 200, 200, 200, 200, 200, 200, 
    #     200, 200, 200, 200, 200, 200, 200, 200, 200, 200, 
    #     500, 200
    # ]

    # Get the table order (controlled by var symbol) from the DB
    config = (
        SynopTableConfiguration.objects
        .select_related('variable')
        .order_by('order')
    )

    variable_symbols = [item.variable.symbol for item in config]

    # if no order present in table use the default.
    if not variable_symbols:

        # variable symbols group in order of the physical synop entry form
        variable_symbols = [
            'PRECIND', 'LOWCLHFt', 'VISBY-km',
            'CLDTOT', 'WNDDIR', 'WNDSPD', 'TEMP', 'TDEWPNT', 'TEMPWB',
            'RH', 'PRESSTN', 'PRESSEA', 'BAR24C', 'PRECIP', 'PREC24H', 'PRECDUR', 'PRSWX',
            'W1', 'W2', 'Nh', 'CL', 'CM', 'CH', 'STSKY',
            'DL', 'DM', 'DH', 'TEMPMAX', 'TEMPMIN', 'N1', 'C1', 'hhFt1',
            'N2', 'C2', 'hhFt2', 'N3', 'C3', 'hhFt3', 'N4', 'C4', 'hhFt4', 'SpPhenom'
        ]

    col_widths = [
        110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 
        110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 
        110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 
        110, 110, 110, 110, 110, 110, 110, 110, 110, 110, 
        110, 110
    ]

    var_class_dict = {
        "misc-cols-group": ['RH', 'VISBY-km', 'SpPhenom'],
        "wind-cols-group": ['WNDDIR', 'WNDSPD'],
        "temp-cols-group": ['TDEWPNT', 'TEMPWB', 'TEMP', 'TEMPMAX', 'TEMPMIN'],
        "pressure-cols-group": ['PRESSTN', 'PRESSEA', 'BAR24C'],
        "precip-cols-group": ['PRECIND', 'PRECIP', 'PREC24H', 'PRECDUR'],
        "sky-cols-group": ['STSKY', 'PRSWX', 'W1', 'W2'],
        "cloud-cols-group": ['Nh', 'CLDTOT', 'LOWCLHFt', 'CL', 'CM', 'CH', 
                            'DL', 'DM', 'DH', 'N1', 'C1', 'hhFt1', 'N2', 'C2', 
                            'hhFt2', 'N3', 'C3', 'hhFt3', 'N4', 'C4', 'hhFt4'],
    }

    # Get wmo code values to use in dropdown for code variables
    wmocodevalue_list = WMOCodeValue.objects.values('value', 'code_table_id')
    wmocodevalue_dict = {}
    for item in wmocodevalue_list:
        code_table_id = item['code_table_id']

        if code_table_id not in wmocodevalue_dict:
            wmocodevalue_dict[code_table_id] = []

        wmocodevalue_dict[code_table_id].append(item['value'])

    # Reverse mapping from symbol to class name
    symbol_to_class = {}
    for class_name, symbols in var_class_dict.items():
        for symbol in symbols:
            symbol_to_class[symbol] = class_name

    # var id's which should have a calculate action (24 hr barometric change, 24 hr precipitation)
    calc_action = [4055, 4057]

    # Get a variable list using the order of variable_ids list and also check for symbols which are missing of don't exist
    variable_dict = {variable.symbol: variable for variable in Variable.objects.filter(symbol__in=variable_symbols)}
    if missing_symbols := [
        symbol for symbol in variable_symbols if symbol not in variable_dict
    ]:
        raise ValueError(f"Unable to Load the synop capture form. The following variable symbols are missing in the database: {missing_symbols}")
    
    variable_list = [variable_dict[variable_symbol] for variable_symbol in variable_symbols]

    # loadig the context with the required information to display the headers (id, name, synoptic_code, col_width)
    context = [
        {
            "id": var.pk, 
            "name": var.name, 
            "synoptic_code": var.synoptic_code_form, 
            "var_type": var.variable_type.lower(),
            "col_width": col_widths[variable_list.index(var)],
            "col_class": symbol_to_class.get(var.symbol),
            "dropdown_codes": wmocodevalue_dict.get(var.code_table_id, []),
            "calc_action": True if var.pk in calc_action else False,
        } 
        for var in variable_list
        
    ]
    context.extend(
        (
            {
                "id": "remarks",
                "name": "Remarks",
                "synoptic_code": None,
                "col_width": 200,
                "col_class": "misc-cols-group",
            },
            {
                "id": "observer",
                "name": "Observer",
                "synoptic_code": None,
                "col_width": 250,
                "col_class": "misc-cols-group",
            },
        )
    )

    # get the id's of all variables which columns are numeric, the id's are stored as strings
    num_validate_ids = [str(var.pk) for var in variable_list if var.variable_type.lower() == "numeric"]
    # getting the id's of all variables
    variable_ids = [str(var.pk) for var in variable_list]

    return context, num_validate_ids, variable_ids


# Receive columns which were cleared in the Synop form and remove
# their corresponding raw_data entries.
#
# Similar to synop_delete, except this can handle multiple hours
# in a single request.
@api_view(['POST'])
@wx_mapped_permission_required
def synop_capture_update_empty_col(request):
    # ---------------------------------------------------------------------
    # 1. Extract request data
    # ---------------------------------------------------------------------
    request_date_str = request.GET.get('date')
    station_id = request.GET.get('station_id')
    empty_cols_data = request.data.get('empty_cols_data')

    # Basic validation.
    if not request_date_str or not station_id or empty_cols_data is None:
        return JsonResponse(
            {
                "message": (
                    "Invalid request. 'date', 'station_id', and "
                    "'empty_cols_data' must be provided."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    if not isinstance(empty_cols_data, dict):
        return JsonResponse(
            {
                "message": (
                    "Invalid request. 'empty_cols_data' must be "
                    "an object keyed by hour."
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ---------------------------------------------------------------------
    # 2. Validate date and station
    # ---------------------------------------------------------------------
    try:
        request_date = datetime.datetime.strptime(
            request_date_str,
            '%Y-%m-%d'
        )
    except ValueError:
        return JsonResponse(
            {
                "message": (
                    "Invalid date format. "
                    "The expected date format is 'YYYY-MM-DD'"
                )
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    try:
        station_id = int(station_id)
        station = Station.objects.get(id=station_id)
    except (TypeError, ValueError):
        return JsonResponse(
            {"message": "Invalid station_id."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    except Station.DoesNotExist:
        return JsonResponse(
            {"message": "Station not found"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    station_tz = pytz.FixedOffset(station.utc_offset_minutes)

    # Daily summary tasks use the station-local calendar date.
    local_date = request_date.date()

    # ---------------------------------------------------------------------
    # 3. Validate every hour/variable list BEFORE touching the database
    # ---------------------------------------------------------------------
    delete_requests = []

    for hour_key, variable_id_list in empty_cols_data.items():
        try:
            hour = int(hour_key)
        except (TypeError, ValueError):
            return JsonResponse(
                {"message": f"Invalid hour value: {hour_key}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if hour < 0 or hour > 23:
            return JsonResponse(
                {
                    "message": (
                        f"Hour must be between 0 and 23. "
                        f"Received: {hour}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if variable_id_list is None:
            return JsonResponse(
                {
                    "message": (
                        f"variable_ids must be provided for hour {hour}."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not isinstance(variable_id_list, (list, tuple)):
            return JsonResponse(
                {
                    "message": (
                        f"variable_ids for hour {hour} must be a list."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Nothing was cleared for this hour.
        if not variable_id_list:
            continue

        try:
            variable_id_list = [
                int(v) for v in variable_id_list
            ]
        except (TypeError, ValueError):
            return JsonResponse(
                {
                    "message": (
                        f"Invalid variable_ids for hour {hour}. "
                        "All variable IDs must be integers."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Build the station-local observation datetime.
        #
        # Example:
        #   date = 2026-09-06
        #   hour = 13
        #   station offset = -360
        #
        # becomes:
        #   2026-09-06 13:00:00-06:00
        local_datetime = request_date.replace(
            hour=hour,
            minute=0,
            second=0,
            microsecond=0,
        )

        request_datetime = station_tz.localize(local_datetime)

        delete_requests.append({
            "hour": hour,
            "datetime": request_datetime,
            "variable_ids": variable_id_list,
        })

    # Nothing was actually requested for deletion.
    if not delete_requests:
        return Response(
            {
                "deleted_rows": 0,
                "message": "No cleared Synop values to delete."
            },
            status=status.HTTP_200_OK,
        )

    # ---------------------------------------------------------------------
    # 4. Determine the chunk search window ONCE
    # ---------------------------------------------------------------------
    # All observations belong to the same selected local date, so there is
    # no need to call show_chunks() separately for every hour.
    earliest_datetime = min(
        item["datetime"] for item in delete_requests
    )

    latest_datetime = max(
        item["datetime"] for item in delete_requests
    )

    request_start_range_dt = (
        earliest_datetime - datetime.timedelta(days=10)
    )

    request_end_range_dt = (
        latest_datetime + datetime.timedelta(days=10)
    )

    queries = {
        "grab_relevant_chunks": """
            SELECT show_chunks(
                'raw_data',
                newer_than => %s,
                older_than => %s
            )
        """,

        "create_daily_summary": """
            INSERT INTO wx_dailysummarytask (
                station_id,
                date,
                created_at,
                updated_at
            )
            VALUES (%s, %s, now(), now())
            ON CONFLICT DO NOTHING
        """,

        "create_hourly_summary": """
            INSERT INTO wx_hourlysummarytask (
                station_id,
                datetime,
                created_at,
                updated_at
            )
            VALUES (%s, %s, now(), now())
            ON CONFLICT DO NOTHING
        """,

        # Get StationVariable metadata only for variables from which
        # rows were actually deleted.
        "get_stationvariables": """
            SELECT variable_id, last_data_datetime
            FROM wx_stationvariable
            WHERE station_id = %s
              AND variable_id = ANY(%s)
        """,

        # Fallback for affected variables whose previous observation
        # is older than the nearby chunk window.
        "get_older_last_data": """
            SELECT DISTINCT ON (variable_id)
                variable_id,
                measured,
                code,
                datetime
            FROM raw_data
            WHERE station_id = %s
              AND variable_id = ANY(%s)
              AND datetime < %s
            ORDER BY variable_id, datetime DESC
        """,

        "update_stationvariable": """
            UPDATE wx_stationvariable
            SET last_data_datetime = %s,
                last_data_value = %s,
                last_data_code = %s
            WHERE station_id = %s
              AND variable_id = %s
        """,

        "clear_stationvariable": """
            UPDATE wx_stationvariable
            SET last_data_datetime = NULL,
                last_data_value = NULL,
                last_data_code = NULL
            WHERE station_id = %s
              AND variable_id = ANY(%s)
        """,
    }

    deleted_total = 0

    # Store exactly which datetime(s) were deleted for each variable.
    #
    # Example:
    # {
    #     61: {10:00, 11:00},
    #     0:  {13:00}
    # }
    deleted_datetimes_by_variable = {}

    with psycopg2.connect(
        settings.SURFACE_CONNECTION_STRING
    ) as conn:
        with conn.cursor() as cursor:

            # -------------------------------------------------------------
            # 5. Grab relevant Timescale chunks once
            # -------------------------------------------------------------
            cursor.execute(
                queries["grab_relevant_chunks"],
                [
                    request_start_range_dt,
                    request_end_range_dt,
                ]
            )

            chunks = [row[0] for row in cursor.fetchall()]

            # -------------------------------------------------------------
            # 6. Delete cleared Synop values
            # -------------------------------------------------------------
            for delete_request in delete_requests:
                request_datetime = delete_request["datetime"]
                variable_id_list = delete_request["variable_ids"]

                hour_deleted_count = 0

                for chunk in chunks:
                    chunk_identifier = psycopg2.sql.Identifier(
                        *chunk.split('.', 1)
                    )

                    delete_query = psycopg2.sql.SQL("""
                        DELETE FROM {raw_data_chunk}
                        WHERE station_id = %s
                          AND variable_id = ANY(%s)
                          AND datetime = %s
                          AND is_daily = FALSE
                        RETURNING variable_id
                    """).format(
                        raw_data_chunk=chunk_identifier
                    )

                    cursor.execute(
                        delete_query,
                        [
                            station_id,
                            variable_id_list,
                            request_datetime,
                        ]
                    )

                    deleted_rows = cursor.fetchall()

                    hour_deleted_count += len(deleted_rows)
                    deleted_total += len(deleted_rows)

                    for row in deleted_rows:
                        variable_id = row[0]

                        deleted_datetimes_by_variable.setdefault(
                            variable_id,
                            set()
                        ).add(request_datetime)

                # Only queue the hourly summary if something was
                # actually deleted for this hour.
                if hour_deleted_count > 0:
                    cursor.execute(
                        queries["create_hourly_summary"],
                        [
                            station_id,
                            request_datetime,
                        ]
                    )

            # -------------------------------------------------------------
            # 7. Queue daily summary recalculation
            # -------------------------------------------------------------
            # Only one daily-summary task is needed because every edited
            # hour belongs to the same station-local date.
            if deleted_total > 0:
                cursor.execute(
                    queries["create_daily_summary"],
                    [
                        station_id,
                        local_date,
                    ]
                )

            # -------------------------------------------------------------
            # 8. Determine which StationVariable.last_data_* values
            #    were actually deleted
            # -------------------------------------------------------------
            deleted_variable_ids = list(
                deleted_datetimes_by_variable.keys()
            )

            affected_variable_ids = set()

            if deleted_variable_ids:
                cursor.execute(
                    queries["get_stationvariables"],
                    [
                        station_id,
                        deleted_variable_ids,
                    ]
                )

                for variable_id, last_data_datetime in cursor.fetchall():
                    deleted_datetimes = (
                        deleted_datetimes_by_variable.get(
                            variable_id,
                            set()
                        )
                    )

                    if last_data_datetime in deleted_datetimes:
                        affected_variable_ids.add(variable_id)

            # -------------------------------------------------------------
            # 9. Repair StationVariable.last_data_* only when needed
            # -------------------------------------------------------------
            if affected_variable_ids:
                latest_by_variable = {}

                # Search the already-selected nearby chunks first.
                for chunk in chunks:
                    chunk_identifier = psycopg2.sql.Identifier(
                        *chunk.split('.', 1)
                    )

                    latest_query = psycopg2.sql.SQL("""
                        SELECT DISTINCT ON (variable_id)
                            variable_id,
                            measured,
                            code,
                            datetime
                        FROM {raw_data_chunk}
                        WHERE station_id = %s
                          AND variable_id = ANY(%s)
                        ORDER BY variable_id, datetime DESC
                    """).format(
                        raw_data_chunk=chunk_identifier
                    )

                    cursor.execute(
                        latest_query,
                        [
                            station_id,
                            list(affected_variable_ids),
                        ]
                    )

                    for (
                        variable_id,
                        measured,
                        code,
                        data_datetime,
                    ) in cursor.fetchall():

                        current_latest = latest_by_variable.get(
                            variable_id
                        )

                        if (
                            current_latest is None
                            or data_datetime >
                            current_latest["datetime"]
                        ):
                            latest_by_variable[variable_id] = {
                                "measured": measured,
                                "code": code,
                                "datetime": data_datetime,
                            }

                # ---------------------------------------------------------
                # 10. Fallback for observations older than nearby chunks
                # ---------------------------------------------------------
                unresolved_variable_ids = (
                    affected_variable_ids
                    - set(latest_by_variable.keys())
                )

                if unresolved_variable_ids:
                    cursor.execute(
                        queries["get_older_last_data"],
                        [
                            station_id,
                            list(unresolved_variable_ids),
                            request_start_range_dt,
                        ]
                    )

                    for (
                        variable_id,
                        measured,
                        code,
                        data_datetime,
                    ) in cursor.fetchall():

                        latest_by_variable[variable_id] = {
                            "measured": measured,
                            "code": code,
                            "datetime": data_datetime,
                        }

                # ---------------------------------------------------------
                # 11. Update last_data_* from latest remaining observations
                # ---------------------------------------------------------
                for variable_id, latest in latest_by_variable.items():
                    cursor.execute(
                        queries["update_stationvariable"],
                        [
                            latest["datetime"],
                            latest["measured"],
                            latest["code"],
                            station_id,
                            variable_id,
                        ]
                    )

                # If absolutely no raw_data remains for an affected
                # variable, clear its last_data_* metadata.
                no_remaining_data_ids = (
                    affected_variable_ids
                    - set(latest_by_variable.keys())
                )

                if no_remaining_data_ids:
                    cursor.execute(
                        queries["clear_stationvariable"],
                        [
                            station_id,
                            list(no_remaining_data_ids),
                        ]
                    )

        conn.commit()

    return Response(
        {
            "deleted_rows": deleted_total,
            "message": f"Deleted {deleted_total} database row(s).",
        },
        status=status.HTTP_200_OK,
    )


def get_static_assets_dir():
    """
    Determine the static folder to use for reading/writing files.
    Priority:
      1. settings.STATIC_ROOT (when set, eg. production after collectstatic)
      2. first entry of settings.STATICFILES_DIRS (if any)
      3. <BASE_DIR>/static (sane project-level default)
    """
    if getattr(settings, "STATIC_ROOT", None):
        return settings.STATIC_ROOT
    
    sfd = getattr(settings, "STATICFILES_DIRS", None)

    if sfd:
        # pick first entry if it's a string
        if isinstance(sfd, (list, tuple)) and sfd:
            return sfd[0]
        if isinstance(sfd, str):
            return sfd
    # fallback to project static folder
    return os.path.join(settings.BASE_DIR, "static")



# Mapping keys -> file names in the static folder (whitelist) - ORG LOGO
ORGANIZATION_LOGO_FILES = {
    "organization_logo": "images/org_logo.png",
}

ALLOWED_LOGO_EXTENSIONS = {".png"}

MAX_LOGO_SIZE_BYTES = 15 * 1024 * 1024  # 15 MB


@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(["POST"]), name="dispatch")
class UploadOrDeleteOrganizationLogoView(View):
    """
    Handles POST requests for uploading or deleting the whitelisted organization logo.
    Expected POST fields:
      - action: 'upload' or 'delete'
      - key: must be 'organization_logo'
      - file: (for upload) the uploaded file in request.FILES['file']
    """

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        key = request.POST.get("key")

        if action not in ("upload", "delete") or key not in ORGANIZATION_LOGO_FILES:
            return HttpResponseBadRequest("Invalid action or key")

        static_dir = get_static_assets_dir()
        target_filename = ORGANIZATION_LOGO_FILES[key]
        target_path = os.path.join(static_dir, target_filename)

        os.makedirs(os.path.dirname(target_path), exist_ok=True)

        if action == "upload":
            uploaded = request.FILES.get("file")
            if not uploaded:
                return JsonResponse(
                    {"success": False, "message": "No file provided."},
                    status=400,
                )

            # Validate file size
            if uploaded.size > MAX_LOGO_SIZE_BYTES:
                return JsonResponse(
                    {
                        "success": False,
                        "message": "File exceeds the 15 MB size limit.",
                    },
                    status=400,
                )

            # Validate uploaded extension
            _, uploaded_ext = os.path.splitext(uploaded.name)
            if uploaded_ext.lower() not in ALLOWED_LOGO_EXTENSIONS:
                return JsonResponse(
                    {
                        "success": False,
                        "message": "Disallowed file extension. Only PNG is allowed.",
                    },
                    status=400,
                )

            # Validate target extension too, for safety/consistency
            _, target_ext = os.path.splitext(target_filename)
            if target_ext.lower() not in ALLOWED_LOGO_EXTENSIONS:
                return JsonResponse(
                    {
                        "success": False,
                        "message": "Configured target file extension is not allowed.",
                    },
                    status=500,
                )

            try:
                if os.path.exists(target_path):
                    try:
                        os.remove(target_path)
                    except Exception:
                        pass

                with open(target_path, "wb") as dest:
                    for chunk in uploaded.chunks():
                        dest.write(chunk)

                ts = os.path.getmtime(target_path)
                dt = datetime_constructor.fromtimestamp(ts, timezone.utc) + timedelta(
                    minutes=settings.TIMEZONE_OFFSET
                )
                formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")

                return JsonResponse(
                    {
                        "success": True,
                        "filename": os.path.basename(target_filename),
                        "uploadDate": formatted_time,
                        "key": key,
                    }
                )
            except Exception as exc:
                return JsonResponse(
                    {"success": False, "message": str(exc)},
                    status=500,
                )

        # action == delete
        try:
            if os.path.exists(target_path) and os.path.isfile(target_path):
                os.remove(target_path)

            return JsonResponse({"success": True})
        except Exception as exc:
            return JsonResponse(
                {"success": False, "message": str(exc)},
                status=500,
            )


@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(["GET"]), name="dispatch")
class DownloadOrganizationLogoView(View):
    """
    Streams the whitelisted organization logo back to the client for download.
    URL expected to pass 'key' as a path parameter.
    """

    def get(self, request, key, *args, **kwargs):
        if key not in ORGANIZATION_LOGO_FILES:
            raise Http404("Invalid key")

        static_dir = get_static_assets_dir()
        filename = ORGANIZATION_LOGO_FILES[key]
        path = os.path.join(static_dir, filename)

        if not os.path.exists(path) or not os.path.isfile(path):
            raise Http404("File not found")

        response = FileResponse(open(path, "rb"), as_attachment=True, filename=os.path.basename(filename))
        response["Last-Modified"] = http_date(os.path.getmtime(path))
        return response


@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(["GET"]), name="dispatch")
class OrganizationLogoDetailsView(View):
    """
    Returns metadata about the current organization logo.
    """

    def get(self, request, *args, **kwargs):
        key = "organization_logo"

        static_dir = get_static_assets_dir()
        target_filename = ORGANIZATION_LOGO_FILES[key]
        target_path = os.path.join(static_dir, target_filename)

        if not os.path.exists(target_path) or not os.path.isfile(target_path):
            return JsonResponse(
                {
                    "hasFile": False,
                    "filename": "",
                    "uploadDate": "",
                    "previewUrl": "",
                    "key": key,
                }
            )

        ts = os.path.getmtime(target_path)
        dt = datetime_constructor.fromtimestamp(ts, timezone.utc) + timedelta(
            minutes=settings.TIMEZONE_OFFSET
        )
        formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")

        return JsonResponse(
            {
                "hasFile": True,
                "filename": os.path.basename(target_filename),
                "uploadDate": formatted_time,
                "previewUrl": f"{settings.STATIC_URL}{target_filename}?v={int(ts)}",
                "key": key,
            }
        )



# Mapping keys -> file names in the static folder (whitelist) - SPATIAL
SPATIAL_SHAPE_FILES = {
    "shape": "shape.png",
    "watersheds": "Watersheds.geojson",
    "national": "NationalWaters.geojson",
    "gwp": "GWP_Campur.geojson",
    "basemap": "Basemap.geojson",
}

# Allowed extensions for each target file (basic safety)
ALLOWED_EXTENSIONS = {".png", ".geojson"}


@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(['POST']), name='dispatch')
class SaveSynopOrderView(LoginRequiredMixin, View):
    def post(self, request):
        try:
            payload = json.loads(request.body)

            rows = payload['variables']

            if not isinstance(rows, list) or not rows:
                raise ValueError('Expected a non-empty variables array')

            ids = [row['variable_id'] for row in rows]

            orders = [row['order'] for row in rows]

            if any(type(value) is not int or value < 0 for value in ids):
                raise ValueError('Invalid variable ID')

            if len(set(ids)) != len(ids):
                raise ValueError('Duplicate variable IDs')

            if orders != list(range(1, len(rows) + 1)):
                raise ValueError('Order must be consecutive, beginning at 1')

        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            return JsonResponse({'success': False, 'message': 'Invalid SYNOP order payload'}, status=400)

        with transaction.atomic():
            configured_ids = set(
                SynopTableConfiguration.objects.values_list('variable_id', flat=True)
            )

            if set(ids) != configured_ids:
                return JsonResponse({
                    'success': False,
                    'message': 'SYNOP configuration changed. Reload the page before saving.',
                }, status=409)

            # Delete + insert is one atomic operation; any insert failure rolls back.
            SynopTableConfiguration.objects.all().delete()
            
            SynopTableConfiguration.objects.bulk_create([
                SynopTableConfiguration(variable_id=variable_id, order=i + 1)
                for i, variable_id in enumerate(ids)
            ])

        return JsonResponse({'success': True})


def stat_file_info(path):
    """Return dict with existence and mtime string for template use"""
    if os.path.exists(path) and os.path.isfile(path):
        ts = os.path.getmtime(path)
        dt = datetime_constructor.fromtimestamp(ts, timezone.utc) + timedelta(minutes=settings.TIMEZONE_OFFSET)
        formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")

        mtime = formatted_time
        return {"exists": True, "mtime": mtime}
    return {"exists": False, "mtime": None}


@method_decorator(require_http_methods(["GET"]), name="dispatch")
class SystemManagementView(WxPermissionRequiredMixin, LoginRequiredMixin,  TemplateView):

    template_name = "wx/system_management.html"

    def get_context_data(self, **kwargs):
        static_dir = get_static_assets_dir()
        options = []
        labels = {
            "shape": "Shape (image)",
            "watersheds": "Watersheds",
            "national": "National Waters",
            "gwp": "GWP - Campur",
            "basemap": "Basemap",
        }

        for key, filename in SPATIAL_SHAPE_FILES.items():
            file_path = os.path.join(static_dir, filename)
            info = stat_file_info(file_path)
            # build a relative download URL that the Vue client can use
            download_url = f"/documents/spatial/files/download/{key}/"
            options.append(
                {
                    "key": key,
                    "label": labels.get(key, filename),
                    "description": filename,
                    "hasFile": info["exists"],
                    "filename": filename if info["exists"] else None,
                    "uploadDate": info["mtime"],
                    "downloadUrl": download_url,
                }
            )

        ctx = super().get_context_data(**kwargs)

        ctx["options_json"] = json.dumps(options)

        # get synop form order:
        ctx["synop_variables"] = [
            {
                "variable_id": row.variable_id,
                "symbol": row.variable.symbol,
                "name": row.variable.name,
                "order": row.order,
            }
            for row in (
                SynopTableConfiguration.objects
                .select_related("variable")
                .order_by("order", "pk")
            )
        ]

        return ctx
    

@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(["POST"]), name="dispatch")
class UploadOrDeleteSpatialFilesView(View):
    """
    Handles POST requests for uploading or deleting a whitelisted static file.
    Expected POST fields:
      - action: 'upload' or 'delete'
      - key: one of FILES keys
      - file: (for upload) the uploaded file in request.FILES['file']
    """

    # # This is the only “permission” string you need to supply:
    # permission_required = "Configuration Settings - Full Access"

    # # If you want a custom 403 page instead of redirecting to login again, explicitly set:
    # raise_exception = True

    def post(self, request, *args, **kwargs):
        action = request.POST.get("action")
        key = request.POST.get("key")
        if action not in ("upload", "delete") or key not in SPATIAL_SHAPE_FILES:
            return HttpResponseBadRequest("Invalid action or key")

        static_dir = get_static_assets_dir()
        target_filename = SPATIAL_SHAPE_FILES[key]
        target_path = os.path.join(static_dir, target_filename)

        os.makedirs(os.path.dirname(target_path), exist_ok=True)

        if action == "upload":
            uploaded = request.FILES.get("file")
            if not uploaded:
                return JsonResponse({"success": False, "message": "No file provided."}, status=400)

            # Basic safety: ensure the target filename's extension is allowed
            _, ext = os.path.splitext(target_filename)
            if ext.lower() not in ALLOWED_EXTENSIONS:
                return JsonResponse({"success": False, "message": "Disallowed file extension."}, status=400)

            try:
                # Remove previous file if exists
                if os.path.exists(target_path):
                    try:
                        os.remove(target_path)
                    except Exception:
                        # ignore removal errors and continue to overwrite
                        pass

                # Save new file content
                with open(target_path, "wb") as dest:
                    for chunk in uploaded.chunks():
                        dest.write(chunk)

                ts = os.path.getmtime(target_path)
                dt = datetime_constructor.fromtimestamp(ts, timezone.utc) + timedelta(minutes=settings.TIMEZONE_OFFSET)
                formatted_time = dt.strftime("%Y-%m-%d %H:%M:%S")

                mtime = formatted_time

                return JsonResponse({"success": True, "filename": target_filename, "uploadDate": mtime})
            except Exception as exc:
                return JsonResponse({"success": False, "message": str(exc)}, status=500)

        # action == delete
        try:
            if os.path.exists(target_path) and os.path.isfile(target_path):
                os.remove(target_path)
            return JsonResponse({"success": True})
        except Exception as exc:
            return JsonResponse({"success": False, "message": str(exc)}, status=500)


@method_decorator(wx_mapped_permission_required, name="dispatch")
@method_decorator(require_http_methods(["GET"]), name="dispatch")
class DownloadSpatialFilesView(View):
    """
    Streams a whitelisted static file back to the client for download.
    URL expected to pass 'key' as a path parameter.
    """

    # # This is the only “permission” string you need to supply:
    # permission_required = "Configuration Settings - Full Access"

    # # If you want a custom 403 page instead of redirecting to login again, explicitly set:
    # raise_exception = True

    def get(self, request, key, *args, **kwargs):
        if key not in SPATIAL_SHAPE_FILES:
            raise Http404("Invalid key")

        static_dir = get_static_assets_dir()
        filename = SPATIAL_SHAPE_FILES[key]
        path = os.path.join(static_dir, filename)
        if not os.path.exists(path) or not os.path.isfile(path):
            raise Http404("File not found")

        response = FileResponse(open(path, "rb"), as_attachment=True, filename=filename)
        response["Last-Modified"] = http_date(os.path.getmtime(path))
        return response


def calculate_agromet_summary_df_statistics(df: pd.DataFrame) -> list:
    """
    Calculates summary statistics (min, max, average, and standard deviation) for numeric columns
    in the input DataFrame, grouped by 'station' and 'variable_id'. The results are appended to
    the original DataFrame as new rows.

    Args:
        df (pd.DataFrame): Input DataFrame containing the following columns:
                           - 'station': Identifier for the station.
                           - 'variable_id': Identifier for the variable.
                           - 'month': Month of the observation (optional).
                           - 'year': Year of the observation.
                           - Other columns: Numeric variables (e.g., temperature, humidity).

    Returns:
        list: A list of dictionaries, where each dictionary represents a row in the resulting DataFrame.
              The rows include the original data as well as new rows for the calculated statistics.
              Each dictionary has keys corresponding to the DataFrame columns, with additional rows
              for 'MIN', 'MAX', 'AVG', and 'STD' values. The calculated statistics symbols are present in the 'year' column. 
    """

    index = ['station', 'variable_id', 'month', 'year']
    agg_cols = [col for col in df.columns if (col not in index) and not col.endswith("(% of days)")]
    grouped = df.groupby(['station', 'variable_id'])
    
    def calculate_stats(group):
        min_values = group[agg_cols].min()
        max_values = group[agg_cols].max()
        avg_values = group[agg_cols].mean().round(1)
        std_values = group[agg_cols].std().round(1)
        sum_values = group[agg_cols].sum().round(1)

        stats_dict = {}
        for col in agg_cols:
            stats_dict[col] = [min_values[col], max_values[col], avg_values[col], std_values[col], sum_values[col]]
        
        # Add metadata for the new rows
        stats_dict['station'] = group.name[0]  # Station name from the group key
        stats_dict['variable_id'] = group.name[1]  # Variable ID from the group key
        stats_dict['year'] = ['MIN', 'MAX', 'AVG', 'STD', 'SUM']  # Labels for the new rows
        
        new_rows = pd.DataFrame(stats_dict)
        
        # Append the new rows to the original group
        return pd.concat([group, new_rows], ignore_index=True)
    
    # Apply the helper function to each group and combine the results
    result_df = grouped.apply(calculate_stats).reset_index(drop=True)
    result_df = result_df.fillna('')
    data = result_df.to_dict(orient='records')

    return data


def get_agromet_summary_df_min_max(df: pd.DataFrame) -> dict:
    """
    Generates a summary dictionary containing the minimum and maximum values for each variable
    at each station, along with the corresponding time periods (month/year or year).

    Args:
        df (pd.DataFrame): Input DataFrame containing the following columns:
                            - 'station': Identifier for the station.
                            - 'variable_id': Identifier for the variable.
                            - 'month' (optional): Month of the observation.
                            - 'year': Year of the observation.
                            - Other columns: Numeric variables (e.g., temperature, humidity).

    Returns:
        dict: A nested dictionary with the following structure:
              {
                  "station_1": {
                      "variable_id_1": {
                          "variable_name_1": {
                              "min": [{"month": X, "year": Y}, ...],  # Records for min value
                              "max": [{"month": X, "year": Y}, ...]   # Records for max value
                          },
                          ...
                      },
                      ...
                  },
                  ...
              }
              If 'month' is not present in the input DataFrame, the "month" key is omitted.
    """

    index = ['month', 'year'] if 'month' in df.columns else ['year']
    grouped = df.groupby(['station', 'variable_id'] + index)
    agg_df = grouped.agg(['min', 'max']).reset_index()
    # Flatten the MultiIndex columns
    agg_df.columns = [f"{col[0]}_{col[1]}" if col[1] else col[0] for col in agg_df.columns]
    
    # Initialize the result dictionary
    minMaxDict = {}
    for (station, variable_id), group in agg_df.groupby(['station', 'variable_id']):
        station = str(station)
        variable_id = str(variable_id)
        
        if station not in minMaxDict:
            minMaxDict[station] = {}
        if variable_id not in minMaxDict[station]:
            minMaxDict[station][variable_id] = {}
        
        # Iterate over each column (excluding index columns)
        for col in df.columns:
            if col not in ['station', 'variable_id'] + index:
                col_min = group[f"{col}_min"].min()
                col_max = group[f"{col}_max"].max()
                
                # Find records corresponding to min and max values
                min_records = group[group[f"{col}_min"] == col_min][index].to_dict('records')
                max_records = group[group[f"{col}_max"] == col_max][index].to_dict('records')
                
                # Convert numpy types to native Python types
                def convert_types(records):
                    for record in records:
                        for key, value in record.items():
                            if isinstance(value, (np.integer, np.floating)):
                                record[key] = int(value) if isinstance(value, np.integer) else float(value)
                    return records
                
                min_records = convert_types(min_records)
                max_records = convert_types(max_records)
                
                minMaxDict[station][variable_id][str(col)] = {'min': min_records, 'max': max_records}
    
    return minMaxDict


@api_view(['GET'])
@wx_mapped_permission_required
def get_agromet_summary_data(request):
    try:
        requestedData = {
            'start_year': request.GET.get('start_year'), #
            'end_year': request.GET.get('end_year'), #
            'station_id': request.GET.get('station_id'), #
            'variable_ids': request.GET.get('variable_ids'), #
            'is_daily_data': request.GET.get('is_daily_data'),
            'summary_type': request.GET.get('summary_type'),
            'months': request.GET.get('months'),
            'month': request.GET.get('month'),
            'interval': request.GET.get('interval'),
            'validate_data': request.GET.get('validate_data').lower() == 'true',
            'max_hour_pct': request.GET.get('max_hour_pct'),
            'max_day_pct': request.GET.get('max_day_pct'),
            'max_day_gap': request.GET.get('max_day_gap'),
        }
    except ValueError as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    if requestedData['summary_type']=='Seasonal':
        # To calculate the seasonal summary, values from January of the next year and December of the previous year are required.
        requestedData['start_date'] = f"{int(requestedData['start_year'])-1}-12-01"
        requestedData['end_date'] = f"{int(requestedData['end_year'])+1}-02-01"
    elif requestedData['summary_type']=='Monthly':
        requestedData['start_date'] = f"{int(requestedData['start_year'])}-01-01"
        requestedData['end_date'] = f"{int(requestedData['end_year'])+1}-01-01"

    timezone = pytz.timezone(settings.TIMEZONE_NAME)
    context = {
        'station_id': requestedData['station_id'],
        'variable_ids': requestedData['variable_ids'],
        'timezone': timezone,
        'start_date': requestedData['start_date'],
        'end_date': requestedData['end_date'],
        'start_year': requestedData['start_year'],
        'end_year': requestedData['end_year'],
        'months': requestedData['months'],
        'month': requestedData['month'],
        'max_hour_pct': float(requestedData['max_hour_pct']),
        'max_day_pct': float(requestedData['max_day_pct']),
        'max_day_gap': float(requestedData['max_day_gap'])

    }
    env = Environment(loader=FileSystemLoader('/surface/wx/sql/agromet/agromet_summaries'))

    pgia_code = '8858307' # Phillip Goldson Int'l Synop
    station = Station.objects.get(pk=requestedData['station_id'])
    is_hourly_summary = station.is_automatic or station.code == pgia_code

    if requestedData['is_daily_data'] == 'true':
        if requestedData['summary_type'] == 'Seasonal':
            template_name = 'seasonal_daily_valid.sql' if requestedData['validate_data'] else 'seasonal_daily_raw.sql'
        elif requestedData['summary_type'] == 'Monthly':
            if requestedData['interval'] == '7 days':
                template_name = 'monthly_7d_daily_valid.sql' if requestedData['validate_data'] else 'monthly_7d_daily_raw.sql'
            elif requestedData['interval'] == '10 days':
                template_name = 'monthly_10d_daily_valid.sql' if requestedData['validate_data'] else 'monthly_10d_daily_raw.sql'            
            elif requestedData['interval'] == '1 month':
                template_name = 'monthly_1m_daily_valid.sql' if requestedData['validate_data'] else 'monthly_1m_daily_raw.sql'            
            elif requestedData['interval'] == '3 months':
                template_name = 'monthly_3m_daily_valid.sql' if requestedData['validate_data'] else 'monthly_3m_daily_raw.sql'
            elif requestedData['interval'] == '6 months':
                template_name = 'monthly_6m_daily_valid.sql' if requestedData['validate_data'] else 'monthly_6m_daily_raw.sql'                
    else:
        if requestedData['summary_type'] == 'Seasonal':
            template_name = 'seasonal_hourly_valid.sql' if requestedData['validate_data'] else 'seasonal_hourly_raw.sql'
        elif requestedData['summary_type'] == 'Monthly':
            if requestedData['interval'] == '7 days':
                template_name = 'monthly_7d_hourly_valid.sql' if requestedData['validate_data'] else 'monthly_7d_hourly_raw.sql'
            elif requestedData['interval'] == '10 days':
                template_name = 'monthly_10d_hourly_valid.sql' if requestedData['validate_data'] else 'monthly_10d_hourly_raw.sql'            
            elif requestedData['interval'] == '1 month':
                template_name = 'monthly_1m_hourly_valid.sql' if requestedData['validate_data'] else 'monthly_1m_hourly_raw.sql'
            elif requestedData['interval'] == '3 months':
                template_name = 'monthly_3m_hourly_valid.sql' if requestedData['validate_data'] else 'monthly_3m_hourly_raw.sql'
            elif requestedData['interval'] == '6 months':
                template_name = 'monthly_6m_hourly_valid.sql' if requestedData['validate_data'] else 'monthly_6m_hourly_raw.sql'                
    template = env.get_template(template_name)
    query = template.render(context)

    config = settings.SURFACE_CONNECTION_STRING
    with psycopg2.connect(config) as conn:
        df = pd.read_sql(query, conn)

    if df.empty:
        response = []
        return JsonResponse(response, status=status.HTTP_200_OK, safe=False)

    response = {
        'tableData': calculate_agromet_summary_df_statistics(df),
        'minMaxData': get_agromet_summary_df_min_max(df)
    }

    return JsonResponse(response, status=status.HTTP_200_OK, safe=False)


class AgroMetSummariesView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/agromet/agromet_summaries.html"

    agromet_variable_symbols = [
        'TEMP',
        'TEMPAVG',
        'TEMPMAX',
        'TEMPMIN',
        'EVAPPAN',
        'PRECIP',
        'RH',
        'RHAVG',
        'RHMAX',
        'RHMIN',
        'TSOIL1',
        'TSOIL4',
        'SOLARRAD',
        'SUNSHNHR',
        'WNDDIR',
        'WNDSPD',
        'WNDSPAVG',
        'WNDSPMAX',
        'WNDSPMIN'
    ]  

    agromet_variable_ids = Variable.objects.filter(symbol__in=agromet_variable_symbols).values_list('id', flat=True)
              
    def get(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)

        context['username'] = f'{request.user.first_name} {request.user.last_name}' if request.user.first_name and request.user.last_name else request.user.username

        context['station_id'] = request.GET.get('station_id', 'null')
        context['variable_ids'] = request.GET.get('variable_ids', 'null')

        station_variables = StationVariable.objects.filter(variable_id__in=self.agromet_variable_ids).values('id', 'station_id', 'variable_id')
        station_ids = station_variables.values_list('station_id', flat=True).distinct()

        context['oldest_year'] = 1900
        context['stationvariable_list'] = list(station_variables)
        context['variable_list'] = list(Variable.objects.filter(symbol__in=self.agromet_variable_symbols).values('id', 'name', 'symbol'))
        context['station_list'] = list(Station.objects.filter(id__in=station_ids, is_active=True).values('id', 'name', 'code', 'is_automatic', 'latitude', 'longitude'))

        return self.render_to_response(context)


def calculate_agromet_products_df_statistics(df: pd.DataFrame) -> list:
    """
    Calculates summary statistics (min, max, average, and standard deviation) for numeric columns
    in the input DataFrame, grouped by 'station' and 'variable_id'. The results are appended to
    the original DataFrame as new rows.

    Args:
        df (pd.DataFrame): Input DataFrame containing the following columns:
                           - 'station': Identifier for the station.
                           - 'month': Month of the observation (optional).
                           - 'year': Year of the observation.
                           - Other columns: Numeric variables (e.g., temperature, humidity).

    Returns:
        list: A list of dictionaries, where each dictionary represents a row in the resulting DataFrame.
              The rows include the original data as well as new rows for the calculated statistics.
              Each dictionary has keys corresponding to the DataFrame columns, with additional rows
              for 'MIN', 'MAX', 'AVG', and 'STD' values. The calculated statistics symbols are present in the 'year' column. 
    """

    index = ['station', 'product', 'month', 'year']
    agg_cols = [col for col in df.columns if (col not in index) and not col.endswith("(% of days)")]
    # df[agg_cols] = df[agg_cols].apply(pd.to_numeric, errors='coerce')
    # print(agg_cols)
    # agg_cols = df[agg_cols].select_dtypes(include=['number']).columns.tolist()
    # print(agg_cols)

    grouped = df.groupby(['station', 'product'])
    
    def calculate_stats(group):
        # Convert columns to numeric once and calculate the statistics
        numeric_group = group[agg_cols].apply(pd.to_numeric, errors='coerce')

        min_values = numeric_group.min()
        max_values = numeric_group.max()
        avg_values = numeric_group.mean().round(1)
        std_values = numeric_group.std().round(1)
        sum_values = numeric_group.sum().round(1)

        stats_dict = {}
        for col in agg_cols:
            stats_dict[col] = [min_values[col], max_values[col], avg_values[col], std_values[col], sum_values[col]]
        
        # Add metadata for the new rows
        stats_dict['station'] = group.name[0]  # Station name from the group key
        stats_dict['product'] = group.name[1]  # Variable symbol from the group key
        stats_dict['year'] = ['MIN', 'MAX', 'AVG', 'STD', 'SUM']  # Labels for the new rows
        
        
        new_rows = pd.DataFrame(stats_dict)
        
        # Append the new rows to the original group
        return pd.concat([group, new_rows], ignore_index=True)
    
    # Apply the helper function to each group and combine the results
    result_df = grouped.apply(calculate_stats).reset_index(drop=True)
    result_df = result_df.fillna('')
    data = result_df.to_dict(orient='records')

    return data


def get_agromet_products_df_min_max(df: pd.DataFrame) -> dict:
    """
    Generates a summary dictionary containing the minimum and maximum values for each variable
    at each station, along with the corresponding time periods (month/year or year).

    Args:
        df (pd.DataFrame): Input DataFrame containing the following columns:
                            - 'station': Identifier for the station.
                            - 'month' (optional): Month of the observation.
                            - 'year': Year of the observation.
                            - Other columns: Numeric variables (e.g., temperature, humidity).

    Returns:
        dict: A nested dictionary with the following structure:
              {
                  "station_1": {
                      "variable_id_1": {
                          "variable_name_1": {
                              "min": [{month: X, year: Y}, ...],  # Records for min value
                              "max": [{month: X, year: Y}, ...]   # Records for max value
                          },
                          ...
                      },
                      ...
                  },
                  ...
              }
              If 'month' is not present in the input DataFrame, the "month" key is omitted.
    """

    index = ['month', 'year'] if 'month' in df.columns else ['year']
    grouped = df.groupby(['station', 'product'] + index)
    agg_df = grouped.agg(['min', 'max']).reset_index()
    # Flatten the MultiIndex columns
    agg_df.columns = [f"{col[0]}_{col[1]}" if col[1] else col[0] for col in agg_df.columns]
    
    # Initialize the result dictionary
    minMaxDict = {}
    for (station, product), group in agg_df.groupby(['station', 'product']):
        station = str(station)
        product = str(product)
        
        if station not in minMaxDict: 
            minMaxDict[station] = {}
        if product not in minMaxDict[station]: 
            minMaxDict[station][product] = {}
        
        # Iterate over each column (excluding index columns)
        for col in df.columns:
            if col not in ['station', 'product'] + index:
                col_min = group[f"{col}_min"].min()
                col_max = group[f"{col}_max"].max()
                
                # Find records corresponding to min and max values
                min_records = group[group[f"{col}_min"] == col_min][index].to_dict('records')
                max_records = group[group[f"{col}_max"] == col_max][index].to_dict('records')
                
                # Convert numpy types to native Python types
                def convert_types(records):
                    for record in records:
                        for key, value in record.items():
                            if isinstance(value, (np.integer, np.floating)):
                                record[key] = int(value) if isinstance(value, np.integer) else float(value)
                    return records
                
                min_records = convert_types(min_records)
                max_records = convert_types(max_records)
                
                minMaxDict[station][product][str(col)] = {'min': min_records, 'max': max_records}
    
    return minMaxDict


def get_agromet_products_sql_context(requestedData: dict, env: Environment) -> dict:
    pgia_code = '8858307' # Phillip Goldson Int'l Synop
    station = Station.objects.get(pk=requestedData['station_id'])

    is_hourly_station = station.is_automatic or station.code==pgia_code

    element = requestedData['element']
    product = requestedData['product']

    aggregation_months_dict = {
        'JFM': '1,2,3', 
        'FMA': '2,3,4', 
        'MAM': '3,4,5', 
        'AMJ': '4,5,6', 
        'MJJ': '5,6,7', 
        'JJA': '6,7,8', 
        'JAS': '7,8,9', 
        'ASO': '8,9,10', 
        'SON': '9,10,11', 
        'OND': '10,11,12', 
        'NDJ': '11,12,1', 
        'DRY': '0,1,2,3,4,5', 
        'WET': '6,7,8,9,10,11', 
        'ANNUAL': '1,2,3,4,5,6,7,8,9,10,11,12', 
        'DJFM': '0,1,2,3' 
    }

    station = Station.objects.get(pk=requestedData['station_id'])

    timezone = pytz.timezone(settings.TIMEZONE_NAME)
    context = {
        'station_id': requestedData['station_id'],
        'timezone': timezone,
        'start_date': requestedData['start_date'],
        'end_date': requestedData['end_date'],
        'start_year': requestedData['start_year'],
        'end_year': requestedData['end_year'],
        'months': requestedData['months'],
        'max_hour_pct': float(requestedData['max_hour_pct']),
        'max_day_pct': float(requestedData['max_day_pct']),
        'max_day_gap': float(requestedData['max_day_gap'])
    }

    if product == 'Heat wave':
        if is_hourly_station:
            prev_template = env.get_template('percentile_automatic.sql')
        else:
            prev_template = env.get_template('percentile_manual.sql')

        prev_context = {
            'station_id': requestedData['station_id'],
            'percentile': requestedData['numeric_param_1']
        }
        prev_query = prev_template.render(prev_context)

        config = settings.SURFACE_CONNECTION_STRING
        with psycopg2.connect(config) as conn:
            with conn.cursor() as cursor:
                cursor.execute(prev_query)
                result = cursor.fetchone()
                context['threshold'] = result[0] if (result and result[0] is not None) else 0
    elif product == 'Wind rose':
        aggregation = requestedData['aggregation']
        if aggregation:
            context['aggregation_months'] = aggregation_months_dict[aggregation]
        else:
            context['months'] = requestedData['months']
    elif product == 'Evapotranspiration':
        latitude = station.latitude
        aggregation = requestedData['aggregation']
        # context['aggregation_months'] = aggregation_months_dict[aggregation]
        context['aggregation_months'] = requestedData['months']
        context['latitude'] = latitude
        context['alpha'] = 0.0023 # FAO56 default coeficient value
        context['beta'] = 0.5 # FAO56 default coeficient value

    context_mapping = {
        'Air Temperature': {
            'Growing Degree Days': {'base_temp': 'numeric_param_1'},
            'Number of days above and below specified temperature': {'threshold': 'numeric_param_1'},
            'Heat wave': {'heat_wave_window': 'numeric_param_2'},
            'Growing season statistics': {'base_temp': 'numeric_param_1'}
        },
        'Rainfall': {
            'Number of days with specified rainfall': {'threshold': 'numeric_param_1'}
        },
        'Wind': {   
            'Number of hours with wind speed below specified value': {'threshold': 'numeric_param_1'}
        },
        'Relative Humidity': {
            'Sequence of days above specified humidity': {'threshold': 'numeric_param_1'},
            'Sequence of hours above specified humidity': {'threshold': 'numeric_param_1'}
        },
        'Soil Temperature': {
            'First and Last dates above specified specified temperature': {'threshold': 'numeric_param_1'}
        },  
        'Soil Moisture': {
            'Leaf area index': {'base_temp': 'numeric_param_1'}
        }
    }

    if element in context_mapping.keys():
        if product in context_mapping[element].keys():
            append_context = context_mapping[element][product]
            for key in append_context.keys():
                context[key] = requestedData[append_context[key]]

    return context


def get_agromet_products_sql_env(requestedData: dict):
    products_dir = {
        'Air Temperature': {
            'Growing Degree Days': 'air_temp/growing_degree_days',
            'Maximum and minimum statistics': 'air_temp/max_min_stats',
            'Number of days above and below specified temperature': 'air_temp/threshold_days_temp',
            'Growing season statistics': 'air_temp/growing_season_stats',
            'Heat wave': 'air_temp/heat_wave',
        },
        'Rainfall': {
            'Number of days with specified rainfall': 'rainfall/threshold_days_rain',
            'Drought indices': 'rainfall/drought_indices',
            'Flood and excess rainfall': 'rainfall/flood_and_excess_rain',
        },
        'Wind': {
            'Wind rose': 'wind/wind_rose',
            'Maximum and average wind speed': 'wind/max_avg_wind_speed',
            'Diurnal variation of wind speed': 'wind/diurnal_var_wind_speed',
            'Number of hours with wind speed below specified value': 'wind/threshold_hours_wind_speed',
        },
        'Radiation and Sunshine': {
            'Net radiation': 'radiation/net_radiation',
            'Solar radiation': 'radiation/solar_radiation',
            'Sunshine hours': 'radiation/sunshine_hours',
        },
        'Relative Humidity': {
            'Sequence of days above specified humidity': 'relative_humidity/seq_threshold_days',
            'Sequence of hours above specified humidity': 'relative_humidity/seq_threshold_hours',
        },
        'Evaporation and Evapotranspiration': {
            'Accumulative Evaporation': 'evaporation/sum_evapo',
            'Diurnal variation of evaporation': 'evaporation/diurnal_var_evapo',
            'Evapotranspiration': 'evaporation/evapotranspiration',
        },
        'Soil Temperature': {
            'Mean and standard deviation soil temperature': 'soil_temp/mean_stdv_soil_temp',
            'First and Last dates above specified specified temperature': 'soil_temp/threshold_dates_soil_temp',
        },
        'Soil Moisture': {
            'Soil Moisture at regular depths': 'soil_moisture/soil_moisture',
            'Leaf area index': 'soil_moisture/leaf_area_index',
        },
    }

    base_path = '/surface/wx/sql/agromet/agromet_products'
    sub_path = products_dir[requestedData["element"]][requestedData["product"]]
    env_path = os.path.join(base_path,sub_path)
    return Environment(loader=FileSystemLoader(env_path))
    

@api_view(["GET"])
@wx_mapped_permission_required
def get_agromet_products_data(request):
    ## Load Agromet Products Functions
    with open('/surface/wx/sql/agromet/agromet_products/agromet_products_functions.sql', 'r') as f:
        query = f.read()

    config = settings.SURFACE_CONNECTION_STRING
    with psycopg2.connect(config) as conn:
        with conn.cursor() as cursor:
            cursor.execute(query)
            conn.commit()

    try:
        requestedData = {
            'start_year': request.GET.get('start_year'),
            'end_year': request.GET.get('end_year'),
            'station_id': request.GET.get('station_id'),
            'element': request.GET.get('element'),
            'product': request.GET.get('product'),
            'numeric_param_1': request.GET.get('numeric_param_1'),
            'numeric_param_2': request.GET.get('numeric_param_2'),
            'aggregation': request.GET.get('aggregation'),
            'summary_type': request.GET.get('summary_type'),
            'months': request.GET.get('months'),
            'interval': request.GET.get('interval'),
            'validate_data': request.GET.get('validate_data').lower() == 'true',
            'max_hour_pct': request.GET.get('max_hour_pct'),
            'max_day_pct': request.GET.get('max_day_pct'),
            'max_day_gap': request.GET.get('max_day_gap'),
        }

    except ValueError as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_400_BAD_REQUEST)
    except Exception as e:
        logger.error(repr(e))
        return HttpResponse(status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # To calculate the seasonal summary, values from January of the next year and December of the previous year are required.
    requestedData['start_date'] = f"{int(requestedData['start_year'])-1}-12-01"
    requestedData['end_date'] = f"{int(requestedData['end_year'])+1}-02-01"
 
    config = settings.SURFACE_CONNECTION_STRING

    if not requestedData['validate_data']:
        requestedData['max_hour_pct']=100
        requestedData['max_day_pct']=100
        requestedData['max_day_gap']=9999

    env = get_agromet_products_sql_env(requestedData)
    context = get_agromet_products_sql_context(requestedData, env)

    pgia_code = '8858307' # Phillip Goldson Int'l Synop
    station = Station.objects.get(pk=requestedData['station_id'])

    is_hourly_station = station.is_automatic or station.code==pgia_code

    if requestedData['product'] == 'Evapotranspiration':
        requestedData['summary_type']=='Monthly'

    if requestedData['summary_type']=='Monthly':
        if is_hourly_station:
            template_name = 'monthly_hourly_valid.sql'
        else:
            template_name = 'monthly_daily_valid.sql'        
    else:
        if is_hourly_station:
            template_name = 'seasonal_hourly_valid.sql'
        else:
            template_name = 'seasonal_daily_valid.sql'


    template = env.get_template(template_name)
    query = template.render(context)

    logger.debug("Agromet Products Query: %s", query)

    config = settings.SURFACE_CONNECTION_STRING
    with psycopg2.connect(config) as conn:
        df = pd.read_sql(query, conn)

    if df.empty:
        response = []
        return JsonResponse(response, status=status.HTTP_200_OK, safe=False)

    products_without_statistics = [
        'Wind rose',
        'Evapotranspiration',
        'Drought indices',
        'Growing season statistics',
        'First and Last dates above specified specified temperature'
    ]
    
    if requestedData['product'] in products_without_statistics:
        tableData = df.fillna('').to_dict('records')
        minMaxData = {station.name: {}}
    else:
        tableData =  calculate_agromet_products_df_statistics(df)
        # minMaxData =  get_agromet_products_df_min_max(df)
        minMaxData = {station.name: {}}

    filtered_context = {key: value for key, value in context.items() if key not in ['timezone']}

    response = {
        'tableData': tableData,
        'context': filtered_context,
        'minMaxData': minMaxData
    }

    return JsonResponse(response, status=status.HTTP_200_OK, safe=False)            


class AgroMetProductsView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    template_name = "wx/agromet/agromet_products.html"

    agromet_variable_symbols = [
        'TEMP',
        'TEMPAVG',
        'TEMPMAX',
        'TEMPMIN',
        'EVAPPAN',
        'PRECIP',
        'RH',
        'RHAVG',
        'RHMAX',
        'RHMIN',
        'TSOIL1',
        'TSOIL4',
        'SOLARRAD',
        'WNDDIR',
        'WNDSPD',
        'WNDSPAVG',
        'WNDSPMAX',
        'WNDSPMIN'
    ]  

    agromet_variable_ids = Variable.objects.filter(symbol__in=agromet_variable_symbols).values_list('id', flat=True)
              
    def get(self, request, *args, **kwargs):
        context = self.get_context_data(**kwargs)

        context['username'] = f'{request.user.first_name} {request.user.last_name}' if request.user.first_name and request.user.last_name else request.user.username

        context['station_id'] = request.GET.get('station_id', 'null')
        context['variable_ids'] = request.GET.get('variable_ids', 'null')

        station_variables = StationVariable.objects.filter(variable_id__in=self.agromet_variable_ids).values('id', 'station_id', 'variable_id')
        station_ids = station_variables.values_list('station_id', flat=True).distinct()

        context['oldest_year'] = 1900
        context['stationvariable_list'] = list(station_variables)
        context['variable_list'] = list(Variable.objects.filter(symbol__in=self.agromet_variable_symbols).values('id', 'name', 'symbol'))
        context['station_list'] = list(Station.objects.filter(id__in=station_ids, is_active=True).values('id', 'name', 'code', 'is_automatic', 'latitude', 'longitude'))

        return self.render_to_response(context)


class CropViewSet(viewsets.ModelViewSet):
    permission_classes = (IsAuthenticated,)
    queryset = Crop.objects.all()
    
    serializer_class = serializers.CropSerializer


class AquacropModelRunView(views.APIView):
    permission_classes = (IsAuthenticated,)

    FORECAST_DAYS = 16

    def post(self, request):
        try:
            json_data = json.loads(request.body)

            model_params = self._get_model_params(json_data)
            schedule_df = self._get_irrigation_history(json_data)
            # schedule_df = schedule_df[schedule_df['Date' >= model_params['plantingDatetime'].strftime('%Y/%m/%d')]]

            is_historical_simulation = model_params['startDatetimeForecast'] is None

            history_df = self._get_weather_history(
                station_id=json_data['stationId'],
                start_date_history=model_params['startDatetimeHistory'].strftime('%Y/%m/%d'),
                end_date_history=model_params['endDatetimeHistory'].strftime('%Y/%m/%d'),
                data_type='last_filled'
            )

            if not is_historical_simulation:
                forecast_df = self._get_weather_forecast(
                    station_id=json_data['stationId'],
                    start_date_forecast=model_params['startDatetimeForecast'].strftime('%Y/%m/%d'),
                    end_date_forecast=model_params['endDatetimeForecast'].strftime('%Y/%m/%d'),
                    data_type='last_filled'
                )

                weather_df = pd.concat([history_df, forecast_df])

                # Extend weather_df to harvesting date because AquaCrop can't handle some cases
                date_range = pd.date_range(weather_df['Date'].max() + pd.Timedelta(days=1), model_params['harvestDate'])
                extended_df = pd.DataFrame(date_range, columns=['Date'])
                weather_df = pd.concat([weather_df, extended_df], ignore_index=True).ffill()

            else:
                weather_df = history_df

            if weather_df.isna().any().any():
                message = self._get_missing_data_message(json_data)
                print(message)
                return JsonResponse({'message': message}, status=400)

            if is_historical_simulation:
                model_history_df_1, output_1 = self._simulation_historical(json_data, model_params, weather_df, schedule_df)
                response = {
                    'history': model_history_df_1.to_dict('list'),
                    'strategies':[{
                        'id': 1,
                        'name': 'Historical Simulation',
                        'output': output_1
                    }]
                }
            else:
                model_history_df_1, output_1 = self._simulation_strategy_1(json_data, model_params, weather_df, schedule_df)
                model_history_df_2, output_2 = self._simulation_strategy_2(json_data, model_params, weather_df, schedule_df)
                model_history_df_3, output_3 = self._simulation_strategy_3(json_data, model_params, weather_df, schedule_df)

                response = {
                    'history': model_history_df_1.to_dict('list'),
                    'strategies':[{
                        'id': 1,
                        'name': 'Rainfed',
                        'output': output_1
                    },{
                        'id': 2,
                        'name': f"Irrigate {json_data['irrStratFixedAmount']} mm/day",
                        'output': output_2
                    },{
                        'id': 3,
                        'name': f"Irrigate {json_data['irrStratWCAmount']} mm/day if water content is below {json_data['irrStratWCPct']}%",
                        'output': output_3
                    }]
                }


            return JsonResponse(response, status=status.HTTP_200_OK)
            
        except json.JSONDecodeError:
            return Response({'error': 'Invalid JSON format'}, status=status.HTTP_400_BAD_REQUEST)
    
    def _get_missing_data_message(self, json_data):
        station = Station.objects.get(id=json_data['stationId'])

        pgia_code = '8858307' # Phillip Goldson Int'l Synop
        referenec_et_method = 'Penman-Monteith' if station.is_automatic or station.code==pgia_code else 'Hargreaves'

        if referenec_et_method == 'Penman-Monteith':                
            template_name = 'missing_data_penman.sql'
            variables_symbols = ['TEMP', 'PRECIP', 'PRESSTN', 'WNDSPAVG', 'SOLARRAD', 'RH']
        else:
            template_name = 'missing_data_hargreaves.sql'
            variables_symbols = ['TEMPMIN', 'TEMPMAX', 'PRECIP']

        variables = list(Variable.objects.filter(symbol__in=variables_symbols))

        station_variables = list(StationVariable.objects.filter(station_id=station.id))

        missing_variables = []
        for variable in variables:
            if variable.id not in [sv.variable_id for sv in station_variables]:
                missing_variables.append(variable.name)

        if len(missing_variables) > 0:
            message = f"Station do not variables {missing_variables}."
        else:
            env_path= '/surface/wx/sql/agromet/agromet_irrigation'
            env = Environment(loader=FileSystemLoader(env_path))
            template = env.get_template(template_name)
            query = template.render(context={'station_id': station.id})

            config = settings.SURFACE_CONNECTION_STRING
            with psycopg2.connect(config) as conn:
                df_missing = pd.read_sql(query, conn)

            
            missing_data_variables = []
            for variable in variables:
                first_date = df_missing[df_missing['symbol'] == variable.symbol]['first_date'].to_list()[0]
                last_date = df_missing[df_missing['symbol'] == variable.symbol]['last_date'].to_list()[0]
                if first_date is None:
                    missing_data_variables.append(variable.name)

            if len(missing_data_variables) > 0:
                message = f"Station do not data for variables {missing_data_variables}."
            else:
                message = f"Station do not have enough data."

        return message

    def _get_weather_history(self, station_id: int, start_date_history: str, end_date_history: str, data_type: str):
        env_path= '/surface/wx/sql/agromet/agromet_irrigation/aquacrop_data'
        env = Environment(loader=FileSystemLoader(env_path))

        context = {
            'station_id': station_id,
            'sim_start_date': start_date_history,
            'sim_end_date': end_date_history
        }

        pgia_code = '8858307' # Phillip Goldson Int'l Synop
        station = Station.objects.get(id=station_id)
        referenec_et_method = 'Penman-Monteith' if station.is_automatic or station.code==pgia_code else 'Hargreaves'
        
        if referenec_et_method == 'Penman-Monteith':
            if data_type == 'last_filled':
                template_name = 'penman_lastfilled.sql'
            else:
                template_name = 'penman_original.sql'
        else:
            template_name = 'aquacrop_data_hargreaves.sql'
            if data_type == 'last_filled':
                template_name = 'hargreaves_lastfilled.sql'
            else:
                template_name = 'hargreaves_original.sql'            
            
        template = env.get_template(template_name)
        query = template.render(context)

        logger.debug("Aquacrop Query: %s", query)

        config = settings.SURFACE_CONNECTION_STRING
        with psycopg2.connect(config) as conn:
            df = pd.read_sql(query, conn)

        if df.empty:
            return pd.DataFrame()

        return df

    def _get_weather_forecast(self, station_id: int, start_date_forecast: str, end_date_forecast: str, data_type: str):
        # response = requests.get(f"https://storage.googleapis.com/surfaceforecast/forecast_station_{station_id}.json")
        # response.raise_for_status()

        # forecast_data = response.json()

        station = Station.objects.get(id=station_id)
        latitude = station.latitude
        longitude = station.longitude

        forecast_list = []
        OPENMETEO_URL = "https://api.open-meteo.com/v1/forecast"
        variables = "temperature_2m_max,temperature_2m_min,precipitation_sum,et0_fao_evapotranspiration"
        timezone = "America%2FChicago" # GMT-6 same as Belize

        url = f"{OPENMETEO_URL}?latitude={latitude}&longitude={longitude}&daily={variables}&timezone={timezone}&forecast_days={self.FORECAST_DAYS}"
        forecast_response = requests.get(url, timeout=20)
        forecast_data = forecast_response.json()

        # forecast_df = pd.DataFrame(forecast_data['forecast']['daily'])
        forecast_df = pd.DataFrame(forecast_data['daily'])
        forecast_df = forecast_df.rename(columns={
            'time': 'Date',
            'temperature_2m_max': 'MaxTemp',
            'temperature_2m_min': 'MinTemp',
            'precipitation_sum': 'Precipitation',
            'et0_fao_evapotranspiration': 'ReferenceET'
        })
        forecast_df['Date'] = pd.to_datetime(forecast_df['Date'])
        columns_order = ['Date', 'MinTemp', 'MaxTemp', 'Precipitation', 'ReferenceET']  
        forecast_df = forecast_df[columns_order]

        forecast_df = forecast_df[
            (forecast_df['Date'] >= pd.to_datetime(start_date_forecast)) &
            (forecast_df['Date'] <= pd.to_datetime(end_date_forecast))
        ]

        return forecast_df

    def _get_irrigation_history(self, json_data):
        supabase_url = os.getenv('SUPABASE_URL')
        supabase_key = os.getenv('SUPABASE_ANON_KEY')

        supabase: Client = create_client(supabase_url, supabase_key)        

        response = supabase.table('irrigations')\
            .select('*')\
            .eq('crop_id', json_data['simulationScenarioId'])\
            .execute()

        if len(response.data) > 0:
            irrigation_schedule = response.data
        else:
            irrigation_schedule = []      

        # irrigation_schedule = [{
        #     'id': None,
        #     'simulation_scenario_id': '498c24b6-19f1-4878-b99a-f1c4b539ed90',
        #     'first_date': '2010-01-01',
        #     'last_date': '2010-02-01',
        #     'amount': '2',
        # },{
        #     'id': None,
        #     'simulation_scenario_id': '498c24b6-19f1-4878-b99a-f1c4b539ed90',
        #     'first_date': '2010-02-02',
        #     'last_date': '2010-03-31',
        #     'amount': '1',
        # }]
        
        # irrigation_schedule = [{
        #     'id': None,
        #     'simulation_scenario_id': '498c24b6-19f1-4878-b99a-f1c4b539ed90',
        #     'first_date': '2010-01-01',
        #     'last_date': '2010-04-04',
        #     'amount': '5',
        # }]

        if len(irrigation_schedule) > 0:
            schedule_dfs = []
            for entry in irrigation_schedule:
                all_days = pd.date_range(entry['start_date'], entry['end_date'])
                depths = [entry['amount']] * len(all_days)
                entry_df = pd.DataFrame({'Date': all_days,'Depth': depths})
                schedule_dfs.append(entry_df)

            schedule_df = pd.concat(schedule_dfs, ignore_index=True)
        else:
            schedule_df =  pd.DataFrame(columns=['Date', 'Depth'])

        return schedule_df

    def _prepare_output(self, model, model_params, additional_df, is_historical_simulation):
        # output_df = pd.concat([
        #     model.weather_df.reset_index(drop=True),
        #     model._outputs.water_storage,
        #     model._outputs.water_flux,
        #     model._outputs.crop_growth
        # ], axis=1)

        model_output_cols = {
            'water_storage': ['time_step_counter', 'growing_season', 'dap', 'th1', 'th2', 'th3', 'th4', 'th5', 'th6', 'th7', 'th8', 'th9', 'th10', 'th11', 'th12'],
            'water_flux': ['time_step_counter', 'season_counter', 'dap', 'Wr', 'z_gw', 'surface_storage', 'IrrDay', 'Infl', 'Runoff', 'DeepPerc', 'CR', 'GwIn', 'Es', 'EsPot', 'Tr', 'TrPot'],
            'crop_growth': ['time_step_counter', 'season_counter', 'dap', 'gdd', 'gdd_cum', 'z_root', 'canopy_cover', 'canopy_cover_ns', 'biomass', 'biomass_ns', 'harvest_index', 'harvest_index_adj', 'DryYield', 'FreshYield', 'YieldPot']
        }

        output_df = pd.concat([
            model.weather_df.reset_index(drop=True),
            pd.DataFrame(model._outputs.water_storage, columns=model_output_cols['water_storage']),
            pd.DataFrame(model._outputs.water_flux, columns=model_output_cols['water_flux']),
            pd.DataFrame(model._outputs.crop_growth, columns=model_output_cols['crop_growth'])
        ], axis=1)

        output_df = output_df[output_df['Date'] <= model_params['simEndDate']]
        output_df.loc[:, 'Date'] = output_df['Date'].dt.strftime('%Y-%m-%d')

        output_df = output_df.loc[:, ~output_df.columns.duplicated()]
        output_df = output_df.round(2)


        # Drop last simulation day as AquacropOSPy does not output last day metrics
        output_df = output_df.iloc[:-1]

        output_df = output_df.drop(columns='z_gw') # This column has NaN values

        # For some reason AquacropOSPy os calculating Yield as HI * Biomass/100 and not 1000
        # so we need to convert the biomass to t/ha dividing by 100. Furthe investigation is needed
        output_df['biomass'] = output_df['biomass']/100
        output_df['biomass_ns'] = output_df['biomass_ns']/100

        output_df = pd.concat([output_df.reset_index(drop=True), additional_df.reset_index(drop=True)], axis=1)
        output_df['Depletion'] = output_df['Depletion'].fillna(0)
        output_df['TAW'] = output_df['TAW'].fillna(0)
        output_df['WaterContent'] = output_df['WaterContent'].fillna(0)
        output_df['WaterContentPct'] = (output_df['WaterContent'] / output_df['TAW']).replace(np.inf, np.nan).fillna(0)

        # Compute statistics for growing season (after planting and before maturity)
        output_df['gdd_nonpositive'] = ((output_df['growing_season'] == 1) & (output_df['gdd'] == 0)).astype(int)
        output_df['gdd_positive'] = ((output_df['growing_season'] == 1) & (output_df['gdd'] > 0)).astype(int)
        output_df['gdd_nonpositive_count'] = output_df['gdd_nonpositive'].cumsum()
        output_df['gdd_positive_count'] = output_df['gdd_positive'].cumsum()

        output_df['wc_25'] = ((output_df['growing_season'] == 1) & (output_df['WaterContentPct'] < 0.25)).astype(int)
        output_df['wc_50'] = ((output_df['growing_season'] == 1) & (output_df['WaterContentPct'] < 0.50)).astype(int)
        output_df['wc_75'] = ((output_df['growing_season'] == 1) & (output_df['WaterContentPct'] < 0.75)).astype(int)
        
        output_df['wc_25_count'] = output_df['wc_25'].cumsum()
        output_df['wc_50_count'] = output_df['wc_50'].cumsum()
        output_df['wc_75_count'] = output_df['wc_75'].cumsum()

        output_df['growing_season_count'] = output_df['growing_season'].cumsum()
        
        if is_historical_simulation:
            history_df = output_df

            display_df = output_df.iloc[-self.FORECAST_DAYS:]
            data =  display_df.to_dict('list')
            indicators = self._compute_indicators(output_df, model_params, is_historical_simulation)

        else:
            history_df = output_df[output_df['Date'] <= model_params['endDatetimeHistory']]
            forecast_df = output_df[output_df['Date'] > model_params['endDatetimeHistory']]
            forecast_df = forecast_df.iloc[:-1] # Aquacrop does not output last day metrics

            # history_df.loc[:, 'Date'] = history_df['Date'].dt.date
            # forecast_df.loc[:, 'Date'] = forecast_df['Date'].dt.date

            history_df.loc[:, 'Date'] = history_df['Date'].dt.strftime('%Y-%m-%d')
            forecast_df.loc[:, 'Date'] = forecast_df['Date'].dt.strftime('%Y-%m-%d')            

            data = forecast_df.to_dict('list')

            indicators = self._compute_indicators(output_df, model_params)


        return history_df, {'data': data, 'indicators': indicators}

    def _simulation_strategy_1(self, json_data, model_params, weather_df, schedule_df):     
        # Rainfed the next days
        # Even if we are rainfeding the next days, we need to account for past irrigations
        model = AquaCropModel(
            sim_start_time=model_params['simStartDate'],
            sim_end_time=model_params['harvestDate'],
            weather_df=weather_df,
            soil=model_params['soil'],
            crop=model_params['crop'],
            irrigation_management=IrrigationManagement(irrigation_method=3,Schedule=schedule_df),
            initial_water_content=InitialWaterContent(value=['FC']),
        )

        additional_data = {'Depletion': [], 'TAW': [], 'WaterContent': []}
        model._initialize()
        t = datetime.datetime.strptime(model_params['simStartDate'], '%Y/%m/%d') 
        # while model._clock_struct.model_is_finished is False:
        while t < datetime.datetime.strptime(model_params['simEndDate'], '%Y/%m/%d') :
            t = model._clock_struct.step_start_time

            additional_data['Depletion'].append(model._init_cond.depletion)
            additional_data['TAW'].append(model._init_cond.taw)
            water_content = max(0, model._init_cond.taw - max(0, model._init_cond.depletion))
            additional_data['WaterContent'].append(water_content)
            model.run_model(initialize_model=False, num_steps=1)

        additional_df = pd.DataFrame(additional_data)        

        historical_data, output = self._prepare_output(model, model_params, additional_df, is_historical_simulation=False)
        
        return historical_data, output

    def _simulation_strategy_2(self, json_data, model_params, weather_df, schedule_df):
        # Apply constant irrigation for the forecast period
        all_days = pd.date_range(model_params['startDatetimeForecast'], model_params['endDatetimeForecast'])

        depths = [json_data['irrStratFixedAmount']] * len(all_days)
        schedule_forecast_df = pd.DataFrame({'Date': all_days,'Depth': depths})

        combined_schedules_df = pd.concat([schedule_df, schedule_forecast_df])

        combined_schedules_df = combined_schedules_df[
            (combined_schedules_df['Date'] >= model_params['plantingDatetime'].strftime('%Y/%m/%d'))
        ]

        model = AquaCropModel(
            sim_start_time=model_params['simStartDate'],
            sim_end_time=model_params['harvestDate'],
            weather_df=weather_df,
            soil=model_params['soil'],
            crop=model_params['crop'],
            irrigation_management=IrrigationManagement(irrigation_method=3,Schedule=combined_schedules_df),
            initial_water_content=InitialWaterContent(value=['FC']),
        )

        additional_data = {'Depletion': [], 'TAW': [], 'WaterContent': []}

        model._initialize()
        t = datetime.datetime.strptime(model_params['simStartDate'], '%Y/%m/%d') 
        # while model._clock_struct.model_is_finished is False:
        while t < datetime.datetime.strptime(model_params['simEndDate'], '%Y/%m/%d') :
            t = model._clock_struct.step_start_time

            additional_data['Depletion'].append(model._init_cond.depletion)
            additional_data['TAW'].append(model._init_cond.taw)
            water_content = max(0, model._init_cond.taw - max(0, model._init_cond.depletion))
            additional_data['WaterContent'].append(water_content)
            model.run_model(initialize_model=False, num_steps=1)

        additional_df = pd.DataFrame(additional_data)        

        historical_data, output = self._prepare_output(model, model_params, additional_df, is_historical_simulation=False)
        return historical_data, output

    def _simulation_strategy_3(self, json_data, model_params, weather_df, schedule_df):
        # Irrigate based on water content threshold for the forecast period

        model = AquaCropModel(
            sim_start_time=model_params['simStartDate'],
            sim_end_time=model_params['harvestDate'],
            weather_df=weather_df,
            soil=model_params['soil'],
            crop=model_params['crop'],
            irrigation_management=IrrigationManagement(irrigation_method=3,Schedule=schedule_df),
            initial_water_content=InitialWaterContent(value=['FC']),
        )
        
        # Custom run to modify irrigation schedule on the fly
        additional_data = {'Depletion': [], 'TAW': [], 'WaterContent': []}
        model._initialize()
        t = datetime.datetime.strptime(model_params['simStartDate'], '%Y/%m/%d') 
        # while model._clock_struct.model_is_finished is False:
        while t < datetime.datetime.strptime(model_params['simEndDate'], '%Y/%m/%d') :
            t = model._clock_struct.step_start_time
            
            additional_data['Depletion'].append(model._init_cond.depletion)
            additional_data['TAW'].append(model._init_cond.taw)
            water_content = max(0, model._init_cond.taw - max(0, model._init_cond.depletion))
            additional_data['WaterContent'].append(water_content)

            if model._clock_struct.step_start_time > model_params['endDatetimeHistory']:
                if (model._init_cond.taw > 0):
                    wc_pct = 1-max(model._init_cond.depletion, 0)/model._init_cond.taw
                    if wc_pct < json_data['irrStratWCPct']/100:
                        model._param_struct.IrrMngt.Schedule[t]=json_data['irrStratWCAmount']
                else:
                    pass # No irrigation if TAW is 0
            
            model.run_model(initialize_model=False, num_steps=1)

        additional_df = pd.DataFrame(additional_data)
        
        historical_data, output = self._prepare_output(model, model_params, additional_df, is_historical_simulation=False)

        return historical_data, output              
    
    def _simulation_historical(self, json_data, model_params, weather_df, schedule_df):     
        # Even if we are rainfeding the next days, we need to account for past irrigations
        model = AquaCropModel(
            sim_start_time=model_params['simStartDate'],
            sim_end_time=model_params['simEndDate'],
            weather_df=weather_df,
            soil=model_params['soil'],
            crop=model_params['crop'],
            irrigation_management=IrrigationManagement(irrigation_method=3,Schedule=schedule_df),
            initial_water_content=InitialWaterContent(value=['FC']),
        )

        additional_data = {'Depletion': [], 'TAW': [], 'WaterContent': []}
        model._initialize()
        while model._clock_struct.model_is_finished is False:
            additional_data['Depletion'].append(model._init_cond.depletion)
            additional_data['TAW'].append(model._init_cond.taw)
            water_content = max(0, model._init_cond.taw - max(0, model._init_cond.depletion))
            additional_data['WaterContent'].append(water_content)
            model.run_model(initialize_model=False, num_steps=1)

        additional_df = pd.DataFrame(additional_data)
        historical_data, output = self._prepare_output(model, model_params, additional_df, is_historical_simulation=True)
        
        return historical_data, output
    
    def _get_simulation_datetimes(self, planting_datetime, crop):
        # Calculate initial harvest date using the planting year
        # # Crop maturity in calendar days +30 for latest harvest date
        # harvest_datetime = planting_datetime+datetime.timedelta(days=crop.MaturityCD+30)
        
        # # Can not Irrigate after maturity
        # harvest_datetime = planting_datetime+datetime.timedelta(days=crop.MaturityCD)

        # Add 1 so that Aquacrop handle last date of simulation
        # harvest_datetime = planting_datetime+datetime.timedelta(days=crop.MaturityCD+1)

        harvest_datetime = planting_datetime+datetime.timedelta(days=min(364, crop.MaturityCD))


        today = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        yestday = today - datetime.timedelta(days=1)

        if (harvest_datetime > yestday):
            is_historical_simulation = False

            # Get forecast days
            delta = harvest_datetime - yestday
            forecast_days = min(self.FORECAST_DAYS, delta.days)

            start_datetime_history = planting_datetime-datetime.timedelta(days=90)
            end_datetime_history = yestday
            
            start_datetime_forecast = today
            end_datetime_forecast = end_datetime_history+datetime.timedelta(days=forecast_days)

        else:
            start_datetime_history = planting_datetime-datetime.timedelta(days=90)
            end_datetime_history = harvest_datetime
            start_datetime_forecast = None
            end_datetime_forecast = None

        
        return harvest_datetime, start_datetime_history, end_datetime_history, start_datetime_forecast, end_datetime_forecast
            
    def _get_model_params(self, json_data):
        # Get simulation scenario from supabase
        supabase_url = os.getenv('SUPABASE_URL')
        supabase_key = os.getenv('SUPABASE_ANON_KEY')

        supabase: Client = create_client(supabase_url, supabase_key)

        response = supabase.table('crops')\
            .select('*')\
            .eq('id', json_data['simulationScenarioId'])\
            .execute()

        if len(response.data) > 0:
            simulation_scenario = response.data[0]
        else:
            raise ValueError("No simulation scenario found with the provided ID.")
            
        planting_datetime = datetime.datetime.strptime(simulation_scenario['planting_date'], "%Y-%m-%d")
        planting_date = simulation_scenario['planting_date'].replace('-','/')[5:]       

        if simulation_scenario['is_custom']:
            crop = self._set_custom_crop(c_name=simulation_scenario['crop'], planting_date=planting_date)
        else:
            crop = AquacropCrop(c_name=simulation_scenario['crop'], planting_date=planting_date)

        soil = AquacropSoil(soil_type=simulation_scenario['soil_type'])

        sim_datetimes = self._get_simulation_datetimes(planting_datetime, crop)

        harvest_datetime = sim_datetimes[0]
        start_datetime_history = sim_datetimes[1]
        end_datetime_history = sim_datetimes[2]
        start_datetime_forecast = sim_datetimes[3]
        end_datetime_forecast = sim_datetimes[4]
                
        # Some crops require harvest datetime to work properly
        crop.harvest_date = harvest_datetime.strftime("%m/%d")

        is_historical_simulation = start_datetime_forecast is None

        sim_start_datetime = start_datetime_history
        if is_historical_simulation:
            sim_end_datetime = end_datetime_history            
        else:
            sim_end_datetime = end_datetime_forecast

        model_params = {
            'crop': crop,
            'soil': soil,
            'plantingDatetime': planting_datetime,
            'startDatetimeHistory': start_datetime_history,
            'endDatetimeHistory': end_datetime_history,
            'startDatetimeForecast': start_datetime_forecast,
            'endDatetimeForecast': end_datetime_forecast,
            'simStartDate': sim_start_datetime.strftime("%Y/%m/%d"),
            'simEndDate': sim_end_datetime.strftime('%Y/%m/%d'),
            'harvestDate': harvest_datetime.strftime('%Y/%m/%d'),
        }

        return model_params

    def _compute_indicators(self, output_df, model_params, is_historical_simulation=False):
        output_df['Tr_ind'] = output_df['Tr']/output_df['TrPot']
        output_df['Es_ind'] = output_df['Es']/output_df['EsPot']
        output_df['B_ind'] = output_df['biomass']/output_df['biomass_ns']
        output_df['CC_ind'] = output_df['canopy_cover']/output_df['canopy_cover_ns']
        output_df['Yield_ind'] = output_df['DryYield']/output_df['YieldPot']
        output_df['GDD_ind'] = output_df['gdd_positive_count']/output_df['growing_season_count']
        output_df['WC25_ind'] = 1-output_df['wc_25_count']/output_df['growing_season_count']
        output_df['WC50_ind'] = 1-output_df['wc_50_count']/output_df['growing_season_count']
        output_df['WC75_ind'] = 1-output_df['wc_75_count']/output_df['growing_season_count']

        output_df['Tr_ind'] = round(output_df['Tr_ind'].fillna(1), 2)
        output_df['Es_ind'] = round(output_df['Es_ind'].fillna(1), 2)
        output_df['B_ind'] = round(output_df['B_ind'].fillna(1), 2)
        output_df['CC_ind'] = round(output_df['CC_ind'].fillna(1), 2)
        output_df['Yield_ind'] = round(output_df['Yield_ind'].fillna(1), 2)
        output_df['GDD_ind'] = round(output_df['GDD_ind'].fillna(1), 2)
        output_df['WC25_ind'] = round(output_df['WC25_ind'].fillna(1), 2)
        output_df['WC50_ind'] = round(output_df['WC50_ind'].fillna(1), 2)
        output_df['WC75_ind'] = round(output_df['WC75_ind'].fillna(1), 2)
        output_df['WC_ind'] = round(output_df['WaterContentPct'].fillna(1), 2)
        
        indicators = {
            'Transpiration': output_df['Tr_ind'].iloc[-2],
            'Evaporation': output_df['Es_ind'].iloc[-2],
            'Biomass': output_df['B_ind'].iloc[-2],
            'Canopy cover': output_df['CC_ind'].iloc[-2],
            'Yield': output_df['Yield_ind'].iloc[-2],
            'GDD': output_df['GDD_ind'].iloc[-2],
            'WC25':output_df['WC25_ind'].iloc[-2],
            'WC50':output_df['WC50_ind'].iloc[-2],
            'WC75':output_df['WC75_ind'].iloc[-2],
            'WC':output_df['WC_ind'].iloc[-2],
        }


        return indicators

    def _set_custom_crop(self, c_name, planting_date):
        django_crop = Crop.objects.get(name=c_name)

        # We need to initializeusing a crop because aquacrop has issues defining custom crops from scratch.
        custom_crop = AquacropCrop(c_name='Tomato', planting_date=planting_date)

        # Set custom parameters
        custom_crop.CropType=django_crop.crop_type
        custom_crop.PlantMethod=django_crop.plant_method
        custom_crop.CalendarType=django_crop.calendar_type
        custom_crop.SwitchGDD=1 if django_crop.switch_gdd else 0
        custom_crop.Emergence=django_crop.emergence
        custom_crop.EmergenceCD=django_crop.emergence_cd
        custom_crop.MaxRooting=django_crop.max_rooting
        custom_crop.MaxRootingCD=django_crop.max_rooting_cd
        custom_crop.Senescence=django_crop.senescence
        custom_crop.SenescenceCD=django_crop.senescence_cd
        custom_crop.Maturity=django_crop.maturity
        custom_crop.MaturityCD=django_crop.maturity_cd
        custom_crop.HIstart=django_crop.hi_start
        custom_crop.HIstartCD=django_crop.hi_start_cd
        custom_crop.Flowering=django_crop.flowering
        custom_crop.FloweringCD=django_crop.flowering_cd
        custom_crop.YldForm=django_crop.yld_form
        custom_crop.YldFormCD=django_crop.yld_form_cd
        custom_crop.YldWC=django_crop.yld_wc
        custom_crop.GDDMethod=django_crop.gdd_method
        custom_crop.Tbase=django_crop.t_base
        custom_crop.Tupp=django_crop.t_upp
        custom_crop.PolHeatStress=1 if django_crop.pol_heat_stress else 0
        custom_crop.Tmax_up=django_crop.t_max_up
        custom_crop.Tmax_lo=django_crop.t_max_lo
        custom_crop.PolColdStress=1 if django_crop.pol_cold_stress else 0
        custom_crop.Tmin_up=django_crop.t_min_up
        custom_crop.Tmin_lo=django_crop.t_min_lo
        custom_crop.TrColdStress=1 if django_crop.tr_cold_stress else 0
        custom_crop.GDD_up=django_crop.gdd_up
        custom_crop.GDD_lo=django_crop.gdd_lo
        custom_crop.Zmin=django_crop.z_min
        custom_crop.Zmax=django_crop.z_max
        custom_crop.fshape_r=django_crop.fshape_r
        custom_crop.SxTopQ=django_crop.sx_top_q
        custom_crop.SxBotQ=django_crop.sx_bot_q
        custom_crop.SeedSize=django_crop.seed_size
        custom_crop.PlantPop=django_crop.plant_pop
        custom_crop.CCx=django_crop.ccx
        custom_crop.CDC=django_crop.cdc
        custom_crop.CDC_CD=django_crop.cdc_cd
        custom_crop.CGC=django_crop.cgc
        custom_crop.CGC_CD=django_crop.cgc_cd
        custom_crop.Kcb=django_crop.kcb
        custom_crop.fage=django_crop.fage
        custom_crop.WP=django_crop.wp
        custom_crop.WPy=django_crop.wpy
        custom_crop.fsink=django_crop.fsink
        custom_crop.HI0=django_crop.hi0
        custom_crop.dHI_pre=django_crop.dhi_pre
        custom_crop.a_HI=django_crop.a_hi
        custom_crop.b_HI=django_crop.b_hi
        custom_crop.dHI0=django_crop.dhi0
        custom_crop.Determinant=1 if django_crop.determinant else 0
        custom_crop.exc=django_crop.exc
        custom_crop.p_up1 = django_crop.p_up1
        custom_crop.p_up2 = django_crop.p_up2
        custom_crop.p_up3 = django_crop.p_up3
        custom_crop.p_up4 = django_crop.p_up4
        custom_crop.p_lo1 = django_crop.p_lo1
        custom_crop.p_lo2 = django_crop.p_lo2
        custom_crop.p_lo3 = django_crop.p_lo3
        custom_crop.p_lo4 = django_crop.p_lo4
        custom_crop.fshape_w1 = django_crop.fshape_w1
        custom_crop.fshape_w2 = django_crop.fshape_w2
        custom_crop.fshape_w3 = django_crop.fshape_w3
        custom_crop.fshape_w4 = django_crop.fshape_w4
        custom_crop.fshape_b=django_crop.fshape_b
        custom_crop.PctZmin=django_crop.pct_z_min
        custom_crop.fshape_ex=django_crop.fshape_ex
        custom_crop.ETadj=1 if django_crop.et_adj else 0
        custom_crop.Aer=django_crop.aer
        custom_crop.LagAer=django_crop.lag_aer
        custom_crop.beta=django_crop.beta
        custom_crop.a_Tr=django_crop.a_tr
        custom_crop.GermThr=django_crop.germ_thr
        custom_crop.CCmin=django_crop.cc_min
        custom_crop.MaxFlowPct=django_crop.max_flow_pct
        custom_crop.HIini=django_crop.hi_ini
        custom_crop.bsted=django_crop.bsted
        custom_crop.bface=django_crop.bface
        # Dates
        custom_crop.planting_date=planting_date

        return custom_crop


class AquacropAvailableDataView(views.APIView):
    permission_classes = (IsAuthenticated,)

    def post(self, request):
        try:
            json_data = json.loads(request.body)

            # Get simulation scenario from supabase
            supabase_url = os.getenv('SUPABASE_URL')
            supabase_key = os.getenv('SUPABASE_ANON_KEY')

            supabase: Client = create_client(supabase_url, supabase_key)

            # json_data['simulationScenarioId'] = "bf13e656-665e-45ac-98a8-802b483c29be"

            response = supabase.table('crops')\
                .select('*')\
                .eq('id', json_data['simulationScenarioId'])\
                .execute()

            if len(response.data) > 0:
                simulation_scenario = response.data[0]
            else:
                raise ValueError("No simulation scenario found with the provided ID.")

            planting_datetime = datetime.datetime.strptime(simulation_scenario['planting_date'], "%Y-%m-%d")
            planting_date = simulation_scenario['planting_date'].replace('-','/')[5:]

            if simulation_scenario['is_custom']:
                crop = self._set_custom_crop(c_name=simulation_scenario['crop'], planting_date=planting_date)
            else:
                crop = AquacropCrop(c_name=simulation_scenario['crop'], planting_date=planting_date)

            start_datetime_history, end_datetime_history = self._get_history_datetimes(planting_datetime, crop)

            env_path= '/surface/wx/sql/agromet/agromet_irrigation'
            env = Environment(loader=FileSystemLoader(env_path))

            context = {
                'station_id': json_data['stationId'],
                'sim_start_date': start_datetime_history.strftime('%Y/%m/%d'),
                'sim_end_date': end_datetime_history.strftime('%Y/%m/%d'),
            }

            pgia_code = '8858307' # Phillip Goldson Int'l Synop
            station = Station.objects.get(id=json_data['stationId'])
            referenec_et_method = 'Penman-Monteith' if station.is_automatic or station.code==pgia_code else 'Hargreaves'
            
            if referenec_et_method == 'Penman-Monteith':
                template_name = 'available_data_penman.sql'
            else:
                template_name = 'available_data_hargreaves.sql'

            template = env.get_template(template_name)
            query = template.render(context)
            # logger.info(query)

            config = settings.SURFACE_CONNECTION_STRING
            with psycopg2.connect(config) as conn:
                df = pd.read_sql(query, conn)

            if df.empty:
                return Response({'error': 'No data'}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

            result = df.to_dict(orient='records')[0]

            if referenec_et_method == 'Penman-Monteith':
                variables=[
                    'MinTemp',
                    'MaxTemp',
                    'Precipitation',
                    'AtmosphericPressure',
                    'WindSpeed',
                    'SolarRadiation',
                    'RelativeHumidity'
                ]
            else:
                variables=[
                    'MinTemp',
                    'MaxTemp',
                    'Precipitation',
                ]
            
            results = [{
                    'variable': variable,
                    'percentage': f"{round(100*result[f'{variable}Count']/result['Days'], 2)}%",
                    'first_day': result[f'{variable}MinDay'],
                    'last_day': result[f'{variable}MaxDay'],
                } for variable in variables
            ]

            return JsonResponse({'data': results}, status=status.HTTP_200_OK)
        except json.JSONDecodeError:
            return Response({'error': 'Invalid JSON format'}, status=status.HTTP_400_BAD_REQUEST)

    def _get_history_datetimes(self, planting_datetime, crop):
        # Calculate initial harvest date using the planting year
        # Crop maturity in calendar days +30 for latest harvest date
        # harvest_datetime = planting_datetime+datetime.timedelta(days=crop.MaturityCD+30)

        harvest_datetime = planting_datetime+datetime.timedelta(days=min(364, crop.MaturityCD))
        start_datetime_history = planting_datetime-datetime.timedelta(days=90)
        
        today = datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        yestday = today - datetime.timedelta(days=1)
        if (harvest_datetime > yestday):
            end_datetime_history = yestday
        else:
            end_datetime_history = harvest_datetime

        return start_datetime_history, end_datetime_history


@method_decorator(never_cache, name="dispatch")
class CombinedUserManagementView(WxPermissionRequiredMixin, LoginRequiredMixin, TemplateView):
    """
    Combined User Management page.

    Uses SURFACE's existing page permission system rather
    than requiring Django superuser status for all users.
    """

    template_name = "wx/user_management.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        # Controls whether ordinary editing features appear.
        # API endpoints independently enforce authorization.
        context["um_can_write"] = user_can(
            self.request.user,
            "user-management",
            "write"
        )

        return context