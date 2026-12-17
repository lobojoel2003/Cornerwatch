from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from projects.models import CornerRecord, FieldVisit, Perpetuation, Project
from projects.services import TieInput

RECORD_EXTENSIONS = {".pdf", ".tif", ".tiff", ".png", ".jpg", ".jpeg"}
PHOTO_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}


def _limit(name: str) -> int:
    return settings.CORNERWATCH[name] * 1024 * 1024


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class ProjectForm(forms.ModelForm):
    class Meta:
        model = Project
        fields = [
            "name",
            "kind",
            "description",
            "agency",
            "fiscal_year",
            "engineer_name",
            "engineer_email",
            "contractor",
            "start_date",
            "end_date",
        ]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 3}),
            "start_date": DateInput(),
            "end_date": DateInput(),
        }

    def clean(self):
        data = super().clean()
        start, end = data.get("start_date"), data.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "The end date is before the start date.")
        return data


class RequestForm(forms.Form):
    recipient_name = forms.CharField(label="Project engineer", max_length=160, required=False)
    recipient_email = forms.EmailField(label="Send to")
    cc = forms.CharField(
        label="Cc",
        required=False,
        help_text="Comma-separated addresses, for example the inspector or contractor.",
    )
    note = forms.CharField(
        label="Note to include",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )

    def clean_cc(self) -> list[str]:
        raw = self.cleaned_data.get("cc", "")
        addresses = [a.strip() for a in raw.replace(";", ",").split(",") if a.strip()]
        for address in addresses:
            try:
                validate_email(address)
            except ValidationError as exc:
                raise ValidationError(f"'{address}' is not a valid email address.") from exc
        return addresses


class AckForm(forms.Form):
    name = forms.CharField(label="Your name", max_length=160)
    note = forms.CharField(
        label="Note for the county surveyor (optional)",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class ExcludeForm(forms.Form):
    reason = forms.CharField(
        label="Reason",
        widget=forms.Textarea(attrs={"rows": 2}),
        help_text="For example: outside the actual limits of work per plan sheet C-3.",
    )


class CornerRecordForm(forms.Form):
    document = forms.FileField(
        help_text="PDF or scanned image of the filed corner record or record of survey."
    )
    phase = forms.ChoiceField(choices=CornerRecord.Phase.choices, initial=CornerRecord.Phase.POST)
    county_number = forms.CharField(label="County filing number", max_length=64, required=False)
    filed_on = forms.DateField(required=False, widget=DateInput())
    surveyor_name = forms.CharField(max_length=160, required=False)
    license_number = forms.CharField(label="License (PLS/RCE)", max_length=40, required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    perpetuations = forms.ModelMultipleChoiceField(
        label="Monuments covered",
        queryset=Perpetuation.objects.none(),
        widget=forms.CheckboxSelectMultiple,
    )

    def __init__(self, *args, project: Project, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        queryset = (
            project.perpetuations.exclude(status=Perpetuation.Status.EXCLUDED)
            .select_related("monument")
            .order_by("monument__identifier")
        )
        self.fields["perpetuations"].queryset = queryset
        self.fields["perpetuations"].label_from_instance = lambda p: (
            f"{p.monument.identifier} - {p.get_status_display()}"
        )
        if not self.is_bound:
            self.initial["perpetuations"] = [
                p.pk
                for p in queryset
                if p.status in (Perpetuation.Status.RESET, Perpetuation.Status.REFERENCED)
            ]

    def clean_document(self):
        document = self.cleaned_data["document"]
        if Path(document.name).suffix.lower() not in RECORD_EXTENSIONS:
            raise ValidationError("Upload a PDF, TIFF, PNG or JPEG file.")
        if document.size > _limit("MAX_RECORD_MB"):
            raise ValidationError(
                f"The file is larger than {settings.CORNERWATCH['MAX_RECORD_MB']} MB."
            )
        return document


class VisitForm(forms.Form):
    """Field visit form. Ties arrive as parallel lists or a JSON array; photos as files."""

    phase = forms.ChoiceField(choices=FieldVisit.Phase.choices)
    finding = forms.ChoiceField(choices=FieldVisit.Finding.choices)
    visited_on = forms.DateField(required=False, widget=DateInput())
    surveyor_name = forms.CharField(max_length=160, required=False)
    notes = forms.CharField(required=False, widget=forms.Textarea(attrs={"rows": 2}))
    client_uuid = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, files=None, **kwargs):
        super().__init__(*args, files=files, **kwargs)
        self.ties: list[TieInput] = []
        self.photos = []

    def _tie_rows(self) -> list[dict[str, str]]:
        data = self.data
        raw_json = data.get("ties")
        if raw_json:
            try:
                rows = json.loads(raw_json)
            except json.JSONDecodeError as exc:
                raise ValidationError("Ties could not be read.") from exc
            if not isinstance(rows, list):
                raise ValidationError("Ties could not be read.")
            return [r for r in rows if isinstance(r, dict)]
        refs = data.getlist("tie_reference") if hasattr(data, "getlist") else []
        dirs = data.getlist("tie_direction") if hasattr(data, "getlist") else []
        dists = data.getlist("tie_distance") if hasattr(data, "getlist") else []
        rows = []
        for index, reference in enumerate(refs):
            rows.append(
                {
                    "reference": reference,
                    "direction": dirs[index] if index < len(dirs) else "",
                    "distance_ft": dists[index] if index < len(dists) else "",
                }
            )
        return rows

    def clean(self):
        cleaned = super().clean()
        ties = []
        for number, row in enumerate(self._tie_rows(), start=1):
            reference = str(row.get("reference", "")).strip()
            distance = str(row.get("distance_ft", "")).strip()
            direction = str(row.get("direction", "")).strip()
            if not reference and not distance and not direction:
                continue
            if not reference or not distance:
                raise ValidationError(f"Tie {number} needs a reference mark and a distance.")
            try:
                value = Decimal(distance.replace("'", "").replace("ft", "").strip())
            except InvalidOperation as exc:
                raise ValidationError(f"Tie {number}: '{distance}' is not a distance.") from exc
            if value <= 0 or value >= Decimal("100000"):
                raise ValidationError(f"Tie {number}: distance must be a positive number of feet.")
            ties.append(
                TieInput(
                    reference=reference,
                    direction=direction,
                    distance_ft=value.quantize(Decimal("0.001")),
                    notes=str(row.get("notes", "")),
                )
            )
        self.ties = ties
        photos = self.files.getlist("photos") if self.files else []
        for photo in photos:
            if Path(photo.name or "").suffix.lower() not in PHOTO_EXTENSIONS:
                raise ValidationError(f"{photo.name} is not a supported photo type.")
            if photo.size > _limit("MAX_PHOTO_MB"):
                raise ValidationError(f"{photo.name} is too large.")
        self.photos = photos
        return cleaned
