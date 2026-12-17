"""Survey monuments, reference map layers and import history."""

from __future__ import annotations

from django.conf import settings
from django.contrib.gis.db import models
from django.urls import reverse


class ImportBatch(models.Model):
    """One run of an importer, kept so every record can be traced to its source file."""

    class Kind(models.TextChoices):
        MONUMENTS = "monuments", "Monuments"
        PROJECTS = "projects", "Projects"
        REFERENCE = "reference", "Reference layer"

    class Format(models.TextChoices):
        SHAPEFILE = "shapefile", "Shapefile"
        GEOJSON = "geojson", "GeoJSON"
        CSV = "csv", "CSV"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    source_name = models.CharField(max_length=255)
    source_format = models.CharField(max_length=20, choices=Format.choices)
    source_srid = models.PositiveIntegerField(null=True, blank=True)
    total_rows = models.PositiveIntegerField(default=0)
    created_count = models.PositiveIntegerField(default=0)
    updated_count = models.PositiveIntegerField(default=0)
    skipped_count = models.PositiveIntegerField(default=0)
    errors = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)
    imported_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        verbose_name_plural = "import batches"
        permissions = [("import_data", "Can import monuments, projects and reference layers")]

    def __str__(self) -> str:
        return f"{self.get_kind_display()} import from {self.source_name}"

    def get_absolute_url(self) -> str:
        return reverse("import-detail", args=[self.pk])

    @property
    def error_count(self) -> int:
        return len(self.errors or [])


class Monument(models.Model):
    """A physical survey monument that controls property lines or street alignments."""

    class Kind(models.TextChoices):
        BRASS_DISK = "brass_disk", "Brass or bronze disk"
        CONCRETE = "concrete", "Concrete monument"
        STREET_WELL = "street_well", "Street monument well"
        IRON_PIPE = "iron_pipe", "Iron pipe"
        REBAR = "rebar", "Rebar and cap"
        LEAD_TACK = "lead_tack", "Lead and tack"
        NAIL_TAG = "nail_tag", "Nail and tag"
        STONE = "stone", "Stone"
        OTHER = "other", "Other"

    class Condition(models.TextChoices):
        UNKNOWN = "unknown", "Not yet visited"
        GOOD = "good", "Found in place"
        DISTURBED = "disturbed", "Found disturbed"
        NOT_FOUND = "not_found", "Searched, not found"
        DESTROYED = "destroyed", "Destroyed"
        RESET = "reset", "Reset or witnessed"

    identifier = models.CharField(
        max_length=64,
        unique=True,
        help_text="The county's point or monument number, e.g. RB-0142.",
    )
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    corner_type = models.CharField(
        max_length=120,
        blank=True,
        help_text="What the monument marks, e.g. section corner or centerline intersection.",
    )
    description = models.TextField(blank=True)
    record_reference = models.CharField(
        max_length=255,
        blank=True,
        help_text="Corner records, maps or field books that describe this monument.",
    )
    geom = models.PointField(srid=4326)
    condition = models.CharField(
        max_length=20, choices=Condition.choices, default=Condition.UNKNOWN
    )
    last_visited = models.DateField(null=True, blank=True)
    priority = models.BooleanField(
        default=False,
        help_text="Control, PLSS or other corners that deserve extra care.",
    )
    notes = models.TextField(blank=True)
    attributes = models.JSONField(
        default=dict, blank=True, help_text="Unmapped columns from the source file."
    )
    import_batch = models.ForeignKey(
        ImportBatch, null=True, blank=True, on_delete=models.SET_NULL, related_name="monuments"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["identifier"]

    def __str__(self) -> str:
        return self.identifier

    def get_absolute_url(self) -> str:
        return reverse("monument-detail", args=[self.pk])

    @property
    def latitude(self) -> float:
        return self.geom.y

    @property
    def longitude(self) -> float:
        return self.geom.x

    @property
    def maps_url(self) -> str:
        return (
            f"https://www.google.com/maps/search/?api=1&query={self.geom.y:.7f},{self.geom.x:.7f}"
        )


class ReferenceLayer(models.Model):
    """Context geometry for the map, such as street centerlines or parcels."""

    name = models.CharField(max_length=120, unique=True)
    description = models.CharField(max_length=255, blank=True)
    color = models.CharField(max_length=7, default="#8a97a3")
    visible = models.BooleanField(default=True)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "name"]

    def __str__(self) -> str:
        return self.name


class ReferenceFeature(models.Model):
    layer = models.ForeignKey(ReferenceLayer, on_delete=models.CASCADE, related_name="features")
    geom = models.GeometryField(srid=4326)
    label = models.CharField(max_length=255, blank=True)
    attributes = models.JSONField(default=dict, blank=True)

    def __str__(self) -> str:
        return self.label or f"{self.layer} #{self.pk}"
