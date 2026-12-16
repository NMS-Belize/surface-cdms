import logging
import time
from datetime import datetime as dt

import pytz
from colorfield.fields import ColorField
from django.contrib.auth.models import Group
from django.contrib.gis.db import models # for GeoDjango fields if you need them
from django.db import models as dj_models
from django.db.models import Q
from django.core.validators import MinValueValidator, MaxValueValidator
from django.urls import reverse
from django.utils.timezone import now
from croniter import croniter
from django.core.exceptions import ValidationError, ObjectDoesNotExist

from cryptography.fernet import Fernet
from django.conf import settings

from wx.enums import FlashTypeEnum

from timescale.db.models.models import TimescaleModel
from timescale.db.models.fields import TimescaleDateTimeField
from timescale.db.models.managers import TimescaleManager
from simple_history.models import HistoricalRecords
from django.utils.translation import gettext_lazy # Enumaretor
from datetime import date
from ckeditor.fields import RichTextField

class BaseModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Decoder(BaseModel):
    name = models.CharField(
        max_length=40
    )

    description = models.CharField(
        max_length=256
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Country(BaseModel):
    notation = models.CharField(max_length=16)
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256, null=True, blank=True)

    class Meta:
        verbose_name_plural = "countries"
        ordering = ['name']

    def __str__(self):
        return self.name


class Interval(BaseModel):
    symbol = models.CharField(max_length=8, )

    description = models.CharField(max_length=40)

    default_query_range = models.IntegerField(default=0)

    seconds = models.IntegerField(null=True)

    class Meta:
        ordering = ('symbol',)

    def __str__(self):
        return self.symbol


class PhysicalQuantity(BaseModel):
    name = models.CharField(
        max_length=16,
        unique=True
    )

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class MeasurementVariable(BaseModel):
    name = models.CharField(
        max_length=40,
        unique=True
    )

    physical_quantity = models.ForeignKey(
        PhysicalQuantity,
        on_delete=models.DO_NOTHING
    )

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class CodeTable(BaseModel):
    name = models.CharField(
        max_length=45,
        unique=True
    )

    description = models.CharField(
        max_length=256,
    )

    def __str__(self):
        return self.name


class Unit(BaseModel):
    symbol = models.CharField(
        max_length=16,
        unique=True
    )

    name = models.CharField(
        max_length=256,
        unique=True
    )

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class SamplingOperation(BaseModel):
    """Old sampling_operations table"""
    symbol = models.CharField(
        max_length=5,
        unique=True
    )

    name = models.CharField(
        max_length=40,
        unique=True
    )

    class Meta:
        ordering = ('symbol',)

    def __str__(self):
        return self.name


class Variable(BaseModel):
    """Old element table"""
    variable_type = models.CharField(
        max_length=40,
    )

    symbol = models.CharField(
        max_length=8,
        unique=True
    )

    name = models.CharField(
        max_length=40,
        unique=True
    )

    sampling_operation = models.ForeignKey(
        SamplingOperation,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    measurement_variable = models.ForeignKey(
        MeasurementVariable,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    unit = models.ForeignKey(
        Unit,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    precision = models.IntegerField(
        null=True,
        blank=True,
    )

    scale = models.IntegerField(
        null=True,
        blank=True,
    )

    code_table = models.ForeignKey(
        CodeTable,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    color = ColorField(default='#FF0000', null=True, blank=True)

    range_min = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Manual) Range Min')
    range_max = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Manual) Range Max')

    range_min_hourly = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Automatic) Range Min')
    range_max_hourly = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Automatic) Range Max')

    step = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Manual) Step')
    step_hourly = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Automatic) Step')

    persistence = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Manual) Persistence Variance')
    persistence_window = models.IntegerField(default=96, verbose_name = 'Global threshold (Manual) Persistence Window (In hours. Default is 96 hours)',)    

    persistence_hourly = models.FloatField(null=True, blank=True, verbose_name = 'Global threshold (Automatic) Persistence Variance')
    persistence_window_hourly = models.IntegerField(default=1, verbose_name = 'Global threshold (Automatic) Persistence Window (In hours. Default is 1 hour)',)


    default_representation = models.CharField(
        max_length=60,
        null=True,
        blank=True,
        default='line',
        choices=[('line', 'Line'), ('point', 'Point'), ('bar', 'Bar'), ('column', 'Column')])

    synoptic_code_form = models.CharField(max_length=32, null=True, blank=True)

    class Meta:
        ordering = ('name',)

    def __str__(self):
        return self.name


class DataSource(BaseModel):
    symbol = models.CharField(max_length=8, unique=True)
    name = models.CharField(max_length=32, unique=True)
    base_url = models.URLField(null=True)
    location = models.CharField(max_length=256, null=True)

    class Meta:
        verbose_name = "data source"
        verbose_name_plural = "data sources"

    def __str__(self):
        return self.name


class StationProfile(BaseModel):
    name = models.CharField(max_length=45)
    description = models.CharField(max_length=256)
    color = models.CharField(max_length=7)
    is_automatic = models.BooleanField(default=False)
    is_manual = models.BooleanField(default=True)

    class Meta:
        verbose_name = "station profile"
        verbose_name_plural = "station profiles"

    def __str__(self):
        return self.name


class AdministrativeRegionType(BaseModel):
    name = models.CharField(max_length=45)

    class Meta:
        verbose_name = "administrative region type"
        verbose_name_plural = "administrative region types"

    def __str__(self):
        return self.name


class AdministrativeRegion(BaseModel):
    name = models.CharField(max_length=45)
    country = models.ForeignKey(Country, on_delete=models.DO_NOTHING)
    administrative_region_type = models.ForeignKey(AdministrativeRegionType, on_delete=models.DO_NOTHING)

    class Meta:
        verbose_name = "administrative region"
        verbose_name_plural = "administrative regions"
        ordering = ['country']

    def __str__(self):
        return self.name


class StationType(BaseModel):
    name = models.CharField(max_length=45)
    description = models.CharField(max_length=256)
    parent_type = models.ForeignKey('self', on_delete=models.DO_NOTHING, null=True)

    class Meta:
        verbose_name = "station type"
        verbose_name_plural = "station types"

    def __str__(self):
        return self.name


class StationCommunication(BaseModel):
    name = models.CharField(max_length=45)
    description = models.CharField(max_length=256)
    color = models.CharField(max_length=7)

    class Meta:
        verbose_name = "station communication"
        verbose_name_plural = "station communications"

    def __str__(self):
        return self.description


class WMOStationType(BaseModel):
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256, null=True, blank=True)
    notation = models.CharField(max_length=256, null=True, blank=True)

    def __str__(self):
        return self.name


class WMORegion(BaseModel):
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256, null=True, blank=True)
    notation = models.CharField(max_length=256, null=True, blank=True)

    def __str__(self):
        return self.name


class WMOReportingStatus(BaseModel):
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256, null=True, blank=True)
    notation = models.CharField(max_length=256, null=True, blank=True)

    def __str__(self):
        return self.name
    
class CountryISOCode(BaseModel):
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256, null=True, blank=True)
    notation = models.CharField(max_length=256, unique=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name
    
class UTCOffsetMinutes (BaseModel):
    hours = models.CharField(max_length=256, unique=True)
    minutes = models.IntegerField()

    def __str__(self):
        return self.hours

class WMOProgram(BaseModel):
    name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=512, null=True, blank=True)
    notation = models.CharField(max_length=256, null=True, blank=True)
    path = models.CharField(max_length=256, null=True, blank=True)    

    def __str__(self):
        return self.name

class Watershed(models.Model):
    watershed = models.CharField(max_length=128)
    size = models.CharField(max_length=16)
    acres = models.FloatField()
    hectares = models.FloatField()
    shape_leng = models.FloatField()
    shape_area = models.FloatField()
    geom = models.MultiPolygonField(srid=4326)


class Station(BaseModel):    
    name = models.CharField(max_length=256, unique=True)
    
    alias_name = models.CharField(max_length=256, null=True, blank=True, unique=True)
    
    begin_date = models.DateTimeField(null=True)
    
    relocation_date = models.DateTimeField(null=True, blank=True)
    
    end_date = models.DateTimeField(null=True, blank=True)
    
    network = models.CharField(max_length=256, null=True, blank=True)
    
    longitude = models.FloatField(validators=[
        MinValueValidator(-180.), MaxValueValidator(180.)
    ])
    
    latitude = models.FloatField(validators=[
        MinValueValidator(-90.),
        MaxValueValidator(90.)
    ])
    
    elevation = models.FloatField(null=True, verbose_name="Elevation (m)")
    
    code = models.CharField(max_length=64, unique=True)
    
    reference_station = models.ForeignKey('self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True)
    
    wmo = models.IntegerField(
        null=True,
        blank=True
    )
    
    wigos = models.CharField(
        null=True,
        max_length=64,
        blank=True,
    )

    wigos_part_1 = models.IntegerField(
        null=True,
        blank=True,
    )

    wigos_part_2 = models.ForeignKey(
        CountryISOCode,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    wigos_part_3 = models.IntegerField(
        null=True,
        blank=True,
        validators=[
        MinValueValidator(0),
        MaxValueValidator(65534)
        ]
    )

    wigos_part_4 = models.CharField(
        unique=True,
        null=True,
        blank=True,
        max_length=16,
    )

    is_active = models.BooleanField(default=True, verbose_name="Active Station")

    reporting_status = models.ForeignKey(
        WMOReportingStatus,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )

    international_exchange = models.BooleanField(default=False, verbose_name="Enable Publishing to WIS2")
    
    is_automatic = models.BooleanField(default=False, verbose_name="Automatic Station")
    
    is_synoptic = models.BooleanField(default=False, verbose_name="Synoptic Station")

    is_reference = models.BooleanField(default=False, verbose_name="Reference Station")
    
    synoptic_code = models.IntegerField(
        null=True,
        blank=True
    )
    
    synoptic_type = models.CharField(
        max_length=4,
        null=True,
        blank=True
    )

    organization = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    observer = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    watershed = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    z = models.FloatField(
        null=True,
        blank=True
    )
    
    datum = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    zone = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    ground_water_province = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    river_code = models.IntegerField(
        null=True,
        blank=True
    )
    
    river_course = models.CharField(
        max_length=64,
        null=True,
        blank=True
    )
    
    catchment_area_station = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    river_origin = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    easting = models.FloatField(
        null=True,
        blank=True
    )
    
    northing = models.FloatField(
        null=True,
        blank=True
    )
    
    river_outlet = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    river_length = models.IntegerField(
        null=True,
        blank=True
    )
    
    local_land_use = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    soil_type = models.CharField(
        max_length=64,
        null=True,
        blank=True
    )
    
    site_description = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    land_surface_elevation = models.FloatField(
        null=True,
        blank=True
    )
    
    screen_length = models.FloatField(
        null=True,
        blank=True
    )
    
    top_casing_land_surface = models.FloatField(
        null=True,
        blank=True
    )
    
    depth_midpoint = models.FloatField(
        null=True,
        blank=True
    )
    
    screen_size = models.FloatField(
        null=True,
        blank=True
    )
    
    casing_type = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    casing_diameter = models.FloatField(
        null=True,
        blank=True
    )
    
    existing_gauges = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    flow_direction_at_station = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    flow_direction_above_station = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    flow_direction_below_station = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    bank_full_stage = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    bridge_level = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    access_point = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    temporary_benchmark = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    mean_sea_level = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    data_type = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    frequency_observation = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    historic_events = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    other_information = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    profile = models.ForeignKey(
        StationProfile,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True
    )
    
    hydrology_station_type = models.CharField(
        max_length=64,
        null=True,
        blank=True
    )
    
    is_surface = models.BooleanField(default=True)
    
    station_details = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    remarks = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )        
    
    country = models.ForeignKey(
        Country,
        on_delete=models.DO_NOTHING,
        null=True
    )
    
    region = models.ForeignKey(
        AdministrativeRegion,
        on_delete=models.DO_NOTHING,
        null=True,
    )
    
    data_source = models.ForeignKey(
        DataSource,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True
    )
    
    communication_type = models.ForeignKey(
        StationCommunication,
        on_delete=models.DO_NOTHING,
        null=True
    )
    
    utc_offset_minutes = models.IntegerField(
        validators=[
            MaxValueValidator(720),
            MinValueValidator(-720)
        ]
    )
    
    alternative_names = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    wmo_station_type = models.ForeignKey(
        WMOStationType,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True
    )
    
    wmo_region = models.ForeignKey(
        WMORegion,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True,
    )
    
    wmo_program = models.ForeignKey(
        WMOProgram,
        on_delete=models.DO_NOTHING,
        null=True,
        blank=True
    )
    
    wmo_station_plataform = models.CharField(
        max_length=256,
        null=True,
        blank=True
    )
    
    operation_status = models.BooleanField(default=True)

    class Meta:
        # unique_together = ('data_source', 'code')
        ordering = ('name',)

    def get_absolute_url(self):
        """Returns the url to access a particular instance of Station."""
        return reverse('station-detail', args=[str(self.id)])

    def __str__(self):
        return self.name + ' - ' + self.code


# Specifies the minute offsets within the hour for triggering scheduled wis2box data pushes.
class Wis2PublishOffset(models.Model):
    code = models.IntegerField()
    description = models.CharField(max_length=256)
    cron_schedule = models.CharField(max_length=64, default="5 * * * *") # the default is set to 5 min after each hour

    def __str__(self):
        return self.description


# holds all stations which allow international exhange (internationa_exchange = True in the Station model)
# this model is automatically updated by a signal (update_wis2boxPublish_on_international_exchange_change)
class Wis2BoxPublish(models.Model):
    # dynamically getting the default publishing_offset
    def get_default_wis2_publish_offset():
        try:
            return Wis2PublishOffset.objects.get(pk=1).pk
        except ObjectDoesNotExist:
            # Handle the case where the object doesn't exist.
            # You might want to create it, raise an exception, or return None.
            # Example: create it.
            return Wis2PublishOffset.objects.create(code=5, description="5 min").pk

    station = models.ForeignKey(Station, related_name="publish_stations", on_delete=models.CASCADE)
    publishing = models.BooleanField(default=False)
    publishing_offset = models.ForeignKey(Wis2PublishOffset, on_delete=models.DO_NOTHING, default=get_default_wis2_publish_offset)
    publish_success = models.IntegerField(default=0) # this field is automatically updated by a signal (update_wis2boxPublish_on_logs_add)
    publish_fail = models.IntegerField(default=0) # this field is automatically updated by a signal (update_wis2boxPublish_on_logs_add)
    local_wis2 = models.BooleanField(default=False)
    regional_wis2 = models.BooleanField(default=False)
    hybrid = models.BooleanField(default=False)
    hybrid_station = models.ForeignKey(Station, related_name="hybrid_stations", on_delete=models.SET_NULL, null=True, blank=True)
    add_gts = models.BooleanField(default=False) # add gts headers
    base_aws = models.BooleanField(default=True) # if true get aws data from the base station else get manual data
    hybrid_aws = models.BooleanField(default=False) # if true get aws data from the hybrid station else get manual data


# holds the local wis credentials
class LocalWisCredentials(models.Model):
    """
    A model that ensures only one instance exists, replacing old ones.
    """

    local_wis2_ip_address = models.CharField(max_length=255)
    local_wis2_port = models.IntegerField()
    local_wis2_username = models.CharField(max_length=255)
    local_wis2_password = models.TextField()

    def set_passwords(self, local_password):
        self.local_wis2_password = settings.CIPHER_SUITE.encrypt(local_password.encode()).decode()
        self.save()

    def get_local_password(self):
        return settings.CIPHER_SUITE.decrypt(self.local_wis2_password.encode()).decode()

    def save(self, *args, **kwargs):
        existing = LocalWisCredentials.objects.all()
        if existing.exists():
            existing.delete()  # Delete all existing instances
        super(LocalWisCredentials, self).save(*args, **kwargs)

    @classmethod
    def load(cls):
        return cls.objects.first() or cls()

    def __str__(self):
        return "Local WisCredentials Instance"
    

# holds the regional wis credentials
class RegionalWisCredentials(models.Model):
    """
    A model that ensures only one instance exists, replacing old ones.
    """

    regional_wis2_ip_address = models.CharField(max_length=255)
    regional_wis2_port = models.IntegerField()
    regional_wis2_username = models.CharField(max_length=255)
    regional_wis2_password = models.TextField()

    def set_passwords(self, regional_password):
        self.regional_wis2_password = settings.CIPHER_SUITE.encrypt(regional_password.encode()).decode()
        self.save()
    
    def get_regional_password(self):
        return settings.CIPHER_SUITE.decrypt(self.regional_wis2_password.encode()).decode()

    def save(self, *args, **kwargs):
        existing = RegionalWisCredentials.objects.all()
        if existing.exists():
            existing.delete()  # Delete all existing instances
        super(RegionalWisCredentials, self).save(*args, **kwargs)

    @classmethod
    def load(cls):
        return cls.objects.first() or cls()

    def __str__(self):
        return "Regional WisCredentials Instance"


# holdes wsi2box publish logs
class Wis2BoxPublishLogs(models.Model):
    created_at = models.DateTimeField()
    last_modified = models.DateTimeField(auto_now=True)
    publish_station = models.ForeignKey(Wis2BoxPublish, on_delete=models.CASCADE)
    success_log = models.BooleanField()
    log = models.TextField()
    wis2message_exist = models.BooleanField() # will control weather the message was generated and saved to the field below
    wis2message = models.TextField(default="")



class StationVariable(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)
    first_measurement = models.DateTimeField(null=True, blank=True)
    last_measurement = models.DateTimeField(null=True, blank=True)
    last_value = models.FloatField(null=True, blank=True)
    height = models.FloatField(null=True, blank=True)
    last_data_datetime = models.DateTimeField(null=True, blank=True)
    last_data_value = models.FloatField(null=True, blank=True)
    last_data_code = models.CharField(max_length=60, null=True, blank=True)

    class Meta:
        unique_together = ("station", "variable")
        ordering = ["station__id", "variable__id", ]


class QualityFlag(BaseModel):
    symbol = models.CharField(max_length=8, unique=True)
    name = models.CharField(max_length=256, unique=True)
    color = ColorField(default='#FF0000', null=True, blank=True)

    def __str__(self):
        return self.name


def document_directory_path(instance, filename):
    # file will be uploaded to MEDIA_ROOT/user_<id>/<filename>
    path_to_file = 'documents/{0}_{1}.{2}'.format(instance.station.code, time.strftime("%Y%m%d_%H%M%S"),
                                                  filename.split('.')[-1])
    logging.info(f"Saving file {filename} in {path_to_file}")
    return path_to_file


class Document(BaseModel):
    alias = models.CharField(max_length=256, null=True)
    file = models.FileField(upload_to=document_directory_path)
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    processed = models.BooleanField(default=False)
    decoder = models.ForeignKey(Decoder, on_delete=models.CASCADE, null=True, blank=True)

    def __str__(self):
        return self.file.name


DATA_EXPORT_MODE_CHOICES = [
    ("legacy", "Legacy AQC/MQC settings"),
    ("validated", "Validated data"),
    ("qc_good", "Good data (Effective QC)"),
    ("all", "All data"),
    ("summary", "Stored summary"),
]


class CombineDataFile(BaseModel):
    ready_at = models.DateTimeField(null=True, blank=True)
    ready = models.BooleanField(default=False)
    initial_date = models.DateTimeField(null=True, blank=True)
    final_date = models.DateTimeField(null=True, blank=True)
    aqc_checks = models.BooleanField(null=False, blank=False, default=False)  # Legacy AQC filter.
    mqc_checks = models.BooleanField(null=False, blank=False, default=False)  # Legacy manual-flag filter.
    # New exports set this explicitly; existing history keeps its original meaning.
    export_mode = models.CharField(max_length=16, choices=DATA_EXPORT_MODE_CHOICES, default="legacy")
    source = models.CharField(max_length=30, null=False, blank=False, default="Raw data")
    lines = models.IntegerField(null=True, blank=True, default=None)
    prepared_by = models.CharField(max_length=256, null=True, blank=True)
    stations_ids = models.TextField(null=False, blank=False)
    variable_ids = models.TextField(null=True, blank=True)
    aggregation = models.CharField(max_length=256, null=True, blank=False, default="N/A")

    def __str__(self):
        return 'file ' + str(self.id)


class DataFile(BaseModel):
    ready_at = models.DateTimeField(null=True, blank=True)
    ready = models.BooleanField(default=False)
    initial_date = models.DateTimeField(null=True, blank=True)
    final_date = models.DateTimeField(null=True, blank=True)
    aqc_checks = models.BooleanField(null=False, blank=False, default=False)  # Legacy AQC filter.
    mqc_checks = models.BooleanField(null=False, blank=False, default=False)  # Legacy manual-flag filter.
    export_mode = models.CharField(max_length=16, choices=DATA_EXPORT_MODE_CHOICES, default="legacy")
    source = models.CharField(max_length=30, null=False, blank=False, default="Raw data")
    lines = models.IntegerField(null=True, blank=True, default=None)
    prepared_by = models.CharField(max_length=256, null=True, blank=True)
    interval_in_seconds = models.IntegerField(null=True, blank=True)

    def __str__(self):
        return 'file ' + str(self.id)


class DataFileStation(BaseModel):
    datafile = models.ForeignKey(DataFile, on_delete=models.CASCADE)
    station = models.ForeignKey(Station, on_delete=models.CASCADE)


class DataFileVariable(BaseModel):
    datafile = models.ForeignKey(DataFile, on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.CASCADE)


class StationFile(BaseModel):
    name = models.CharField(max_length=256, null=True)
    file = models.FileField(upload_to='station_files/%Y/%m/%d/')
    station = models.ForeignKey(Station, on_delete=models.CASCADE)

    def __str__(self):
        return self.name


class Format(BaseModel):
    name = models.CharField(
        max_length=40,
        unique=True,
    )

    description = models.CharField(
        max_length=256,
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class VariableFormat(BaseModel):
    variable = models.ForeignKey(
        Variable,
        on_delete=models.DO_NOTHING,
    )

    format = models.ForeignKey(
        Format,
        on_delete=models.DO_NOTHING,
    )

    interval = models.ForeignKey(
        Interval,
        on_delete=models.DO_NOTHING,
    )

    lookup_key = models.CharField(
        max_length=255,
    )

    class Meta:
        ordering = ['variable', 'format', ]

    def __str__(self):
        return '{} {}'.format(self.variable, self.format)


class PeriodicJobType(BaseModel):
    name = models.CharField(
        max_length=40,
        unique=True,
    )

    description = models.CharField(
        max_length=256,
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class PeriodicJob(BaseModel):
    periodic_job_type = models.ForeignKey(
        PeriodicJobType,
        on_delete=models.DO_NOTHING,
    )

    station = models.ForeignKey(
        Station,
        on_delete=models.DO_NOTHING,
    )

    is_running = models.BooleanField(
        default=False,
    )

    last_record = models.IntegerField(
        default=0,
    )

    class Meta:
        ordering = ('station', 'periodic_job_type',)


class NoaaTransmissionType(models.Model):
    acronym = models.CharField(max_length=5, unique=True)
    description = models.CharField(max_length=255)

    def __str__(self):
        return self.acronym


class NoaaTransmissionRate(models.Model):
    rate = models.IntegerField(unique=True)

    def __str__(self):
        return str(self.rate)


class NoaaDcp(BaseModel):
    dcp_address = models.CharField(max_length=256)
    first_channel = models.IntegerField(null=True, blank=True)
    first_channel_type = models.ForeignKey(NoaaTransmissionType, on_delete=models.CASCADE, related_name="first_channels", null=True, blank=True)
    second_channel = models.IntegerField(null=True, blank=True)
    second_channel_type = models.ForeignKey(NoaaTransmissionType, on_delete=models.CASCADE,
                                            related_name="second_channels", null=True, blank=True)
    first_transmission_time = models.TimeField()
    transmission_window = models.TimeField()
    transmission_period = models.TimeField()
    last_datetime = models.DateTimeField(null=True, blank=True)
    config_file = models.FileField(upload_to='', null=True, blank=True)
    config_data = models.TextField(null=True, blank=True)

    def save(self, *args, **kwargs):
        if self.config_file.name is not None:
            if self.config_file.name.endswith('.ssf'):
                self.config_data = self.config_file.open("r").read()
                self.config_file.delete()
        super().save(*args, **kwargs)         

    def __str__(self):
        return self.dcp_address


class NoaaDcpsStation(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    noaa_dcp = models.ForeignKey(NoaaDcp, on_delete=models.CASCADE)
    decoder = models.ForeignKey(Decoder, on_delete=models.CASCADE)
    interval = models.ForeignKey(Interval, on_delete=models.CASCADE)
    format = models.ForeignKey(Format, on_delete=models.CASCADE)
    start_date = models.DateTimeField()
    end_date = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return "{} {} - {}".format(self.station, self.noaa_dcp, self.interval)

    class Meta:
        verbose_name = "NMS DCP Station"
        verbose_name_plural = "NMS DCP Stations"


class Flash(BaseModel):
    type = models.CharField(max_length=60, choices=[(flashType.name, flashType.value) for flashType in FlashTypeEnum])
    datetime = models.DateTimeField()
    latitude = models.FloatField()
    longitude = models.FloatField()
    peak_current = models.IntegerField()
    ic_height = models.IntegerField()
    num_sensors = models.IntegerField()
    ic_multiplicity = models.IntegerField()
    cg_multiplicity = models.IntegerField()
    start_datetime = models.DateTimeField()
    duration = models.IntegerField()
    ul_latitude = models.FloatField()
    ul_longitude = models.FloatField()
    lr_latitude = models.FloatField()
    lr_longitude = models.FloatField()

    def __str__(self):
        return "{} {} - {}".format(self.latitude, self.longitude, self.datetime)


class QcRangeThreshold(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.CASCADE)
    range_min = models.FloatField()
    range_max = models.FloatField()
    month = models.IntegerField(default=1)

    def __str__(self):
        return f"station={self.station.code} variable={self.variable.symbol} month={self.month}"

    class Meta:
        ordering = ('station', 'variable', 'month')
        unique_together = ("station", "variable", "month",)


class QcStepThreshold(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.CASCADE)
    step_min = models.FloatField()
    step_max = models.FloatField()

    class Meta:
        ordering = ('station', 'variable')
        unique_together = ("station", "variable")


class QcPersistThreshold(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.CASCADE)
    window = models.IntegerField()
    minimum_variance = models.FloatField()

    class Meta:
        ordering = ('station', 'variable', 'window')
        unique_together = ("station", "variable")


class FTPServer(BaseModel):
    name = models.CharField(max_length=64, unique=True)
    host = models.CharField(max_length=256)
    port = models.IntegerField()
    username = models.CharField(max_length=128)
    password = models.CharField(max_length=128)
    is_active_mode = models.BooleanField()

    def __str__(self):
        return f'{self.name} - {self.host}:{self.port}'

    class Meta:
        unique_together = ('host', 'port', 'username', 'password')


class StationFileIngestion(BaseModel):
    ftp_server = models.ForeignKey(FTPServer, on_delete=models.CASCADE)
    remote_folder = models.CharField(max_length=1024)
    station = models.ForeignKey(Station, on_delete=models.CASCADE)
    file_pattern = models.CharField(max_length=256)
    decoder = models.ForeignKey(Decoder, on_delete=models.DO_NOTHING)
    cron_schedule = models.CharField(max_length=64, default='15/15 * * * *')
    utc_offset_minutes = models.IntegerField()
    delete_from_server = models.BooleanField()
    is_active = models.BooleanField(default=True)
    is_binary_transfer = models.BooleanField(default=False)
    process_in_chunks = models.BooleanField(default=False)
    is_highfrequency_data = models.BooleanField(default=False)
    override_data_on_conflict = models.BooleanField(default=False)

    class Meta:
        unique_together = ('ftp_server', 'remote_folder', 'station')
        constraints = [
            models.CheckConstraint(
                check=~(
                    Q(is_highfrequency_data=True)
                    & Q(process_in_chunks=True)
                ),
                name="station_file_ingestion_not_hf_and_chunked",
            ),
        ]

    def clean(self):
        super().clean()

        if self.is_highfrequency_data and self.process_in_chunks:
            raise ValidationError(
                "A station file ingestion cannot be both high-frequency data and process-in-chunks data."
            )

    def __str__(self):
        return f'{self.ftp_server} - {self.station}'


class StationDataFileStatus(BaseModel):
    name = models.CharField(max_length=128)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "station data file status"
        verbose_name_plural = "station data file statuses"


class StationDataFile(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    decoder = models.ForeignKey(Decoder, on_delete=models.DO_NOTHING)
    status = models.ForeignKey(StationDataFileStatus, on_delete=models.DO_NOTHING)
    utc_offset_minutes = models.IntegerField()
    filepath = models.CharField(max_length=1024)
    file_hash = models.CharField(max_length=128, db_index=True)
    file_size = models.IntegerField()
    observation = models.TextField(max_length=1024, null=True, blank=True)
    process_in_chunks = models.BooleanField(default=False)
    is_highfrequency_data = models.BooleanField(default=False)
    override_data_on_conflict = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=~(
                    Q(is_highfrequency_data=True)
                    & Q(process_in_chunks=True)
                ),
                name="station_data_file_not_hf_and_chunked",
            ),
        ]

    def clean(self):
        super().clean()

        if self.is_highfrequency_data and self.process_in_chunks:
            raise ValidationError(
                "A station data file cannot be both high-frequency data and process-in-chunks data."
            )

    def __str__(self):
        return f'{self.filepath}'
    

class ManualStationDataFile(BaseModel):
    file_name = models.CharField(max_length=1024, null=False, blank=False)
    status = models.ForeignKey(StationDataFileStatus, on_delete=models.DO_NOTHING)
    filepath = models.CharField(max_length=1024)
    upload_date = models.DateTimeField(auto_now_add=True)
    stations_list = models.TextField(null=False, blank=True)
    month = models.CharField(max_length=128, default="Not Found")
    observation = models.TextField(null=True, blank=True)
    override_data_on_conflict = models.BooleanField(default=False)
    is_manually_reviewed = models.BooleanField(default=False)
    finished_at = models.DateTimeField(null=True, blank=True)
    initiated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="manual_station_imports_initiated",
    )

    def __str__(self):
        return f'{self.filepath}'


class HourlySummaryTask(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    datetime = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class DailySummaryTask(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    date = models.DateField()
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)


class DcpMessages(BaseModel):
    # 8 hex digit DCP Address
    noaa_dcp = models.ForeignKey(NoaaDcp, on_delete=models.DO_NOTHING)

    # YYDDDHHMMSS – Time the message arrived at the Wallops receive station.
    # The day is represented as a three digit day of the year (julian day).
    datetime = models.DateTimeField()

    # 1 character failure code
    failure_code = models.CharField(max_length=1)

    # 2 decimal digit signal strength
    signal_strength = models.CharField(max_length=2)

    # 2 decimal digit frequency offset
    frequency_offset = models.CharField(max_length=2)

    # 1 character modulation index
    modulation_index = models.CharField(max_length=1)

    # 1 character data quality indicator
    data_quality = models.CharField(max_length=1)

    # 3 decimal digit GOES receive channel
    channel = models.CharField(max_length=3)

    # 1 character GOES spacecraft indicator (‘E’ or ‘W’)
    spacecraft_indicator = models.CharField(max_length=1)

    # 2 character data source code Data Source Code Table
    data_source = models.ForeignKey(DataSource, on_delete=models.DO_NOTHING)

    # 5 decimal digit message data length
    message_data_length = models.CharField(max_length=5)

    payload = models.TextField()

    def stations(self):
        """
        Return all stations associated with this DCP
        when the message was received.

        Start dates are inclusive, end dates are exclusive.
        A NULL end date means the association remains active.
        """

        associations = NoaaDcpsStation.objects.filter(
            noaa_dcp=self.noaa_dcp,
            start_date__lte=self.datetime
        ).filter(
            Q(end_date__isnull=True) |
            Q(end_date__gt=self.datetime)
        ).select_related('station')

        return [association.station for association in associations]

    class Meta:
        unique_together = ('noaa_dcp', 'datetime')
        ordering = ('noaa_dcp', 'datetime')

    @classmethod
    def create(cls, header, payload):
        # 5020734E20131172412G44+0NN117EXE00278
        dcp_address = header[:8]
        print(f"create header={header}  dcp_address={dcp_address}")
        noaa_dcp = NoaaDcp.objects.get(dcp_address=dcp_address)
        datetime = pytz.utc.localize(dt.strptime(header[8:19], '%y%j%H%M%S'))
        failure_code = header[19:20]
        signal_strength = header[20:22]
        frequency_offset = header[22:24]
        modulation_index = header[24:25]
        data_quality = header[25:26]
        channel = header[26:29]
        spacecraft_indicator = header[29:30]
        data_source = header[30:32]
        data_source_obj, created = DataSource.objects.get_or_create(symbol=data_source,
                                                                    defaults={
                                                                        'name': data_source,
                                                                        'created_at': now(),
                                                                        'updated_at': now()
                                                                    })
        message_data_length = header[32:37]

        dcp_msg = cls(
            noaa_dcp=noaa_dcp,
            datetime=datetime,
            failure_code=failure_code,
            signal_strength=signal_strength,
            frequency_offset=frequency_offset,
            modulation_index=modulation_index,
            data_quality=data_quality,
            channel=channel,
            spacecraft_indicator=spacecraft_indicator,
            data_source=data_source_obj,
            message_data_length=message_data_length,
            payload=payload
        )

        return dcp_msg


class RatingCurve(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    start_date = models.DateTimeField()

    def __str__(self):
        return f'{self.station.name} - {self.start_date}'


class RatingCurveTable(BaseModel):
    rating_curve = models.ForeignKey(RatingCurve, on_delete=models.DO_NOTHING)
    h = models.FloatField()
    q = models.FloatField()


class StationImage(BaseModel):
    station = models.ForeignKey(Station, related_name='station_images', on_delete=models.CASCADE)
    name = models.CharField(max_length=256)
    path = models.FileField(upload_to='station_images/%Y/%m/%d/')
    description = models.CharField(max_length=256, null=True, blank=True)

    def __str__(self):
        return self.name


class HydroMLPrediction(BaseModel):
    name = models.CharField(max_length=256)
    hydroml_prediction_id = models.IntegerField()
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)

    class Meta:
        unique_together = ('hydroml_prediction_id', 'variable')

    def __str__(self):
        return self.name


class HydroMLPredictionMapping(BaseModel):
    hydroml_prediction = models.ForeignKey(HydroMLPrediction, on_delete=models.DO_NOTHING)
    prediction_result = models.CharField(max_length=32)
    quality_flag = models.ForeignKey(QualityFlag, on_delete=models.DO_NOTHING)

    class Meta:
        unique_together = ('hydroml_prediction', 'quality_flag')

    def __str__(self):
        return f'{self.prediction_result} - {self.quality_flag}'


class Neighborhood(BaseModel):
    name = models.CharField(max_length=256, unique=True)

    def __str__(self):
        return self.name


class StationNeighborhood(BaseModel):
    neighborhood = models.ForeignKey(Neighborhood, related_name='neighborhood_stations', on_delete=models.DO_NOTHING)
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)

    class Meta:
        unique_together = ('neighborhood', 'station')

    def __str__(self):
        return f'{self.neighborhood.name} - {self.station}'


class HydroMLPredictionStation(BaseModel):
    prediction = models.ForeignKey(HydroMLPrediction, on_delete=models.DO_NOTHING)
    neighborhood = models.ForeignKey(Neighborhood, on_delete=models.DO_NOTHING)
    target_station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    data_period_in_minutes = models.IntegerField()
    interval_in_minutes = models.IntegerField()

    def __str__(self):
        return f'{self.prediction.name} - {self.neighborhood.name}'


class StationDataMinimumInterval(BaseModel):
    datetime = models.DateTimeField()
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)
    minimum_interval = models.TimeField(null=True, blank=True)
    record_count = models.IntegerField()
    ideal_record_count = models.IntegerField()
    record_count_percentage = models.FloatField()

    class Meta:
        unique_together = ('datetime', 'station', 'variable')

    def __str__(self):
        return f'{self.datetime}: {self.station} - {self.variable}'


class BackupTask(BaseModel):
    def cron_validator(cron_exp):
        if not croniter.is_valid(cron_exp):
            raise ValidationError('%(cron_exp)s is not a valid cron expression!',
                                  params={'cron_exp': cron_exp})

    name = models.CharField(max_length=1024)
    cron_schedule = models.CharField(max_length=64, default='0 0 * * *', validators=[cron_validator])
    file_name = models.CharField(max_length=1024)
    retention = models.IntegerField(verbose_name="Retention (in days)")
    ftp_server = models.ForeignKey(FTPServer, on_delete=models.CASCADE, null=True, blank=True)
    remote_folder = models.CharField(max_length=1024)
    is_active = models.BooleanField()

    def __str__(self):
        return self.name  


class BackupLog(BaseModel):
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=64)
    message = models.CharField(max_length=1024)
    backup_task = models.ForeignKey(BackupTask, on_delete=models.CASCADE)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True, db_index=True)
    file_path = models.CharField(max_length=1024)
    file_size = models.FloatField(null=True, blank=True, verbose_name="File Size (MB)")


class ElementDecoder(BaseModel):
    element_name = models.CharField(max_length=64)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING, null=True, blank=True)
    decoder = models.ForeignKey(Decoder, on_delete=models.DO_NOTHING, null=True, blank=True)


class HighFrequencyData(BaseModel):
    datetime = TimescaleDateTimeField(interval="1 day")
    measured = models.FloatField()
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)

    objects = models.Manager()
    timescale = TimescaleManager()

    class Meta:
        constraints =[models.UniqueConstraint(
                fields=['datetime', 'station', 'variable'],
                name="unique_datetime_station_id_variable_id"
             ),
        ]


class HFSummaryTask(BaseModel):
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ('station', 'variable', 'start_datetime', 'end_datetime')


class Manufacturer(BaseModel):
    name = models.CharField(unique=True, max_length=64)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name
 

class FundingSource(BaseModel):
    name = models.CharField(max_length=128)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name    


class EquipmentType(BaseModel):
    name = models.CharField(unique=True, max_length=64)
    description = models.CharField(max_length=256)
    report_template = RichTextField(blank=True, null=True)

    class Meta:
        verbose_name = "equipment type"
        verbose_name_plural = "equipment types"
        ordering = ['name']

    def __str__(self):
        return self.name  
   

class EquipmentModel(BaseModel):
    name = models.CharField(unique=True, max_length=256)
    description = models.CharField(blank=True, null=True, max_length=256)

    class Meta:
        verbose_name = "equipment model"
        verbose_name_plural = "equipment models"
        ordering = ['name']

    def __str__(self):
        return self.name  
    

class Equipment(BaseModel):
    class EquipmentClassification(models.TextChoices):
        FULLY_FUNCTIONAL = 'F', gettext_lazy('Fully Functional')
        PARTIALLY_FUNCTIONAL = 'P', gettext_lazy('Partially Functional')
        NOT_FUNCTIONAL = 'N', gettext_lazy('Not Functional')

    equipment_type = models.ForeignKey(EquipmentType, null=True, blank=False, on_delete=models.SET_NULL)
    manufacturer = models.ForeignKey(Manufacturer, null=True, blank=False, on_delete=models.SET_NULL)
    location = models.ForeignKey(Station, null=True, blank=True, on_delete=models.SET_NULL)
    funding_source = models.ForeignKey(FundingSource, null=True, blank=False, on_delete=models.SET_NULL)
    model = models.ForeignKey(EquipmentModel, null=True, blank=False, on_delete=models.SET_NULL)
    serial_number = models.CharField(max_length=64)
    acquisition_date = models.DateField()
    first_deploy_date = models.DateField(blank=True, null=True)
    last_deploy_date = models.DateField(blank=True, null=True)
    last_calibration_date = models.DateField(blank=True, null=True)
    next_calibration_date = models.DateField(blank=True, null=True)
    decommission_date = models.DateField(blank=True, null=True)
    classification = models.CharField(max_length=1, choices=EquipmentClassification.choices, null=True)
    history = HistoricalRecords()

    class Meta:
        unique_together = ("equipment_type", "serial_number")
        verbose_name = "equipment"
        verbose_name_plural = "equipment"

    @property
    def location_display(self):
        return self.location.name if self.location else "Office"

    def __str__(self):
        model_name = self.model.name if self.model else "Unknown Model"
        return f"{self.equipment_type.name} {model_name} {self.serial_number}"
   

class VisitType(BaseModel):
    name = models.CharField(max_length=64, unique=True, blank=False, null=False)
    description = models.CharField(max_length=256, blank=True, null=True)


class Technician(BaseModel): # Singular
    name = models.CharField(max_length=64, unique=True, blank=False, null=False)


def no_future(value):
    today = date.today()
    if value > today:
        raise ValidationError('Visit date cannot be in the future.')


class MaintenanceReport(BaseModel):
    class Status(models.TextChoices):
        APPROVED = 'A', gettext_lazy('Approved')
        DRAFT = 'D', gettext_lazy('Draft')
        PUBLISHED = 'P', gettext_lazy('Published')
        DELETED = '-', gettext_lazy('Deleted')

    # New Maintenace Report
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)

    visit_type = models.ForeignKey(VisitType, on_delete=models.DO_NOTHING)

    responsible_technician = models.ForeignKey(Technician, related_name='responsible_technician', on_delete=models.DO_NOTHING)

    visit_date = models.DateField(help_text="Enter the date of the visit", validators=[no_future])

    initial_time = models.TimeField() # Set timezone

    status = models.CharField(max_length=1, choices=Status.choices, default=Status.DRAFT)
    
    # First Snippet
    station_on_arrival_conditions = RichTextField(blank=True, null=True)

    # Penultimate Snippet
    contacts = RichTextField(blank=True, null=True)

    # Last Snippet
    other_technician_1 = models.ForeignKey(Technician, related_name='other_technician_1', on_delete=models.DO_NOTHING, blank=True, null=True)
    other_technician_2 = models.ForeignKey(Technician, related_name='other_technician_2', on_delete=models.DO_NOTHING, blank=True, null=True)
    other_technician_3 = models.ForeignKey(Technician, related_name='other_technician_3', on_delete=models.DO_NOTHING, blank=True, null=True)

    next_visit_date = models.DateField(blank=True, null=True)

    end_time = models.TimeField(blank=True, null=True) # Set timezone

    current_visit_summary = RichTextField(blank=True, null=True)
    next_visit_summary = RichTextField(blank=True, null=True)

    data_logger_file = models.TextField(blank=True, null=True)
    data_logger_file_name = models.TextField(blank=True, null=True)

    class Meta:
        unique_together = ('station', 'visit_date')    


class StationProfileEquipmentType(BaseModel):
    station_profile = models.ForeignKey(StationProfile, on_delete=models.DO_NOTHING)
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.DO_NOTHING)
    equipment_type_order = models.IntegerField(validators=[MinValueValidator(1)])

    class Meta:
        unique_together = (('station_profile', 'equipment_type'), ('station_profile', 'equipment_type_order'))


class MaintenanceReportEquipment(BaseModel):
    class EquipmentClassification(models.TextChoices):
        FULLY_FUNCTIONAL = 'F', gettext_lazy('Fully Functional')
        PARTIALLY_FUNCTIONAL = 'P', gettext_lazy('Partially Functional')
        NOT_FUNCTIONAL = 'N', gettext_lazy('Not Functional')

    class EquipmentOrder(models.TextChoices):
        PRIMARY_EQUIPMENT = 'P', gettext_lazy('Primary Equipment')
        SECONDARY_EQUIPMENT = 'S', gettext_lazy('Secondary Equipment')
    
    maintenance_report = models.ForeignKey(MaintenanceReport, on_delete=models.CASCADE)
    equipment_type = models.ForeignKey(EquipmentType, on_delete=models.DO_NOTHING)
    equipment_order = models.CharField(max_length=1, choices=EquipmentOrder.choices, default=EquipmentOrder.PRIMARY_EQUIPMENT)
    old_equipment = models.ForeignKey(Equipment, on_delete=models.PROTECT, related_name='old_equipment', null=True)
    new_equipment = models.ForeignKey(Equipment, on_delete=models.PROTECT, related_name='new_equipment', null=True)
    condition = RichTextField()
    classification = models.CharField(max_length=1, choices=EquipmentClassification.choices, default=EquipmentClassification.FULLY_FUNCTIONAL, null=True)

    class Meta:
        unique_together = (('maintenance_report', 'new_equipment'), ('maintenance_report', 'equipment_type', 'equipment_order'))


class WMOCodeValue(BaseModel):
    code_table = models.ForeignKey(CodeTable, on_delete=models.DO_NOTHING)
    value = models.CharField(max_length=8)
    description = models.CharField(max_length=512, blank=True, null=True)

    class Meta:
        unique_together = ('code_table', 'value')


class AquaCropCropType(models.IntegerChoices):
    LEAFY = 1, 'Leafy vegetable'
    ROOT_TUBER = 2, 'Root/tuber'
    FRUIT_GRAIN = 3, 'Fruit/grain'


class AquaCropPlantMethod(models.IntegerChoices):
    TRANSPLANTED = 0, 'Transplanted'
    SOWN = 1, 'Sown'


class AquaCropCalendarType(models.IntegerChoices):
    CALENDAR = 1, 'Calendar days'
    GDD = 2, 'Growing degree days'


class AquaCropGDDMethods(models.IntegerChoices):
    FAO_METHOD_1 = 1, 'FAO Method 1'
    FAO_METHOD_2 = 2, 'FAO Method 2'
    FAO_METHOD_3 = 3, 'FAO Method 3'


class Crop(BaseModel):
    name = models.CharField(
        help_text='Crop Name e.ge. "maize"',
        unique=True,
        max_length=128,
        verbose_name='Name'
    )

    name_spanish = models.CharField(
        help_text='Crop Name in Spanish e.ge. "maíz"',
        unique=True,
        max_length=128,
        verbose_name='Spanish Name'
    )    

    crop_type = models.IntegerField(
        choices=AquaCropCropType.choices,
        default=AquaCropCropType.FRUIT_GRAIN,
        help_text='Crop Type (1 = Leafy vegetable, 2 = Root/tuber, 3 = Fruit/grain)',
        verbose_name='CropType'
    )

    plant_method = models.IntegerField(
        choices=AquaCropPlantMethod.choices,
        default=AquaCropPlantMethod.SOWN,
        help_text='Planting method (0 = Transplanted, 1 =  Sown)',
        verbose_name='PlantMethod'
    )

    calendar_type = models.IntegerField(
        choices=AquaCropCalendarType.choices,
        default=AquaCropCalendarType.GDD,
        help_text='Calendar Type (1 = Calendar days, 2 = Growing degree days)',
        verbose_name='CalendarType'
    )

    switch_gdd = models.BooleanField(
        default=False,
        help_text='Convert calendar to GDD mode if inputs are given in calendar days (False = No; True = Yes)',
        verbose_name='SwitchGDD'
    )

    emergence = models.IntegerField(
        default=80,
        help_text='Growing degree/Calendar days from sowing to emergence/transplant recovery',
        verbose_name='Emergence'
    )

    emergence_cd = models.IntegerField(
        default=8,
        help_text='Calendar days from sowing to emergence/transplant recovery',
        verbose_name='Emergence'
    )    

    max_rooting = models.IntegerField(
        default=1420,
        help_text='Growing degree/Calendar days from sowing to maximum rooting',
        verbose_name='MaxRooting'
    )

    max_rooting_cd = models.IntegerField(
        default=60,
        help_text='Calendar days from sowing to maximum rooting',
        verbose_name='MaxRootingCD'
    )    

    senescence = models.IntegerField(
        default=1420,
        help_text='Growing degree/Calendar days from sowing to senescence',
        verbose_name='Senescence'
    )

    senescence_cd = models.IntegerField(
        default=105,
        help_text='Calendar days from sowing to senescence',
        verbose_name='SenescenceCD'
    )

    maturity = models.IntegerField(
        default=1670,
        help_text='Growing degree/Calendar days from sowing to maturity',
        verbose_name='Maturity'
    )

    maturity_cd = models.IntegerField(
        default=140,
        help_text='Calendar days from sowing to maturity',
        verbose_name='MaturityCD'
    )    

    hi_start = models.IntegerField(
        default=850,
        help_text='Growing degree/Calendar days from sowing to start of yield formation',
        verbose_name='HIstart'
    )

    hi_start_cd = models.IntegerField(
        default=70,
        help_text='Calendar days from sowing to start of yield formation',
        verbose_name='HIstartCD'
    )    

    flowering = models.IntegerField(
        default=190,
        help_text='Duration of flowering in growing degree/calendar days (-999 for non-fruit/grain crops)',
        verbose_name='Flowering'
    )

    flowering_cd = models.IntegerField(
        default=105,
        help_text='Duration of flowering in calendar days (-999 for non-fruit/grain crops)',
        verbose_name='FloweringCD'
    )    

    yld_form = models.IntegerField(
        default=775,
        help_text='Duration of yield formation in growing degree/calendar days',
        verbose_name='YldForm'
    )

    yld_form_cd = models.IntegerField(
        default=60,
        help_text='Duration of yield formation in calendar days',
        verbose_name='YldFormCD'
    )    

    yld_wc = models.IntegerField(
        default=60,
        verbose_name='YldWC'
    )    


    gdd_method = models.IntegerField(
        choices=AquaCropGDDMethods.choices,
        default=AquaCropGDDMethods.FAO_METHOD_2,
        help_text='Growing degree day calculation method',
        verbose_name='GDDMethod'
    )

    t_base = models.FloatField(
        default=8,
        help_text='Base temperature (degC) below which growth does not progress',
        verbose_name='Tbase'
    )

    t_upp = models.FloatField(
        default=30,
        help_text='Upper temperature (degC) above which crop development no longer increases',
        verbose_name='Tupp'
    )

    pol_heat_stress = models.BooleanField(
        default=False,
        help_text='Pollination affected by heat stress (False = No, True = Yes)',
        verbose_name='PolHeatStress'
    )

    t_max_up = models.FloatField(
        default=40,
        help_text='Maximum air temperature (degC) above which pollination begins to fail',
        verbose_name='Tmax_up'
    )
    t_max_lo = models.FloatField(
        default=45,
        help_text='Maximum air temperature (degC) at which pollination completely fails',
        verbose_name='Tmax_lo'
    )
    pol_cold_stress = models.BooleanField(
        default=False,
        help_text='Pollination affected by cold stress (False = No, True = Yes)',
        verbose_name='PolColdStress'
    )

    t_min_up = models.FloatField(
        default=10,
        help_text='Minimum air temperature (degC) below which pollination begins to fail',
        verbose_name='Tmin_up'
    )

    t_min_lo = models.FloatField(
        default=5,
        help_text='Minimum air temperature (degC) at which pollination completely fails',
        verbose_name='Tmin_lo'
    )

    tr_cold_stress = models.BooleanField(
        default=False,
        help_text='Transpiration affected by cold temperature stress (False = No, True = Yes)',
        verbose_name='TrColdStress'
    )

    gdd_up = models.FloatField(
        default=12,
        help_text='Minimum growing degree days (degC/day) required for full crop transpiration potential',
        verbose_name='GDD_up'
    )

    gdd_lo = models.FloatField(
        default=0,
        help_text='Growing degree days (degC/day) at which no crop transpiration occurs',
        verbose_name='GDD_lo'
    )

    z_min = models.FloatField(
        default=0.3,
        help_text='Minimum effective rooting depth (m)',
        verbose_name='Zmin'
    )
    z_max = models.FloatField(
        default=1.7,
        help_text='Maximum rooting depth (m)',
        verbose_name='Zmax'
    )

    fshape_r = models.FloatField(
        default=1.3,
        help_text='Shape factor describing root expansion',
        verbose_name='fshape_r'
    )

    sx_top_q = models.FloatField(
        default=0.0480,
        help_text='Maximum root water extraction at top of the root zone (m3\/ m3\/ day)',
        verbose_name='SxTopQ'
    )

    sx_bot_q = models.FloatField(
        default=0.0117,
        help_text='Maximum root water extraction at the bottom of the root zone (m3\/ m3\/ day)',
        verbose_name='SxBotQ'
    )

    seed_size = models.FloatField(
        default=6.5,
        help_text='Soil surface area (cm2) covered by an individual seedling at 90% emergence',
        verbose_name='SeedSize'
    )

    plant_pop = models.IntegerField(
        default=75_000,
        help_text='Number of plants per hectare',
        verbose_name='PlantPop'
    )

    ccx = models.FloatField(
        default=0.96,
        help_text='Maximum canopy cover (fraction of soil cover)',
        verbose_name='CCx'
    )

    cdc = models.FloatField(
        default=0.01,
        help_text='Canopy decline coefficient (fraction per GDD/calendar day)',
        verbose_name='CDC'
    )

    cdc_cd = models.FloatField(
        default=0.08,
        help_text='Canopy decline coefficient (fraction per calendar day)',
        verbose_name='CDC_CD'
    )    

    cgc = models.FloatField(
        default=0.0125,
        help_text='Canopy growth coefficient (fraction per GDD)',
        verbose_name='CGC'
    )

    cgc_cd = models.FloatField(
        default=0.0120,
        help_text='Canopy growth coefficient (fraction per calendar day)',
        verbose_name='CGC_CD'
    )    

    kcb = models.FloatField(
        default=1.05,
        help_text='Crop coefficient when canopy growth is complete but prior to senescence',
        verbose_name='Kcb'
    )

    fage = models.FloatField(
        default=0.3,
        help_text='Decline of crop coefficient due to ageing (%/day)',
        verbose_name='fage'
    )

    wp = models.FloatField(
        default=33.7,
        help_text='Water productivity normalized for ET0 and C02 (g/m2)',
        verbose_name='WP'
    )

    wpy = models.FloatField(
        default=100,
        help_text='Adjustment of water productivity in yield formation stage (% of WP)',
        verbose_name='WPy'
    )

    fsink = models.FloatField(
        default=0.5,
        help_text='Crop performance under elevated atmospheric CO2 concentration (%/100)',
        verbose_name='fsink'
    )

    hi0 = models.FloatField(
        default=0.48,
        help_text='Reference harvest index',
        verbose_name='HI0'
    )

    dhi_pre = models.FloatField(
        default=0,
        help_text='Possible increase of harvest index due to water stress before flowering (%)',
        verbose_name='dHI_pre'
    )

    a_hi = models.FloatField(
        default=7,
        help_text='Coefficient describing positive impact on harvest index of restricted vegetative growth during yield formation',
        verbose_name='a_HI'
    )

    b_hi = models.FloatField(
        default=3,
        help_text='Coefficient describing negative impact on harvest index of stomatal closure during yield formation',
        verbose_name='b_HI'
    )

    dhi0 = models.FloatField(
        default=15,
        help_text='Maximum allowable increase of harvest index above reference value',
        verbose_name='dHI0'
    )

    determinant = models.BooleanField(
        default=True,
        help_text='Crop Determinacy (False = Indeterminant, True = Determinant)',
        verbose_name='Determinant'
    )

    exc = models.FloatField(
        default=50,
        help_text='Excess of potential fruits',
        verbose_name='exc'
    )

    p_up1 = models.FloatField(
        default=0,
        help_text='Upper soil water depletion threshold for water stress effects on affect canopy expansion',
        verbose_name='p_up1'
    )

    p_up2 = models.FloatField(
        default=0,
        help_text='Upper soil water depletion threshold for water stress effects on canopy stomatal control',
        verbose_name='p_up2'
    )

    p_up3 = models.FloatField(
        default=0,
        help_text='Upper soil water depletion threshold for water stress effects on canopy senescence',
        verbose_name='p_up3'
    )

    p_up4 = models.FloatField(
        default=0,
        help_text='Upper soil water depletion threshold for water stress effects on canopy pollination',
        verbose_name='p_up4'
    )

    p_lo1 = models.FloatField(
        default=0,
        help_text='Lower soil water depletion threshold for water stress effects on canopy expansion',
        verbose_name='p_lo1'
    )

    p_lo2 = models.FloatField(
        default=0,
        help_text='Lower soil water depletion threshold for water stress effects on canopy stomatal control',
        verbose_name='p_lo2'
    )

    p_lo3 = models.FloatField(
        default=0,
        help_text='Lower soil water depletion threshold for water stress effects on canopy senescence',
        verbose_name='p_lo3'
    )

    p_lo4 = models.FloatField(
        default=0,
        help_text='Lower soil water depletion threshold for water stress effects on canopy pollination',
        verbose_name='p_lo4'
    )

    fshape_w1 = models.FloatField(
        default=1,
        help_text='Shape factor describing water stress effects on canopy expansion',
        verbose_name='fshape_w1'
    )

    fshape_w2 = models.FloatField(
        default=1,
        help_text='Shape factor describing water stress effects on stomatal control',
        verbose_name='fshape_w2'
    )

    fshape_w3 = models.FloatField(
        default=1,
        help_text='Shape factor describing water stress effects on canopy senescence',
        verbose_name='fshape_w3'
    )

    fshape_w4 = models.FloatField(
        default=1,
        help_text='Shape factor describing water stress effects on pollination',
        verbose_name='fshape_w4'
    )


    #  **The paramaters below should not be changed without expert knowledge**

    fshape_b = models.FloatField(
        default=13.8135,
        help_text='Shape factor describing the reduction in biomass production for insufficient growing degree days',
        verbose_name='fshape_b'
    )

    pct_z_min = models.FloatField(
        default=70,
        help_text='Initial percentage of minimum effective rooting depth',
        verbose_name='PctZmin'
    )

    fshape_ex = models.FloatField(
        default=-6,
        help_text='Shape factor describing the effects of water stress on root expansion',
        verbose_name='fshape_ex'
    )

    et_adj = models.BooleanField(
        default=True,
        help_text='Adjustment to water stress thresholds depending on daily ET0 (False = No, True = Yes)',
        verbose_name='ETadj'
    )

    aer = models.FloatField(
        default=5,
        help_text='Vol (%) below saturation at which stress begins to occur due to deficient aeration',
        verbose_name='Aer'
    )

    lag_aer = models.IntegerField(
        default=3,
        help_text='Number of days lag before aeration stress affects crop growth',
        verbose_name='LagAer'
    )

    beta = models.FloatField(
        default=12,
        help_text='Reduction (%) to p_lo3 when early canopy senescence is triggered',
        verbose_name='beta'
    )

    a_tr = models.FloatField(
        default=1,
        help_text='Exponent parameter for adjustment of Kcx once senescence is triggered',
        verbose_name='a_Tr'
    )

    germ_thr = models.FloatField(
        default=0.2,
        help_text='Proportion of total water storage needed for crop to germinate',
        verbose_name='GermThr'
    )

    cc_min = models.FloatField(
        default=0.05,
        help_text='Minimum canopy size below which yield formation cannot occur',
        verbose_name='CCmin'
    )

    max_flow_pct = models.FloatField(
        default=33.3,
        help_text='Proportion of total flowering time (%) at which peak flowering occurs',
        verbose_name='MaxFlowPct'
    )

    hi_ini = models.FloatField(
        default=0.01,
        help_text='Initial harvest index',
        verbose_name='HIini'
    )

    bsted = models.FloatField(
        default=0.000138,
        help_text='WP co2 adjustment parameter given by Steduto et al. 2007',
        verbose_name='bsted'
    )

    bface = models.FloatField(
        default=0.001165,
        help_text='WP co2 adjustment parameter given by FACE experiments',
        verbose_name='bface'
    )


class Soil(BaseModel):
    soil_type = models.CharField(
        help_text='Soil classification e.g. "sandy_loam"',
        unique=True,
        max_length=128,
        verbose_name='soilType'

    )

    dz1 = models.FloatField(
        default=0.1,
        help_text='Thickness of 1th soil compartment',
        verbose_name='dz1'
    )

    dz2 = models.FloatField(
        default=0.1,
        help_text='Thickness of 2th soil compartment',
        verbose_name='dz2'
    )

    dz3 = models.FloatField(
        default=0.1,
        help_text='Thickness of 3th soil compartment',
        verbose_name='dz3'
    )

    dz4 = models.FloatField(
        default=0.1,
        help_text='Thickness of 4th soil compartment',
        verbose_name='dz4'
    )

    dz5 = models.FloatField(
        default=0.1,
        help_text='Thickness of 5th soil compartment',
        verbose_name='dz5'
    )

    dz6 = models.FloatField(
        default=0.1,
        help_text='Thickness of 6th soil compartment',
        verbose_name='dz6'
    )

    dz7 = models.FloatField(
        default=0.1,
        help_text='Thickness of 7th soil compartment',
        verbose_name='dz7'
    )

    dz8 = models.FloatField(
        default=0.1,
        help_text='Thickness of 8th soil compartment',
        verbose_name='dz8 '
    )

    dz9 = models.FloatField(
        default=0.1,
        help_text='Thickness of 9th soil compartment',
        verbose_name='dz9 '
    )

    dz10 = models.FloatField(
        default=0.1,
        help_text='Thickness of 10th soil compartment',
        verbose_name='dz10'
    )

    dz11 = models.FloatField(
        default=0.1,
        help_text='Thickness of 11th soil compartment',
        verbose_name='dz11'
    )

    dz12 = models.FloatField(
        default=0.1,
        help_text='Thickness of 12th soil compartment',
        verbose_name='dz12'
    )

    calc_shp = models.BooleanField(
        default=False,
        help_text='Calculate soil hydraulic properties (False = No, True = Yes)',
        verbose_name='CalcSHP'
    )


    adj_rew = models.BooleanField(
        default=True,
        help_text='Adjust default value for readily evaporable water (False = No, True = Yes)',
        verbose_name='AdjREW'
    )

    rew = models.FloatField(
        default=9.0,
        help_text='Readily evaporable water (mm)',
        verbose_name='REW'
    )

    calc_cn = models.BooleanField(
        default=True,
        help_text='Calculate curve number (False = No, True = Yes)',
        verbose_name='CalcCN'
    )

    cn = models.FloatField(
        default=61.0,
        help_text='Curve Number',
        verbose_name='CN'
    )

    z_res = models.FloatField(
        default=-999.0,
        help_text=' Depth of restrictive soil layer (negative value if not present)',
        verbose_name='zRes'
    )

    # **The parameters below should not be changed without expert knowledge**

    evap_z_surf = models.FloatField(
        default=0.04,
        help_text='Thickness of soil surface skin evaporation layer (m)',
        verbose_name='EvapZsurf'
    )

    evap_z_min = models.FloatField(
        default=0.15,
        help_text='Minimum thickness of full soil surface evaporation layer (m)',
        verbose_name='EvapZmin'
    )

    evap_z_max = models.FloatField(
        default=0.30,
        help_text='Maximum thickness of full soil surface evaporation layer (m)',
        verbose_name='EvapZmax'
    )

    kex = models.FloatField(
        default=1.1,
        help_text='Maximum soil evaporation coefficient',
        verbose_name='Kex'
    )

    fevap = models.FloatField(
        default=4,
        help_text='Shape factor describing reduction in soil evaporation in stage 2.',
        verbose_name='fevap'
    )
    f_wrel_exp = models.FloatField(
        default=0.4,
        help_text='Proportional value of Wrel at which soil evaporation layer expands',
        verbose_name='fWrelExp'
    )

    fwcc = models.FloatField(
        default=50,
        help_text='Maximum coefficient for soil evaporation reduction due to sheltering effect of withered canopy',
        verbose_name='fwcc'
    )

    z_cn = models.FloatField(
        default=0.3,
        help_text='Thickness of soil surface (m) used to calculate water content to adjust curve number',
        verbose_name='zCN'
    )

    z_germ = models.FloatField(
        default=0.3,
        help_text='Thickness of soil surface (m) used to calculate water content for germination',
        verbose_name='zGerm'
    )

    adj_cn = models.BooleanField(
        default=True,
        help_text='Adjust curve number for antecedent moisture content (False = No, True = Yes)',
        verbose_name='AdjCN'
    )

    fshape_cr = models.FloatField(
        default=16,
        help_text='Capillary rise shape factor',
        verbose_name='fshape_cr'
    )

    z_top = models.FloatField(
        default=0.1,
        help_text='Thickness of soil surface layer for water stress comparisons (m)',
        verbose_name='zTop'
    )    


class WxPermissionCategory(BaseModel):
    """
    A bucket for permission pages (used for UI grouping).
    Examples: Stations, Data Capture, Quality Control, WIS2, Maintenance, Admin.
    """
    name = models.CharField(max_length=64, unique=True)
    description = models.CharField(max_length=256, blank=True, default="")
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ("sort_order", "name")

    def __str__(self):
        return self.name
    

# permission pages, out lines the page which require permissioning enforced
class WxPermissionPages(BaseModel):
    """
    A single "page" in the system that can have read/write/delete access.
    Identified by url_name (the Django urlpattern 'name=...').
    """
    category = models.ForeignKey(
        WxPermissionCategory,
        on_delete=models.PROTECT,   # PROTECT prevents deleting a category used by pages
        related_name="pages",
    )

    name = models.CharField(max_length=256, unique=True)
    url_name = models.CharField(max_length=256, unique=True)
    description = models.CharField(max_length=256)

    class Meta:
        ordering = ("category__sort_order", "category__name", "name")

    def __str__(self):
        return self.name
    

# links groups to permission pages
class WxGroupPageAccess(BaseModel):
    group = models.ForeignKey(Group, on_delete=models.CASCADE)
    page = models.ForeignKey(WxPermissionPages, on_delete=models.CASCADE)

    can_read = models.BooleanField(default=False)
    can_write = models.BooleanField(default=False)
    can_delete = models.BooleanField(default=False)

    def clean(self):
        # If write/delete is granted, read must also be granted
        if (self.can_write or self.can_delete) and not self.can_read:
            raise ValidationError("can_read must be True if can_write or can_delete is True.")

        # Don't allow a row that grants nothing
        if not (self.can_read or self.can_write or self.can_delete):
            raise ValidationError("At least one permission must be True (read/write/delete).")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["group", "page"], name="unique_group_page"),

            # If can_write is True -> can_read must be True
            dj_models.CheckConstraint(
                check=Q(can_write=False) | Q(can_read=True),
                name="wx_write_requires_read"
            ),

            # If can_delete is True -> can_read must be True
            dj_models.CheckConstraint(
                check=Q(can_delete=False) | Q(can_read=True),
                name="wx_delete_requires_read"
            ),

            # At least one of the permissions must be True
            dj_models.CheckConstraint(
                check=Q(can_read=True) | Q(can_write=True) | Q(can_delete=True),
                name="wx_at_least_one_permission"
            ),
        ]


class StagedRawData(BaseModel):
    station_data_file = models.ForeignKey(
        StationDataFile,
        on_delete=models.CASCADE,
    )
    datetime = TimescaleDateTimeField(interval="1 day")
    measured = models.FloatField()
    seconds = models.IntegerField(default=0)
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)

    objects = models.Manager()
    timescale = TimescaleManager()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=[
                    "station_data_file",
                    "datetime",
                    "station",
                    "variable",
                ],
                name="unique_stagedrawdata_file_datetime_station_variable",
            ),
        ]
        indexes = [
            models.Index(fields=["station_data_file", "station", "variable"]),
            models.Index(fields=["station", "variable", "datetime"]),
        ]


class StagedRawDataTask(BaseModel):
    station_data_file = models.ForeignKey(
        StationDataFile,
        on_delete=models.CASCADE,
    )
    station = models.ForeignKey(Station, on_delete=models.DO_NOTHING)
    variable = models.ForeignKey(Variable, on_delete=models.DO_NOTHING)
    start_datetime = models.DateTimeField()
    end_datetime = models.DateTimeField()
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    error = models.TextField(null=True, blank=True)

    class Meta:
        unique_together = (
            "station_data_file",
            "station",
            "variable",
            "start_datetime",
            "end_datetime",
        )
        indexes = [
            models.Index(fields=["started_at", "finished_at"]),
            models.Index(fields=["station_data_file", "station", "variable"]),
            models.Index(fields=["station", "variable", "start_datetime", "end_datetime"]),
        ]


class CaptureForm(BaseModel):
    """Global layout. A configuration revision never versions observations."""
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=100, unique=True, editable=False)
    description = models.TextField(blank=True)
    form_type = models.CharField(max_length=8, choices=[
        ('intraday', 'Intraday'), ('daily', 'Daily')
    ])
    schedule_type = models.CharField(max_length=8, blank=True, choices=[
        ('full_day', 'Full day'), ('range', 'Time range')
    ])
    interval_seconds = models.PositiveIntegerField()
    start_time = models.TimeField(null=True, blank=True)
    end_time = models.TimeField(null=True, blank=True)
    is_system = models.BooleanField(default=False, editable=False)
    is_active = models.BooleanField(default=True)
    revision = models.PositiveIntegerField(default=1, editable=False)

    class Meta:
        constraints = [
            models.CheckConstraint(check=models.Q(revision__gte=1), name='capture_revision_positive'),
            models.CheckConstraint(
                check=(
                    models.Q(form_type='daily', schedule_type='', interval_seconds=86400,
                             start_time__isnull=True, end_time__isnull=True)
                    | (models.Q(form_type='intraday', interval_seconds__gte=60,
                                interval_seconds__lt=86400)
                       & (models.Q(schedule_type='full_day', start_time__isnull=True,
                                   end_time__isnull=True)
                          | models.Q(schedule_type='range', start_time__isnull=False,
                                     end_time__isnull=False, end_time__gt=models.F('start_time'))))
                ), name='capture_schedule_shape'),
            models.CheckConstraint(
                check=(models.Q(is_system=False) |
                       models.Q(is_active=True, slug='synop', form_type='intraday',
                                interval_seconds=3600, schedule_type='full_day') |
                       models.Q(is_active=True, slug='monthly', form_type='daily')),
                name='capture_builtin_schedule'),
        ]

    def clean(self):
        from .capture_schedule import observation_times
        observation_times(self)

    def __str__(self):
        return self.name


class CaptureFormVariable(BaseModel):
    form = models.ForeignKey(CaptureForm, related_name='columns', on_delete=models.CASCADE)
    variable = models.ForeignKey(Variable, on_delete=models.PROTECT)
    order = models.PositiveIntegerField()
    custom_heading = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ['order']
        constraints = [
            models.UniqueConstraint(fields=['form', 'variable'], name='unique_capture_form_variable'),
            models.UniqueConstraint(fields=['form', 'order'], name='unique_capture_form_order'),
            models.CheckConstraint(check=models.Q(order__gte=1), name='capture_order_positive'),
        ]


class LRGSConfiguration(models.Model):
    """One global LRGS connection record; settings.py remains the bootstrap fallback.

    The primary key and database constraint enforce the singleton even if an
    administrator bypasses the management page. Credentials are stored as-is,
    matching SURFACE's current FTP policy; never serialize or log the password.
    """

    id = dj_models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    server_host = dj_models.CharField(max_length=255)
    server_port = dj_models.PositiveIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(65535)]
    )
    max_interval_hours = dj_models.PositiveIntegerField(
        validators=[MinValueValidator(3), MaxValueValidator(8760)],
        help_text="Automatic retrieval lookback cap in HOURS (not the server retention period).",
    )
    username = dj_models.CharField(max_length=128)
    password = dj_models.CharField(max_length=256)
    updated_at = dj_models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "LRGS configuration"
        constraints = [
            dj_models.CheckConstraint(check=Q(id=1), name="wx_lrgs_config_singleton_pk")
        ]

    def save(self, *args, **kwargs):
        # Keep the single-row invariant even when called outside the API.
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return "Global LRGS configuration"


class LRGSIngestionRun(models.Model):
    """Audit a scheduled or manual retrieval without changing NoaaDcp.last_datetime.

    Exactly one queued/running manual pull per DCP can exist at a time; scheduled
    pulls also use the same PostgreSQL advisory lock while executing.
    """

    MODES = (("scheduled", "Scheduled"), ("recent", "Pull now: recent"),
             ("historical", "Pull now: historical"))
    STATUSES = (("queued", "Queued"), ("running", "Running"),
                ("success", "Succeeded"), ("partial", "Partially succeeded"),
                ("failed", "Failed"), ("skipped", "Skipped"))

    noaa_dcp = dj_models.ForeignKey("wx.NoaaDcp", on_delete=dj_models.PROTECT,
                                related_name="lrgs_ingestion_runs")
    mode = dj_models.CharField(max_length=16, choices=MODES)
    status = dj_models.CharField(max_length=16, choices=STATUSES, default="queued")
    requested_by = dj_models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=dj_models.SET_NULL)
    since_utc = dj_models.DateTimeField()
    until_utc = dj_models.DateTimeField()
    messages_received = dj_models.PositiveIntegerField(default=0)
    station_deliveries = dj_models.PositiveIntegerField(default=0)
    report = dj_models.JSONField(default=dict, blank=True)
    error_message = dj_models.TextField(blank=True, default="")
    celery_task_id = dj_models.CharField(max_length=100, blank=True, default="")
    created_at = dj_models.DateTimeField(auto_now_add=True)
    started_at = dj_models.DateTimeField(null=True, blank=True)
    finished_at = dj_models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            dj_models.UniqueConstraint(
                fields=["noaa_dcp"],
                condition=Q(status__in=["queued", "running"]),
                name="wx_one_pending_lrgs_pull_per_dcp",
            )
        ]

    def __str__(self):
        return "%s (%s, %s)" % (self.noaa_dcp_id, self.mode, self.status)


class LRGSFrame(dj_models.Model):
    """Preserve exact 37-byte header + body, including same-second variants."""
    message = dj_models.ForeignKey(DcpMessages, on_delete=dj_models.CASCADE,
                                   related_name="lrgs_frames")
    digest = dj_models.CharField(max_length=64, unique=True)
    raw = dj_models.BinaryField()