from django.contrib.gis import admin

from projects.models import (
    CornerRecord,
    Event,
    FieldPhoto,
    FieldVisit,
    Perpetuation,
    PerpetuationRequest,
    Project,
    Tie,
)


class PerpetuationInline(admin.TabularInline):
    model = Perpetuation
    extra = 0
    fields = ("monument", "status", "distance_ft", "in_zone", "excluded_reason")
    readonly_fields = ("monument", "distance_ft", "in_zone")
    can_delete = False


@admin.register(Project)
class ProjectAdmin(admin.GISModelAdmin):
    list_display = ("number", "name", "kind", "start_date", "stage", "engineer_name")
    list_filter = ("stage", "kind", "fiscal_year")
    search_fields = ("number", "name", "engineer_name", "contractor")
    readonly_fields = (
        "stage",
        "closed_at",
        "closed_by",
        "import_batch",
        "created_at",
        "updated_at",
    )
    inlines = [PerpetuationInline]


class TieInline(admin.TabularInline):
    model = Tie
    extra = 0


class PhotoInline(admin.TabularInline):
    model = FieldPhoto
    extra = 0
    fields = ("image", "caption")


@admin.register(FieldVisit)
class FieldVisitAdmin(admin.ModelAdmin):
    list_display = ("perpetuation", "phase", "finding", "visited_on", "surveyor_name")
    list_filter = ("phase", "finding")
    inlines = [TieInline, PhotoInline]
    raw_id_fields = ("perpetuation",)


@admin.register(CornerRecord)
class CornerRecordAdmin(admin.ModelAdmin):
    list_display = ("__str__", "project", "phase", "filed_on", "surveyor_name", "uploaded_at")
    list_filter = ("phase",)
    search_fields = ("county_number", "original_filename", "project__number")
    filter_horizontal = ("perpetuations",)


@admin.register(PerpetuationRequest)
class PerpetuationRequestAdmin(admin.ModelAdmin):
    list_display = ("project", "kind", "recipient_email", "sent_at", "acknowledged_at")
    list_filter = ("kind",)
    readonly_fields = ("body_text",)


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "kind", "project", "message", "actor")
    list_filter = ("kind",)
    search_fields = ("message",)
