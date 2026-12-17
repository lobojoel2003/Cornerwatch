from __future__ import annotations

import csv
import json
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.core import signing
from django.db.models import Count, Prefetch, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from monuments.models import Monument, ReferenceLayer
from monuments.views import latest_ties_by_monument
from projects.emails import read_ack_token
from projects.forms import (
    AckForm,
    CornerRecordForm,
    ExcludeForm,
    ProjectForm,
    RequestForm,
    VisitForm,
)
from projects.models import (
    CornerRecord,
    Event,
    FieldPhoto,
    FieldVisit,
    Perpetuation,
    PerpetuationRequest,
    Project,
)
from projects.services import (
    LifecycleError,
    acknowledge_request,
    add_corner_record,
    close_project,
    exclude_perpetuation,
    match_project,
    record_visit,
    reopen_project,
    request_targets,
    restore_perpetuation,
    send_perpetuation_request,
    with_counts,
)

Status = Perpetuation.Status
Stage = Project.Stage

URGENCY_COLORS = {
    "overdue": "#c0392b",
    "critical": "#e8590c",
    "warning": "#d4a017",
    "scheduled": "#2f6fd6",
    "unscheduled": "#6b7f99",
    "referenced": "#0f8b8d",
    "construction": "#7048b8",
    "ready": "#2f9e44",
    "clear": "#9aa5b1",
    "closed": "#7b8794",
}

STATUS_COLORS = {
    "identified": "#c0392b",
    "requested": "#e8590c",
    "referenced": "#0f8b8d",
    "reset": "#7048b8",
    "filed": "#2f9e44",
    "excluded": "#9aa5b1",
    "": "#5c6b7a",
}


def _map_config(request: HttpRequest, **extra) -> dict:
    cfg = settings.CORNERWATCH
    has_reference = ReferenceLayer.objects.filter(visible=True).exists()
    return {
        "monumentTiles": "/tiles/monuments/{z}/{x}/{y}.pbf",
        "referenceTiles": "/tiles/reference/{z}/{x}/{y}.pbf" if has_reference else "",
        "basemapTiles": cfg["BASEMAP_TILES"],
        "basemapAttribution": cfg["BASEMAP_ATTRIBUTION"],
        "center": cfg["MAP_CENTER"],
        "zoom": cfg["MAP_ZOOM"],
        "urgencyColors": URGENCY_COLORS,
        "statusColors": STATUS_COLORS,
        "urgencyLabels": dict(Project.Urgency.choices),
        "statusLabels": dict(Status.choices),
        **extra,
    }


# ---------------------------------------------------------------------------
# Dashboard, map and lists
# ---------------------------------------------------------------------------


@login_required
def dashboard(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    cfg = settings.CORNERWATCH
    warning_horizon = today + timedelta(days=cfg["WARNING_DAYS"])
    open_projects = Project.objects.filter(closed_at__isnull=True)
    waiting = [Status.IDENTIFIED, Status.REQUESTED]

    at_risk = Perpetuation.objects.filter(
        project__closed_at__isnull=True,
        project__start_date__lte=warning_horizon,
        project__start_date__gt=today,
        status__in=waiting,
    ).count()
    overdue_projects = open_projects.filter(
        start_date__lte=today, stage__in=[Stage.IDENTIFIED, Stage.REQUESTED]
    )
    awaiting_records = Perpetuation.objects.filter(
        project__closed_at__isnull=True,
        project__start_date__lte=today,
        status__in=[Status.REFERENCED, Status.RESET],
    ).count()
    filed_this_year = Perpetuation.objects.filter(
        status=Status.FILED, filed_at__year=today.year
    ).count()

    upcoming = with_counts(open_projects.exclude(stage__in=[Stage.CLEAR, Stage.READY])).order_by(
        "start_date", "number"
    )[:8]
    needs_request = with_counts(open_projects.filter(stage=Stage.IDENTIFIED)).order_by(
        "start_date"
    )[:6]
    ready_to_close = with_counts(open_projects.filter(stage=Stage.READY)).order_by("start_date")[:6]

    stage_counts = dict(
        open_projects.values_list("stage").annotate(n=Count("id")).values_list("stage", "n")
    )
    pipeline = [
        {"stage": stage, "label": label, "count": stage_counts.get(stage, 0)}
        for stage, label in Stage.choices
        if stage not in (Stage.CLOSED,)
    ]
    pipeline_max = max([row["count"] for row in pipeline] + [1])

    return render(
        request,
        "projects/dashboard.html",
        {
            "today": today,
            "kpis": {
                "monuments": Monument.objects.count(),
                "open_projects": open_projects.exclude(stage=Stage.CLEAR).count(),
                "at_risk": at_risk,
                "overdue": overdue_projects.count(),
                "awaiting_records": awaiting_records,
                "filed_this_year": filed_this_year,
            },
            "warning_days": cfg["WARNING_DAYS"],
            "upcoming": upcoming,
            "needs_request": needs_request,
            "ready_to_close": ready_to_close,
            "overdue_projects": with_counts(overdue_projects).order_by("start_date")[:6],
            "pipeline": pipeline,
            "pipeline_max": pipeline_max,
            "events": Event.objects.select_related("project", "actor")[:12],
        },
    )


@login_required
def map_view(request: HttpRequest) -> HttpResponse:
    focus = request.GET.get("project", "")
    config = _map_config(
        request,
        projectsUrl=reverse("projects-geojson"),
        focusProject=int(focus) if focus.isdigit() else None,
        monumentUrl=reverse("monument-detail", args=[0]).replace("/0/", "/{id}/"),
    )
    return render(
        request,
        "projects/map.html",
        {
            "map_config": config,
            "layers": ReferenceLayer.objects.filter(visible=True),
            "urgency_legend": [
                (key, Project.Urgency(key).label, color)
                for key, color in URGENCY_COLORS.items()
                if key not in ("clear",)
            ],
            "status_legend": [
                (key, Status(key).label, color)
                for key, color in STATUS_COLORS.items()
                if key and key not in ("filed", "excluded")
            ],
        },
    )


@login_required
def project_list(request: HttpRequest) -> HttpResponse:
    projects = with_counts(Project.objects.all())
    q = request.GET.get("q", "").strip()
    if q:
        projects = projects.filter(
            Q(number__icontains=q)
            | Q(name__icontains=q)
            | Q(description__icontains=q)
            | Q(engineer_name__icontains=q)
            | Q(contractor__icontains=q)
        )
    year = request.GET.get("year", "")
    if year:
        projects = projects.filter(fiscal_year=year)
    stage = request.GET.get("stage", "")
    if stage in Stage.values:
        projects = projects.filter(stage=stage)
    elif not request.GET.get("closed"):
        projects = projects.exclude(stage=Stage.CLOSED)
    years = (
        Project.objects.exclude(fiscal_year="")
        .values_list("fiscal_year", flat=True)
        .distinct()
        .order_by("-fiscal_year")
    )
    return render(
        request,
        "projects/project_list.html",
        {
            "projects": projects,
            "q": q,
            "year": year,
            "stage": stage,
            "years": years,
            "stages": Stage.choices,
            "show_closed": bool(request.GET.get("closed")),
            "today": timezone.localdate(),
        },
    )


def _feature(project: Project, today) -> dict:
    geom = project.geom.simplify(0.000005, preserve_topology=True)
    label = project.geom.point_on_surface
    total = getattr(project, "n_total", 0)
    return {
        "type": "Feature",
        "id": project.pk,
        "geometry": json.loads(geom.geojson),
        "properties": {
            "id": project.pk,
            "number": project.number,
            "name": project.name,
            "kind": project.get_kind_display(),
            "start": project.start_date.isoformat() if project.start_date else None,
            "days": project.days_to_start(today),
            "countdown": project.countdown_label(today),
            "urgency": project.urgency(today),
            "urgencyLabel": project.get_urgency_display(today),
            "stage": project.stage,
            "stageLabel": project.get_stage_display(),
            "total": total,
            "filed": getattr(project, "n_filed", 0),
            "referenced": getattr(project, "n_referenced", 0),
            "waiting": getattr(project, "n_waiting", 0),
            "engineer": project.engineer_name,
            "url": project.get_absolute_url(),
            "fieldUrl": reverse("project-field", args=[project.pk]),
            "label": [round(label.x, 7), round(label.y, 7)],
            "bbox": [round(v, 7) for v in project.geom.extent],
        },
    }


@require_GET
@login_required
def projects_geojson(request: HttpRequest) -> HttpResponse:
    today = timezone.localdate()
    projects = with_counts(Project.objects.all())
    if not request.GET.get("closed"):
        projects = projects.filter(closed_at__isnull=True)
    year = request.GET.get("year")
    if year:
        projects = projects.filter(fiscal_year=year)
    data = {"type": "FeatureCollection", "features": [_feature(p, today) for p in projects]}
    return HttpResponse(json.dumps(data), content_type="application/geo+json")


@require_GET
@login_required
def project_geojson(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(with_counts(Project.objects.all()), pk=pk)
    today = timezone.localdate()
    features = [_feature(project, today)]
    features[0]["properties"]["role"] = "zone"
    for p in project.perpetuations.select_related("monument"):
        m = p.monument
        features.append(
            {
                "type": "Feature",
                "id": f"m{m.pk}",
                "geometry": json.loads(m.geom.geojson),
                "properties": {
                    "role": "monument",
                    "id": m.pk,
                    "identifier": m.identifier,
                    "kind": m.get_kind_display(),
                    "status": p.status,
                    "statusLabel": p.get_status_display(),
                    "inZone": p.in_zone,
                    "url": m.get_absolute_url(),
                },
            }
        )
    data = {"type": "FeatureCollection", "features": features}
    return HttpResponse(json.dumps(data), content_type="application/geo+json")


# ---------------------------------------------------------------------------
# Project pages
# ---------------------------------------------------------------------------


def _project_perpetuations(project: Project):
    return (
        project.perpetuations.select_related("monument")
        .annotate(
            n_visits=Count("visits", distinct=True),
            n_ties=Count("visits__ties", distinct=True),
            n_photos=Count("visits__photos", distinct=True),
            n_post_records=Count(
                "corner_records",
                filter=Q(corner_records__phase=CornerRecord.Phase.POST),
                distinct=True,
            ),
            n_pre_records=Count(
                "corner_records",
                filter=Q(corner_records__phase=CornerRecord.Phase.PRE),
                distinct=True,
            ),
        )
        .order_by("monument__identifier")
    )


@login_required
def project_detail(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(with_counts(Project.objects.all()), pk=pk)
    today = timezone.localdate()
    perpetuations = list(_project_perpetuations(project))
    blockers = [p for p in perpetuations if p.is_open]
    active = [p for p in perpetuations if p.status != Status.EXCLUDED]

    def reached(step: int) -> int:
        return sum(1 for p in active if p.step >= step)

    steps = [
        ("identified", "Identified", len(active)),
        ("requested", "Requested", reached(1)),
        ("referenced", "Referenced", reached(2)),
        ("reset", "Reset", reached(3)),
        ("filed", "Record filed", reached(4)),
    ]
    return render(
        request,
        "projects/project_detail.html",
        {
            "project": project,
            "today": today,
            "days": project.days_to_start(today),
            "urgency": project.urgency(today),
            "perpetuations": perpetuations,
            "blockers": blockers,
            "steps": steps,
            "requests": project.requests.select_related("sent_by"),
            "records": project.corner_records.select_related("uploaded_by").prefetch_related(
                "perpetuations__monument"
            ),
            "events": project.events.select_related("actor", "monument")[:40],
            "map_config": _map_config(
                request, projectUrl=reverse("project-geojson", args=[project.pk])
            ),
            "exclude_form": ExcludeForm(),
        },
    )


@login_required
@permission_required("projects.change_project", raise_exception=True)
def project_edit(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    form = ProjectForm(request.POST or None, instance=project)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Project details saved.")
        return redirect(project)
    return render(request, "projects/project_form.html", {"project": project, "form": form})


@require_POST
@login_required
@permission_required("projects.change_project", raise_exception=True)
def project_rematch(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    try:
        result = match_project(project, actor=request.user)
    except LifecycleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"{result.total} monuments in the work zone ({result.added} new, "
            f"{result.removed} removed).",
        )
    return redirect(project)


@login_required
@permission_required("projects.send_request", raise_exception=True)
def request_view(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    targets = request_targets(project)
    previous = project.requests.order_by("-sent_at").first()
    form = RequestForm(
        request.POST or None,
        initial={
            "recipient_email": project.engineer_email,
            "recipient_name": project.engineer_name,
        },
    )
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        kind = PerpetuationRequest.Kind.REMINDER if previous else PerpetuationRequest.Kind.INITIAL
        try:
            sent = send_perpetuation_request(
                project,
                actor=request.user,
                recipient_email=data["recipient_email"],
                recipient_name=data["recipient_name"],
                cc=data["cc"],
                note=data["note"],
                kind=kind,
            )
        except LifecycleError as exc:
            messages.error(request, str(exc))
        else:
            messages.success(
                request,
                f"Sent to {sent.recipient_email}: {sent.monument_count} monuments need "
                "references before construction.",
            )
            return redirect(project)
    return render(
        request,
        "projects/request.html",
        {"project": project, "targets": targets, "form": form, "previous": previous},
    )


def request_ack(request: HttpRequest, token: str) -> HttpResponse:
    """Public page linked from the request email; the signed token is the credential."""
    try:
        request_id = read_ack_token(token)
    except signing.BadSignature:
        return render(request, "projects/ack_invalid.html", status=400)
    perpetuation_request = get_object_or_404(
        PerpetuationRequest.objects.select_related("project"), pk=request_id
    )
    project = perpetuation_request.project
    form = AckForm(request.POST or None, initial={"name": perpetuation_request.recipient_name})
    if request.method == "POST" and not perpetuation_request.acknowledged_at and form.is_valid():
        acknowledge_request(
            perpetuation_request, name=form.cleaned_data["name"], note=form.cleaned_data["note"]
        )
        return redirect("request-ack", token=token)
    return render(
        request,
        "projects/ack.html",
        {
            "req": perpetuation_request,
            "project": project,
            "targets": project.perpetuations.select_related("monument").exclude(
                status=Status.EXCLUDED
            ),
            "form": form,
        },
    )


@login_required
@permission_required("projects.add_cornerrecord", raise_exception=True)
def record_upload(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    form = CornerRecordForm(request.POST or None, request.FILES or None, project=project)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            record = add_corner_record(
                project,
                document=data["document"],
                perpetuations=list(data["perpetuations"]),
                phase=data["phase"],
                county_number=data["county_number"],
                filed_on=data["filed_on"],
                surveyor_name=data["surveyor_name"],
                license_number=data["license_number"],
                notes=data["notes"],
                actor=request.user,
            )
        except LifecycleError as exc:
            messages.error(request, str(exc))
        else:
            project.refresh_from_db()
            note = " The project is ready to close." if project.stage == Stage.READY else ""
            messages.success(request, f"Corner record {record} uploaded.{note}")
            return redirect(project)
    return render(request, "projects/record_form.html", {"project": project, "form": form})


@require_POST
@login_required
@permission_required("projects.close_project", raise_exception=True)
def project_close(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    try:
        close_project(project, actor=request.user)
    except LifecycleError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, f"{project.number} is closed.")
    return redirect(project)


@require_POST
@login_required
@permission_required("projects.close_project", raise_exception=True)
def project_reopen(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    reopen_project(project, actor=request.user)
    messages.info(request, f"{project.number} is open again.")
    return redirect(project)


@require_POST
@login_required
@permission_required("projects.exclude_monument", raise_exception=True)
def perpetuation_exclude(request: HttpRequest, pk: int) -> HttpResponse:
    perpetuation = get_object_or_404(Perpetuation.objects.select_related("project"), pk=pk)
    form = ExcludeForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Give a reason for excluding the monument.")
    else:
        try:
            exclude_perpetuation(
                perpetuation, reason=form.cleaned_data["reason"], actor=request.user
            )
        except LifecycleError as exc:
            messages.error(request, str(exc))
        else:
            messages.info(request, f"{perpetuation.monument.identifier} excluded.")
    return redirect(perpetuation.project)


@require_POST
@login_required
@permission_required("projects.exclude_monument", raise_exception=True)
def perpetuation_restore(request: HttpRequest, pk: int) -> HttpResponse:
    perpetuation = get_object_or_404(Perpetuation.objects.select_related("project"), pk=pk)
    try:
        restore_perpetuation(perpetuation, actor=request.user)
    except LifecycleError as exc:
        messages.error(request, str(exc))
    return redirect(perpetuation.project)


# ---------------------------------------------------------------------------
# Field packet and offline sync
# ---------------------------------------------------------------------------


@login_required
def project_field(request: HttpRequest, pk: int) -> HttpResponse:
    project = get_object_or_404(with_counts(Project.objects.all()), pk=pk)
    perpetuations = list(
        _project_perpetuations(project)
        .exclude(status=Status.EXCLUDED)
        .prefetch_related(
            Prefetch(
                "visits",
                queryset=FieldVisit.objects.prefetch_related("ties", "photos").select_related(
                    "surveyor"
                ),
            )
        )
    )
    order = {s: i for i, s in enumerate(Perpetuation.OPEN_STATUSES)}
    perpetuations.sort(key=lambda p: (order.get(p.status, 9), p.monument.identifier))
    monument_ids = [p.monument_id for p in perpetuations]
    latest = latest_ties_by_monument(monument_ids)
    photos: dict[int, list[FieldPhoto]] = {}
    for photo in (
        FieldPhoto.objects.filter(visit__perpetuation__monument_id__in=monument_ids)
        .select_related("visit__perpetuation")
        .order_by("-visit__visited_on", "-created_at")
    ):
        bucket = photos.setdefault(photo.visit.perpetuation.monument_id, [])
        if len(bucket) < 6:
            bucket.append(photo)
    cards = []
    offline_urls = {request.path}
    for p in perpetuations:
        tie_visit = latest.get(p.monument_id)
        monument_photos = photos.get(p.monument_id, [])
        for photo in monument_photos:
            offline_urls.add(photo.thumb_url)
        cards.append(
            {
                "p": p,
                "m": p.monument,
                "tie_visit": tie_visit,
                "photos": monument_photos,
                "phase": p.suggested_phase(),
            }
        )
    can_record = request.user.has_perm("projects.record_fieldwork")
    offline_urls.update(
        {
            static("css/cornerwatch.css"),
            static("js/field.js"),
            static("img/logo.svg"),
            reverse("offline"),
        }
    )
    return render(
        request,
        "projects/field.html",
        {
            "project": project,
            "cards": cards,
            "can_record": can_record,
            "phases": FieldVisit.Phase.choices,
            "findings": FieldVisit.Finding.choices,
            "today": timezone.localdate(),
            "min_ties": settings.CORNERWATCH["MIN_TIES"],
            "offline_urls": sorted(offline_urls),
            "surveyor_name": request.user.get_full_name() or request.user.get_username(),
        },
    )


def _wants_json(request: HttpRequest) -> bool:
    return "application/json" in request.headers.get("Accept", "")


@require_POST
@login_required
def visit_create(request: HttpRequest, pk: int) -> HttpResponse:
    perpetuation = get_object_or_404(
        Perpetuation.objects.select_related("project", "monument"), pk=pk
    )
    field_url = reverse("project-field", args=[perpetuation.project_id]) + f"#m{perpetuation.pk}"
    as_json = _wants_json(request)
    if not request.user.has_perm("projects.record_fieldwork"):
        if as_json:
            return JsonResponse(
                {"error": "You do not have permission to record visits."}, status=403
            )
        messages.error(request, "You do not have permission to record visits.")
        return redirect(field_url)

    form = VisitForm(request.POST, files=request.FILES)
    if not form.is_valid():
        errors = [str(e) for errors in form.errors.values() for e in errors]
        if as_json:
            return JsonResponse({"error": " ".join(errors), "errors": form.errors}, status=400)
        messages.error(request, " ".join(errors))
        return redirect(field_url)

    data = form.cleaned_data
    try:
        visit, created = record_visit(
            perpetuation,
            phase=data["phase"],
            finding=data["finding"],
            visited_on=data.get("visited_on"),
            ties=form.ties,
            photos=form.photos,
            notes=data.get("notes", ""),
            surveyor=request.user,
            surveyor_name=data.get("surveyor_name", ""),
            client_uuid=data.get("client_uuid"),
        )
    except LifecycleError as exc:
        if as_json:
            return JsonResponse({"error": str(exc)}, status=409)
        messages.error(request, str(exc))
        return redirect(field_url)

    perpetuation.refresh_from_db()
    if as_json:
        return JsonResponse(
            {
                "visit": visit.pk,
                "created": created,
                "status": perpetuation.status,
                "statusLabel": perpetuation.get_status_display(),
                "ties": visit.ties.count(),
                "photos": visit.photos.count(),
            },
            status=201 if created else 200,
        )
    messages.success(
        request,
        f"Saved {perpetuation.monument.identifier}: "
        f"now {perpetuation.get_status_display().lower()}.",
    )
    return redirect(field_url)


@require_GET
@login_required
def project_export(request: HttpRequest, pk: int, fmt: str) -> HttpResponse:
    project = get_object_or_404(Project, pk=pk)
    perpetuations = project.perpetuations.select_related("monument").order_by(
        "monument__identifier"
    )
    filename = f"{project.number.replace(' ', '_')}_monuments"
    if fmt == "geojson":
        features = []
        for p in perpetuations:
            m = p.monument
            features.append(
                {
                    "type": "Feature",
                    "geometry": json.loads(m.geom.geojson),
                    "properties": {
                        "identifier": m.identifier,
                        "kind": m.get_kind_display(),
                        "corner_type": m.corner_type,
                        "description": m.description,
                        "record_reference": m.record_reference,
                        "status": p.status,
                        "distance_ft": round(p.distance_ft, 1),
                        "project": project.number,
                    },
                }
            )
        response = HttpResponse(
            json.dumps({"type": "FeatureCollection", "features": features}, indent=1),
            content_type="application/geo+json",
        )
        response["Content-Disposition"] = f'attachment; filename="{filename}.geojson"'
        return response

    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    writer = csv.writer(response)
    writer.writerow(
        [
            "identifier",
            "kind",
            "corner_type",
            "description",
            "latitude",
            "longitude",
            "status",
            "distance_ft",
            "in_work_zone",
            "excluded_reason",
        ]
    )
    for p in perpetuations:
        m = p.monument
        writer.writerow(
            [
                m.identifier,
                m.get_kind_display(),
                m.corner_type,
                m.description,
                f"{m.geom.y:.7f}",
                f"{m.geom.x:.7f}",
                p.get_status_display(),
                f"{p.distance_ft:.1f}",
                "yes" if p.in_zone else "no",
                p.excluded_reason,
            ]
        )
    return response
