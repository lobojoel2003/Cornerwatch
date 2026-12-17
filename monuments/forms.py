from __future__ import annotations

import re
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError

from monuments.models import ImportBatch

IMPORT_EXTENSIONS = {".zip", ".geojson", ".json", ".csv"}


class ImportForm(forms.Form):
    kind = forms.ChoiceField(
        label="What are you importing?",
        choices=ImportBatch.Kind.choices,
        widget=forms.RadioSelect,
        initial=ImportBatch.Kind.PROJECTS,
    )
    file = forms.FileField(help_text="Zipped shapefile, GeoJSON or CSV.")
    srid = forms.IntegerField(
        label="Coordinate system (EPSG)",
        required=False,
        min_value=1024,
        max_value=999999,
        help_text=(
            "Only needed when the file does not say, e.g. 2227 for NAD83 California zone 3 "
            "(US feet). GeoJSON and longitude/latitude CSV files are read as WGS 84."
        ),
    )
    mapping = forms.CharField(
        label="Column mapping",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "identifier=PT_NUM\nkind=MON_TYPE"}),
        help_text="One field=COLUMN pair per line, for columns that are not recognised.",
    )
    fiscal_year = forms.CharField(
        label="Fiscal year", max_length=20, required=False, help_text="e.g. FY 2026-27"
    )
    layer_name = forms.CharField(
        label="Layer name", max_length=120, required=False, help_text="e.g. Street centerlines"
    )
    color = forms.CharField(label="Layer colour", max_length=7, required=False, initial="#8a97a3")

    def clean_file(self):
        upload = self.cleaned_data["file"]
        suffix = Path(upload.name).suffix.lower()
        if suffix not in IMPORT_EXTENSIONS:
            raise ValidationError("Upload a .zip shapefile, .geojson or .csv file.")
        limit = settings.CORNERWATCH["MAX_IMPORT_MB"]
        if upload.size > limit * 1024 * 1024:
            raise ValidationError(f"The file is larger than {limit} MB.")
        return upload

    def clean_color(self):
        color = self.cleaned_data.get("color", "").strip()
        if color and not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            raise ValidationError("Use a hex colour such as #8a97a3.")
        return color

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("kind") == ImportBatch.Kind.REFERENCE and not cleaned.get("layer_name"):
            self.add_error("layer_name", "Name the reference layer.")
        return cleaned
