from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from .models import InstallType
from .backups import ftp_path
from cryptography.fernet import Fernet
import re

from . import countries

class SurfaceConfigurationForm(forms.Form):
    def __init__(self, *args, **kwargs):
        super(SurfaceConfigurationForm, self).__init__(*args, **kwargs)
        
        self.profiles = countries.profiles()
        self.fields["selected_country"].choices = [("", "Choose a country or territory")] + [
            (code, item["name"]) for code, item in self.profiles.items()
        ]
        self.demo = self.is_bound and self.data.get("with_data") == "demo"
        if self.demo:
            # Do not trust hidden map, country or publishing settings from a previous selection.
            self.fields["selected_country"].choices = [(countries.DEMO, "Demo")]
            self.fields["wis2box_topic_hierarchy"].required = False
            try:
                self.demo_defaults = countries.demo_fields()
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                self.demo_defaults = {}
            for key, value in self.demo_defaults.items():
                self.fields[key].disabled = True
                self.initial[key] = value
        if self.is_bound and self.data.get("with_data") == "yes" and not self.data.get("new_admin"):
            for key in ("admin", "admin_password", "confirm_admin_password", "admin_email"):
                self.fields[key].required = False
                self.fields[key].disabled = True
        install_type = InstallType.objects.last()
        
        if install_type and install_type.install_type == 'remote':
            self.fields['host'] = forms.CharField(
                label="Remote Host for SURFACE install:", 
                required=True, 
                widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '(e.g. username@xxx.xxx.xxx.xxx)'})
            )
            self.fields['surface_repo_path'] = forms.CharField(
                label="Path on remote machine to clone SURFACE repository:", 
                required=True, 
                widget=forms.TextInput(attrs={'class': 'form-control',})
            )
            self.fields['remote_connect_password'] = forms.CharField(
                label="Password to connect to the remote machine:", 
                required=True, 
                widget=forms.PasswordInput(attrs={'class': 'form-control',})
            )
            self.fields['root_password'] = forms.CharField(
                label="Root password on the remote machine:", 
                required=True, 
                widget=forms.PasswordInput(attrs={'class': 'form-control',})
            )
        elif install_type and install_type.install_type == 'local':
            self.fields['surface_repo_path'] = forms.CharField(
                label="Path to clone SURFACE repository:", 
                required=True, 
                widget=forms.TextInput(attrs={'class': 'form-control',})
            )

    def clean(self):
        cleaned_data = super().clean()

        password = cleaned_data.get("admin_password")
        confirm_password = cleaned_data.get("confirm_admin_password")

        if password and (not password.strip() or "\n" in password or "\r" in password):
            raise ValidationError("Enter an administrator password that contains more than whitespace and no line breaks.")
        # Compare the actual values, including intentional spaces.
        if password and confirm_password and password != confirm_password:
            raise ValidationError(_("Admin passwords do not match!"), code="invalid")

        if self.demo and not self.demo_defaults:
            raise ValidationError("Check the packaged demo.json profile.")
        if self.demo and any(cleaned_data.get(k) for k in self.fields
                             if k.startswith("dump_ftp_") or k in ("data_path", "new_admin")):
            raise ValidationError("Demo cannot restore a backup.")
        if cleaned_data.get("with_data") == "yes":
            if cleaned_data.get("dump_ftp_host"):
                if cleaned_data.get("data_path") or not all(cleaned_data.get("dump_ftp_"+k)
                        for k in ("username", "password", "port", "dump_path")):
                    raise ValidationError("Choose only FTP and complete all connection fields.")
                try:
                    ftp_path(cleaned_data["dump_ftp_dump_path"])
                except ValueError:
                    raise ValidationError("Choose a valid FTP file path.")
            elif not cleaned_data.get("data_path"):
                raise ValidationError("Select a database backup or configure FTP.")
            if not cleaned_data.get("new_admin"):
                for key in ("admin", "admin_password", "confirm_admin_password", "admin_email"):
                    cleaned_data[key] = ""
        try:
            Fernet(cleaned_data.get("surface_encryption_key", "").encode("ascii"))
        except (ValueError, TypeError):
            raise ValidationError("Provide a valid SURFACE encryption key. Use the original for a restore.")
        for key in ("surface_secret_key", "surface_database_password"):
            if not re.fullmatch(r"[!-~]+", cleaned_data.get(key,"")) or any(
                    c in cleaned_data[key] for c in "$'\"\\"):
                raise ValidationError("Check the database password and secret key. Unsupported environment syntax.")
        code = cleaned_data.get("selected_country")
        if code:
            try:
                countries.package(code)
            except (ValueError, OSError, AttributeError):
                raise ValidationError("Country assets are incomplete. Check the branding, spatial files and fixtures for " + code)
            # Enforce profile boundaries and timezone even for a forged POST.
            # The WIS2 topic is a suggested default, editable by the operator.
            regional = self.demo_defaults.copy() if self.demo else countries.regional(self.profiles[code])
            regional.pop("wis2box_topic_hierarchy")
            cleaned_data.update(regional)
            for field, limit in (("map_latitude", 90), ("map_longitude", 180)):
                try:
                    coordinate = float(cleaned_data.get(field, ""))
                    if not -limit <= coordinate <= limit:
                        raise ValueError
                except ValueError:
                    self.add_error(field, "Enter a valid map coordinate.")
        return cleaned_data

    docker_access = forms.BooleanField(required=False)
    django_debug = forms.BooleanField(required=False)
    new_admin = forms.BooleanField(required=False)

    # SURFACE port
    surface_port = forms.IntegerField(
        label="SURFACE Port:", 
        initial=8080,
        required=True, 
        widget=forms.NumberInput(attrs={'class': 'form-control form-quarter-size'})
    )

    with_data = forms.ChoiceField(
        label="Installation type", 
        choices=[('no', 'Fresh installation'), ('yes', 'Restore a database backup'), ('demo', 'Demo installation')],
        required=True, 
        initial='no',
        widget=forms.RadioSelect(attrs={'class': 'form-check-input',})
    )
    data_path = forms.CharField(
        label="Backup dump file path on host machine:", 
        required=False, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder' : '(e.g. /path/to/backup.tar.gz)'})
    )
    admin = forms.CharField(
        label="Admin Username:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control',})
    )
    admin_email = forms.CharField(
        label="Admin Email:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control',})
    )
    admin_password = forms.CharField(
        strip=False,
        label="Admin Password:", 
        required=True, 
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password',})
    )
    confirm_admin_password = forms.CharField(
        strip=False,
        label="Confirm Admin Password:", 
        required=True, 
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'autocomplete': 'new-password',})
    )
    # New form fields
    lrgs_user = forms.CharField(
        label="LRGS User:", 
        required=False, 
        widget=forms.TextInput(attrs={'class': 'form-control',})
    )
    lrgs_password = forms.CharField(
        label="LRGS Password:", 
        required=False, 
        widget=forms.PasswordInput(attrs={'class': 'form-control',})
    )
    timezone_name = forms.CharField(
        label="Timezone Name:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    timezone_offset = forms.CharField(
        label="Timezone Offset:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    map_latitude = forms.CharField(
        label="Map Latitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    map_longitude = forms.CharField(
        label="Map Longitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    map_zoom = forms.IntegerField(min_value=0, max_value=15,
        label="Map Zoom Level:", 
        required=True, 
        widget=forms.NumberInput(attrs={'id':'zoomField','class': 'form-control disabled-field',})
    )
    spatial_analysis_initial_latitude = forms.CharField(
        label="Spatial Analysis Initial Latitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    spatial_analysis_initial_longitude = forms.CharField(
        label="Spatial Analysis Initial Longitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    spatial_analysis_final_latitude = forms.CharField(
        label="Spatial Analysis Final Latitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )
    spatial_analysis_final_longitude = forms.CharField(
        label="Spatial Analysis Final Longitude:", 
        required=True, 
        widget=forms.TextInput(attrs={'class': 'form-control disabled-field',})
    )

    # retrieve dump via ftp forms
    dump_ftp_host = forms.GenericIPAddressField(protocol="IPv4",
        label="FTP Host", 
        required=False, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder' : '(e.g. xxx.xxx.xxx.xxx)'})
    )
    dump_ftp_port = forms.IntegerField(min_value=1, max_value=65535,
        label="Port:", 
        required=False, 
        widget=forms.NumberInput(attrs={'class': 'form-control'})
    )
    dump_ftp_username = forms.CharField(
        label="Username:", 
        required=False, 
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )
    dump_ftp_password = forms.CharField(strip=False,
        label="Password:", 
        required=False, 
        widget=forms.PasswordInput(attrs={'class': 'form-control'})
    )
    dump_ftp_dump_path = forms.CharField(
        label="Dump Path on FTP:", 
        required=False, 
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder' : '(e.g. /path/to/FTP/backup.tar.gz)'})
    )

    surface_database_password = forms.CharField(
        label="Database password", strip=False, max_length=256,
        widget=forms.PasswordInput(attrs={"class":"form-control form-half-size","autocomplete":"new-password"}))
    surface_secret_key = forms.CharField(
        label="SURFACE secret key", strip=False, max_length=512,
        widget=forms.PasswordInput(attrs={"class":"form-control form-half-size","autocomplete":"new-password"}))
    surface_encryption_key = forms.CharField(
        label="Encryption key", strip=False, max_length=44,
        widget=forms.PasswordInput(attrs={"class":"form-control form-half-size","autocomplete":"new-password"}))

    # The topic hierarchy
    wis2box_topic_hierarchy = forms.CharField(
        label="Topic Hierarchy:",
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control'})
    )

    def clean_wis2box_topic_hierarchy(self):
        topic = self.cleaned_data["wis2box_topic_hierarchy"]
        # This value is written as a single unquoted production.env entry.
        if re.search(r'''[\s$'"\\#]''', topic):
            raise ValidationError("Enter a WIS2 topic without spaces or environment syntax.")
        return topic

    selected_country = forms.ChoiceField(
        label="Country or territory",
        choices=(),
        widget=forms.Select(attrs={"class":"form-control"}),
    )
