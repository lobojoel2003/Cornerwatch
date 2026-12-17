from __future__ import annotations

import tempfile
from pathlib import Path

from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core.paginator import Paginator
from django.db.models import Count, Exists, OuterRef, Prefetch, Q
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from monuments import tiles
from monuments.forms import ImportForm
from monuments.importers import (
    ImportError_,
    import_monuments,
    import_projects,
    import_reference_layer,
    parse_mapping,
)
from monuments.models import ImportBatch, Monument, ReferenceLayer
from projects.models import CornerRecord, FieldVisit, Perpetuation
from projects.services import match_open_projects


@require_GET
@login_required
def tile(request: HttpRequest, layer: str, z: int, x: int, y: int) -> HttpResponse:
    if layer not in tiles.LAYERS or not tiles.valid_tile(z, x, y):
        raise Http404("No such tile")
    data = tiles.render_tile(layer, z, x, y)
    response = HttpResponse(data, content_type="application/vnd.mapbox-vector-tile")
    response["Cache-Control"] = "private, max-age=30"
    return response


@login_required
def monument_list(request: HttpRequest) -> HttpResponse:
    open_work = Perpetuation.objects.filter(
        monument=OuterRef("pk"),
        project__closed_at__isnull=True,
        status__in=Perpetuation.OPEN_STATUSES,
    )
    monuments = Monument.objects.annotate(at_risk=Exists(open_work)).order_by("identifier")
    q = request.GET.get("q", "").strip()
    if q:
        monuments = monuments.filter(
            Q(identifier__icontains=q)
            | Q(description__icontains=q)
            | Q(corner_type__icontains=q)
            | Q(record_reference__icontains=q)
        )
    condition = request.GET.get("condition", "")
    if condition in Monument.Condition.values:
        monuments = monuments.filter(condition=condition)
    if request.GET.get("at_risk"):
        monuments = monuments.filter(at_risk=True)
    if request.GET.get("priority"):
        monuments = monuments.filter(priority=True)
    page = Paginator(monuments, 50).get_page(request.GET.get("page"))
    query = request.GET.copy()
    query.pop("page", None)
    return render(
        request,
        "monuments/monument_list.html",
        {
            "page": page,
            "q": q,
            "condition": condition,
            "conditions": Monument.Condition.choices,
            "querystring": query.urlencode(),
            "total": Monument.objects.count(),
        },
    )


@login_required
def monument_detail(request: HttpRequest, pk: int) -> HttpResponse:
    monument = get_object_or_404(Monument, pk=pk)
    perpetuations = (
        monument.perpetuations.select_related("project")
        .annotate(n_records=Count("corner_records"))
        .order_by("-project__start_date")
    )
    visits = (
        FieldVisit.objects.filter(perpetuation__monument=monument)
        .select_related("perpetuation__project", "surveyor")
        .prefetch_related("ties", "photos")
    )
    records = (
        CornerRecord.objects.filter(perpetuations__monument=monument)
        .select_related("project")
        .distinct()
    )
    return render(
        request,
        "monuments/monument_detail.html",
        {
            "monument": monument,
            "perpetuations": perpetuations,
            "visits": visits,
            "records": records,
            "events": monument.events.select_related("project", "actor")[:30],
        },
    )


@login_required
@permission_required("monuments.import_data", raise_exception=True)
def import_view(request: HttpRequest) -> HttpResponse:
    form = ImportForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        upload = data["file"]
        suffix = Path(upload.name).suffix.lower()
        with tempfile.TemporaryDirectory(prefix="cornerwatch-upload-") as tmp:
            path = Path(tmp) / f"upload{suffix}"
            with path.open("wb") as handle:
                for chunk in upload.chunks():
                    handle.write(chunk)
            options = {"srid": data.get("srid"), "user": request.user, "source_name": upload.name}
            try:
                if data["kind"] == ImportBatch.Kind.MONUMENTS:
                    result = import_monuments(
                        path, mapping=parse_mapping(data["mapping"]), **options
                    )
                    matches = match_open_projects(actor=request.user)
                elif data["kind"] == ImportBatch.Kind.PROJECTS:
                    result = import_projects(
                        path,
                        mapping=parse_mapping(data["mapping"]),
                        default_fiscal_year=data.get("fiscal_year", ""),
                        **options,
                    )
                    matches = match_open_projects(result.touched_ids, actor=request.user)
                else:
                    result = import_reference_layer(
                        path, data["layer_name"], color=data.get("color", ""), **options
                    )
                    matches = []
            except ImportError_ as exc:
                form.add_error("file", str(exc))
            else:
                linked = sum(m.total for m in matches)
                summary = (
                    f"Imported {result.batch.source_name}: {result.created} created, "
                    f"{result.updated} updated, {result.skipped} skipped."
                )
                if matches:
                    summary += f" {linked} monuments now linked to {len(matches)} open projects."
                messages.success(request, summary)
                return redirect(result.batch)
    return render(
        request,
        "monuments/import.html",
        {
            "form": form,
            "batches": ImportBatch.objects.select_related("imported_by")[:15],
            "layers": ReferenceLayer.objects.annotate(n=Count("features")).order_by(
                "sort_order", "name"
            ),
        },
    )


@login_required
@permission_required("monuments.view_importbatch", raise_exception=True)
def import_detail(request: HttpRequest, pk: int) -> HttpResponse:
    batch = get_object_or_404(ImportBatch, pk=pk)
    return render(
        request,
        "monuments/import_detail.html",
        {
            "batch": batch,
            "projects": batch.projects.all()[:200]
            if batch.kind == ImportBatch.Kind.PROJECTS
            else None,
            "monument_count": batch.monuments.count(),
        },
    )


@require_POST
@login_required
@permission_required("monuments.change_referencelayer", raise_exception=True)
def layer_toggle(request: HttpRequest, pk: int) -> HttpResponse:
    layer = get_object_or_404(ReferenceLayer, pk=pk)
    layer.visible = not layer.visible
    layer.save(update_fields=["visible"])
    messages.info(request, f"{layer.name} is now {'shown' if layer.visible else 'hidden'}.")
    return redirect("import")


@require_POST
@login_required
@permission_required("monuments.delete_referencelayer", raise_exception=True)
def layer_delete(request: HttpRequest, pk: int) -> HttpResponse:
    layer = get_object_or_404(ReferenceLayer, pk=pk)
    name = layer.name
    layer.delete()
    messages.info(request, f"Deleted the {name} layer.")
    return redirect("import")


def latest_ties_by_monument(monument_ids: list[int]) -> dict[int, FieldVisit]:
    """Most recent visit with ties for each monument, from any project."""
    visits = (
        FieldVisit.objects.filter(perpetuation__monument_id__in=monument_ids, ties__isnull=False)
        .select_related("perpetuation")
        .prefetch_related(Prefetch("ties"))
        .distinct()
        .order_by("perpetuation__monument_id", "-visited_on", "-created_at")
    )
    latest: dict[int, FieldVisit] = {}
    for visit in visits:
        latest.setdefault(visit.perpetuation.monument_id, visit)
    return latest
