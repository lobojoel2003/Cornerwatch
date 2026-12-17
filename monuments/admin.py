from django.contrib.gis import admin

from monuments.models import ImportBatch, Monument, ReferenceFeature, ReferenceLayer


@admin.register(Monument)
class MonumentAdmin(admin.GISModelAdmin):
    list_display = ("identifier", "kind", "corner_type", "condition", "last_visited", "priority")
    list_filter = ("kind", "condition", "priority")
    search_fields = ("identifier", "description", "record_reference", "corner_type")
    readonly_fields = ("import_batch", "created_at", "updated_at")


@admin.register(ReferenceLayer)
class ReferenceLayerAdmin(admin.ModelAdmin):
    list_display = ("name", "color", "visible", "sort_order")
    list_editable = ("visible", "sort_order")


@admin.register(ReferenceFeature)
class ReferenceFeatureAdmin(admin.GISModelAdmin):
    list_display = ("label", "layer")
    list_filter = ("layer",)
    search_fields = ("label",)


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = (
        "source_name",
        "kind",
        "source_format",
        "total_rows",
        "created_count",
        "updated_count",
        "skipped_count",
        "started_at",
    )
    list_filter = ("kind", "source_format")
    readonly_fields = [f.name for f in ImportBatch._meta.fields]
