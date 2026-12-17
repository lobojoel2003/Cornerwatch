"""Capital projects, the monuments inside them and the work that protects each one.

Lifecycle of a monument inside a project (``Perpetuation.status``)::

    identified -> requested -> referenced -> reset -> filed
         \\________________ excluded (with a reason) ___________/

A project can be closed only when every monument in it is ``filed`` (a
post-construction corner record is uploaded) or ``excluded``.
"""

from __future__ import annotations

import uuid
from datetime import date

from django.conf import settings
from django.contrib.gis.db import models
from django.urls import reverse
from django.utils import timezone

from monuments.models import ImportBatch, Monument


def cw_setting(name: str):
    return settings.CORNERWATCH[name]


class Project(models.Model):
    class Kind(models.TextChoices):
        PAVING = "paving", "Paving and resurfacing"
        SEAL = "seal", "Slurry or chip seal"
        RECONSTRUCTION = "reconstruction", "Street reconstruction"
        UTILITY = "utility", "Utility work"
        CONCRETE = "concrete", "Curb, gutter and sidewalk"
        OTHER = "other", "Other"

    class Stage(models.TextChoices):
        CLEAR = "clear", "No monuments in work zone"
        IDENTIFIED = "identified", "Request needed"
        REQUESTED = "requested", "Awaiting references"
        REFERENCED = "referenced", "Referenced"
        POST = "post", "Awaiting reset and records"
        READY = "ready", "Ready to close"
        CLOSED = "closed", "Closed"

    class Urgency(models.TextChoices):
        OVERDUE = "overdue", "Overdue"
        CRITICAL = "critical", "Starts soon"
        WARNING = "warning", "Upcoming"
        SCHEDULED = "scheduled", "Scheduled"
        UNSCHEDULED = "unscheduled", "No start date"
        REFERENCED = "referenced", "Referenced"
        CONSTRUCTION = "construction", "Under construction"
        READY = "ready", "Ready to close"
        CLEAR = "clear", "Clear"
        CLOSED = "closed", "Closed"

    number = models.CharField(
        max_length=64, unique=True, help_text="Capital project or contract number."
    )
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.PAVING)
    description = models.TextField(blank=True)
    agency = models.CharField(max_length=160, blank=True)
    fiscal_year = models.CharField(max_length=20, blank=True)
    engineer_name = models.CharField("project engineer", max_length=160, blank=True)
    engineer_email = models.EmailField("project engineer email", blank=True)
    contractor = models.CharField(max_length=160, blank=True)
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    geom = models.MultiPolygonField(srid=4326, help_text="Work zone.")
    source_geom = models.GeometryField(
        srid=4326, null=True, blank=True, help_text="Geometry as imported, before buffering."
    )
    stage = models.CharField(max_length=20, choices=Stage.choices, default=Stage.CLEAR)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="closed_projects",
    )
    attributes = models.JSONField(default=dict, blank=True)
    import_batch = models.ForeignKey(
        ImportBatch, null=True, blank=True, on_delete=models.SET_NULL, related_name="projects"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = [models.F("start_date").asc(nulls_last=True), "number"]
        permissions = [
            ("send_request", "Can send perpetuation requests"),
            ("close_project", "Can close and reopen projects"),
            ("exclude_monument", "Can exclude monuments from a project"),
        ]

    def __str__(self) -> str:
        return f"{self.number} {self.name}"

    def get_absolute_url(self) -> str:
        return reverse("project-detail", args=[self.pk])

    @property
    def is_closed(self) -> bool:
        return self.closed_at is not None

    def days_to_start(self, today: date | None = None) -> int | None:
        if not self.start_date:
            return None
        today = today or timezone.localdate()
        return (self.start_date - today).days

    def urgency(self, today: date | None = None) -> str:
        """Colour band for maps and lists; depends on stage and today's date."""
        U, S = self.Urgency, self.Stage
        if self.stage == S.CLOSED:
            return U.CLOSED
        if self.stage == S.CLEAR:
            return U.CLEAR
        if self.stage == S.READY:
            return U.READY
        days = self.days_to_start(today)
        references_done = self.stage in (S.REFERENCED, S.POST)
        if references_done:
            return U.CONSTRUCTION if days is not None and days <= 0 else U.REFERENCED
        if days is None:
            return U.UNSCHEDULED
        if days <= 0:
            return U.OVERDUE
        if days <= cw_setting("CRITICAL_DAYS"):
            return U.CRITICAL
        if days <= cw_setting("WARNING_DAYS"):
            return U.WARNING
        return U.SCHEDULED

    def get_urgency_display(self, today: date | None = None) -> str:
        return self.Urgency(self.urgency(today)).label

    def countdown_label(self, today: date | None = None) -> str:
        days = self.days_to_start(today)
        if days is None:
            return "No start date"
        if days == 0:
            return "Starts today"
        if days > 0:
            return f"Starts in {days} day{'s' if days != 1 else ''}"
        return f"Started {-days} day{'s' if days != -1 else ''} ago"


class Perpetuation(models.Model):
    """A monument inside a project's work zone, followed until its corner record is filed."""

    class Status(models.TextChoices):
        IDENTIFIED = "identified", "Identified"
        REQUESTED = "requested", "Requested"
        REFERENCED = "referenced", "Referenced"
        RESET = "reset", "Reset"
        FILED = "filed", "Record filed"
        EXCLUDED = "excluded", "Excluded"

    OPEN_STATUSES = (Status.IDENTIFIED, Status.REQUESTED, Status.REFERENCED, Status.RESET)
    DONE_STATUSES = (Status.FILED, Status.EXCLUDED)

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="perpetuations")
    monument = models.ForeignKey(Monument, on_delete=models.CASCADE, related_name="perpetuations")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IDENTIFIED)
    distance_ft = models.FloatField(
        default=0, help_text="Distance from the monument to the work zone; 0 means inside."
    )
    in_zone = models.BooleanField(
        default=True,
        help_text="False when a later edit to the work zone no longer covers this monument.",
    )
    excluded_reason = models.TextField(blank=True)
    referenced_at = models.DateTimeField(null=True, blank=True)
    reset_at = models.DateTimeField(null=True, blank=True)
    filed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["monument__identifier"]
        constraints = [
            models.UniqueConstraint(fields=["project", "monument"], name="unique_project_monument")
        ]

    def __str__(self) -> str:
        return f"{self.monument} in {self.project.number}"

    @property
    def is_open(self) -> bool:
        return self.status in self.OPEN_STATUSES

    @property
    def step(self) -> int:
        """Position in the lifecycle, for progress indicators (0-4)."""
        order = [
            self.Status.IDENTIFIED,
            self.Status.REQUESTED,
            self.Status.REFERENCED,
            self.Status.RESET,
            self.Status.FILED,
        ]
        return order.index(self.status) if self.status in order else 4

    def suggested_phase(self) -> str:
        if self.status in (self.Status.REFERENCED, self.Status.RESET, self.Status.FILED):
            return FieldVisit.Phase.POST
        return FieldVisit.Phase.PRE


class PerpetuationRequest(models.Model):
    """Notice sent to the project engineer asking for monuments to be referenced and reset."""

    class Kind(models.TextChoices):
        INITIAL = "initial", "Perpetuation request"
        REMINDER = "reminder", "Reminder"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="requests")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.INITIAL)
    recipient_name = models.CharField(max_length=160, blank=True)
    recipient_email = models.EmailField()
    cc = models.CharField(max_length=500, blank=True)
    subject = models.CharField(max_length=255)
    body_text = models.TextField()
    monument_count = models.PositiveIntegerField(default=0)
    sent_at = models.DateTimeField(default=timezone.now)
    sent_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    acknowledged_by = models.CharField(max_length=160, blank=True)
    acknowledgment_note = models.TextField(blank=True)

    class Meta:
        ordering = ["-sent_at"]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} for {self.project.number} to {self.recipient_email}"


class FieldVisit(models.Model):
    class Phase(models.TextChoices):
        PRE = "pre", "Pre-construction (reference)"
        POST = "post", "Post-construction (reset)"

    class Finding(models.TextChoices):
        FOUND = "found", "Found in place"
        DISTURBED = "disturbed", "Found disturbed"
        NOT_FOUND = "not_found", "Not found"
        RESET = "reset", "Reset in new surface"
        WITNESS = "witness", "Witness monument set"

    perpetuation = models.ForeignKey(Perpetuation, on_delete=models.CASCADE, related_name="visits")
    phase = models.CharField(max_length=10, choices=Phase.choices)
    finding = models.CharField(max_length=20, choices=Finding.choices)
    visited_on = models.DateField(default=timezone.localdate)
    surveyor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    surveyor_name = models.CharField(
        max_length=160, blank=True, help_text="Name and license, e.g. J. Ruiz, PLS 9876."
    )
    notes = models.TextField(blank=True)
    client_uuid = models.UUIDField(
        null=True,
        blank=True,
        unique=True,
        help_text="Set by the offline field form so a retried upload is stored once.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-visited_on", "-created_at"]
        permissions = [("record_fieldwork", "Can record field visits, ties and photos")]

    def __str__(self) -> str:
        return f"{self.get_phase_display()} visit to {self.perpetuation.monument}"


class Tie(models.Model):
    """A measurement from the monument to a reference mark that survives construction."""

    visit = models.ForeignKey(FieldVisit, on_delete=models.CASCADE, related_name="ties")
    reference = models.CharField(
        max_length=200, help_text="The reference mark, e.g. lead and tack in top of curb."
    )
    direction = models.CharField(
        max_length=64, blank=True, help_text="Bearing or direction, e.g. N 45°12' E."
    )
    distance_ft = models.DecimalField(max_digits=9, decimal_places=3)
    notes = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self) -> str:
        return f"{self.distance_ft} ft {self.direction} to {self.reference}".replace("  ", " ")


def photo_path(instance: FieldPhoto, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    return f"photos/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.{ext}"


def thumb_path(instance: FieldPhoto, filename: str) -> str:
    return f"photos/thumbs/{timezone.now():%Y/%m}/{uuid.uuid4().hex}.jpg"


class FieldPhoto(models.Model):
    visit = models.ForeignKey(FieldVisit, on_delete=models.CASCADE, related_name="photos")
    image = models.ImageField(upload_to=photo_path)
    thumbnail = models.ImageField(upload_to=thumb_path, blank=True)
    caption = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return self.caption or f"Photo {self.pk}"

    @property
    def thumb_url(self) -> str:
        return (self.thumbnail or self.image).url


def record_path(instance: CornerRecord, filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "pdf"
    return f"records/{timezone.now():%Y}/{uuid.uuid4().hex}.{ext}"


class CornerRecord(models.Model):
    class Phase(models.TextChoices):
        PRE = "pre", "Pre-construction (references)"
        POST = "post", "Post-construction (reset)"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="corner_records")
    perpetuations = models.ManyToManyField(Perpetuation, related_name="corner_records")
    phase = models.CharField(max_length=10, choices=Phase.choices, default=Phase.POST)
    document = models.FileField(upload_to=record_path)
    original_filename = models.CharField(max_length=255, blank=True)
    county_number = models.CharField(
        "county filing number", max_length=64, blank=True, help_text="e.g. CR 2026-0187"
    )
    filed_on = models.DateField(null=True, blank=True)
    surveyor_name = models.CharField(max_length=160, blank=True)
    license_number = models.CharField(
        max_length=40, blank=True, help_text="PLS or RCE number of the responsible licensee."
    )
    notes = models.TextField(blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self) -> str:
        return self.county_number or self.original_filename or f"Corner record {self.pk}"


class Event(models.Model):
    """Audit trail shown as a timeline on project and monument pages."""

    class Kind(models.TextChoices):
        IMPORTED = "imported", "Imported"
        MATCHED = "matched", "Matched"
        REQUEST_SENT = "request_sent", "Request sent"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        VISIT = "visit", "Field visit"
        RECORD = "record", "Corner record"
        EXCLUDED = "excluded", "Excluded"
        RESTORED = "restored", "Restored"
        CLOSED = "closed", "Closed"
        REOPENED = "reopened", "Reopened"
        ALERT = "alert", "Alert"

    project = models.ForeignKey(
        Project, null=True, blank=True, on_delete=models.CASCADE, related_name="events"
    )
    monument = models.ForeignKey(
        Monument, null=True, blank=True, on_delete=models.CASCADE, related_name="events"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    message = models.CharField(max_length=500)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return self.message
