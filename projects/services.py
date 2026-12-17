"""Business rules: matching monuments to work zones and moving them through their lifecycle.

Views, the API, management commands and the demo loader all go through these
functions so the rules are enforced in one place.
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date

from django.conf import settings
from django.core.files.uploadedfile import UploadedFile
from django.db import connection, transaction
from django.db.models import Count, Q
from django.utils import timezone

from monuments.geo import degree_pad, feet_to_meters, meters_to_feet
from monuments.models import Monument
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

Status = Perpetuation.Status
Stage = Project.Stage


class LifecycleError(Exception):
    """An action is not allowed in the current state; the message is shown to the user."""


def log(
    kind: str,
    message: str,
    *,
    project: Project | None = None,
    monument: Monument | None = None,
    actor=None,
) -> Event:
    return Event.objects.create(
        kind=kind,
        message=message[:500],
        project=project,
        monument=monument,
        actor=actor if getattr(actor, "is_authenticated", False) else None,
    )


def _lock(perpetuation: Perpetuation) -> Perpetuation:
    """Lock the row and refresh the instance (and its project) from the database."""
    Perpetuation.objects.select_for_update().filter(pk=perpetuation.pk).exists()
    perpetuation.refresh_from_db()
    perpetuation.project.refresh_from_db(fields=["closed_at", "stage"])
    return perpetuation


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

_MATCH_SQL = """
SELECT m.id, ST_Distance(m.geom::geography, p.geom::geography) AS meters
FROM monuments_monument m
JOIN projects_project p ON p.id = %(project)s
WHERE m.geom && ST_Expand(p.geom, %(pad)s)
  AND ST_DWithin(m.geom::geography, p.geom::geography, %(meters)s)
"""


@dataclass
class MatchResult:
    project: Project
    total: int
    added: int
    removed: int
    left_zone: int


def monuments_near(project: Project, buffer_ft: float | None = None) -> dict[int, float]:
    """Monument ids within ``buffer_ft`` of the work zone, with distances in feet."""
    if buffer_ft is None:
        buffer_ft = settings.CORNERWATCH["MATCH_BUFFER_FT"]
    meters = feet_to_meters(buffer_ft)
    pad = degree_pad(meters, project.geom.centroid.y)
    with connection.cursor() as cursor:
        cursor.execute(_MATCH_SQL, {"project": project.pk, "pad": pad, "meters": meters})
        return {row[0]: meters_to_feet(row[1]) for row in cursor.fetchall()}


@transaction.atomic
def match_project(project: Project, *, actor=None, quiet: bool = False) -> MatchResult:
    """Link a project to every monument in (or within the buffer of) its work zone.

    Matching is safe to repeat. New monuments are added as ``identified``.
    Monuments that are no longer in the zone are dropped if no work has been
    done on them; otherwise they are kept and flagged so no field work is lost.
    """
    if project.is_closed:
        raise LifecycleError("Closed projects are not re-matched.")
    found = monuments_near(project)
    existing = {p.monument_id: p for p in project.perpetuations.select_for_update()}
    added = removed = left = 0
    new_rows = []
    for monument_id, distance in found.items():
        current = existing.get(monument_id)
        if current is None:
            new_rows.append(
                Perpetuation(
                    project=project,
                    monument_id=monument_id,
                    distance_ft=round(distance, 2),
                )
            )
            added += 1
        elif not current.in_zone or abs(current.distance_ft - distance) > 0.01:
            current.in_zone = True
            current.distance_ft = round(distance, 2)
            current.save(update_fields=["in_zone", "distance_ft", "updated_at"])
    Perpetuation.objects.bulk_create(new_rows)
    for monument_id, current in existing.items():
        if monument_id in found:
            continue
        if current.status == Status.IDENTIFIED:
            current.delete()
            removed += 1
        elif current.in_zone:
            current.in_zone = False
            current.save(update_fields=["in_zone", "updated_at"])
            left += 1
    refresh_stage(project)
    if not quiet and (added or removed or left):
        parts = [f"{len(found)} monument{'s' if len(found) != 1 else ''} in work zone"]
        if added:
            parts.append(f"{added} new")
        if removed:
            parts.append(f"{removed} removed")
        if left:
            parts.append(f"{left} now outside the zone")
        log(Event.Kind.MATCHED, ", ".join(parts), project=project, actor=actor)
    return MatchResult(project, len(found), added, removed, left)


def match_open_projects(
    project_ids: Iterable[int] | None = None, *, actor=None
) -> list[MatchResult]:
    projects = Project.objects.filter(closed_at__isnull=True)
    if project_ids is not None:
        projects = projects.filter(pk__in=list(project_ids))
    return [match_project(p, actor=actor) for p in projects]


# ---------------------------------------------------------------------------
# Stage
# ---------------------------------------------------------------------------


def compute_stage(project: Project) -> str:
    if project.closed_at:
        return Stage.CLOSED
    statuses = list(
        project.perpetuations.exclude(status=Status.EXCLUDED).values_list("status", flat=True)
    )
    if not statuses:
        return Stage.CLEAR
    open_statuses = [s for s in statuses if s != Status.FILED]
    if not open_statuses:
        return Stage.READY
    if Status.IDENTIFIED in open_statuses:
        return Stage.IDENTIFIED
    if Status.REQUESTED in open_statuses:
        return Stage.REQUESTED
    if Status.RESET in open_statuses or len(open_statuses) < len(statuses):
        return Stage.POST
    return Stage.REFERENCED


def refresh_stage(project: Project) -> str:
    stage = compute_stage(project)
    if project.stage != stage:
        project.stage = stage
        project.save(update_fields=["stage", "updated_at"])
    return stage


def with_counts(queryset):
    """Annotate projects with monument counts used by lists, maps and the dashboard."""
    active = ~Q(perpetuations__status=Status.EXCLUDED)
    return queryset.annotate(
        n_total=Count("perpetuations", filter=active, distinct=True),
        n_filed=Count("perpetuations", filter=Q(perpetuations__status=Status.FILED), distinct=True),
        n_referenced=Count(
            "perpetuations",
            filter=Q(perpetuations__status__in=[Status.REFERENCED, Status.RESET, Status.FILED]),
            distinct=True,
        ),
        n_waiting=Count(
            "perpetuations",
            filter=Q(perpetuations__status__in=[Status.IDENTIFIED, Status.REQUESTED]),
            distinct=True,
        ),
    )


# ---------------------------------------------------------------------------
# Perpetuation requests
# ---------------------------------------------------------------------------


def request_targets(project: Project) -> list[Perpetuation]:
    """Monuments the engineer still has to arrange references for."""
    return list(
        project.perpetuations.filter(status__in=[Status.IDENTIFIED, Status.REQUESTED])
        .select_related("monument")
        .order_by("monument__identifier")
    )


@transaction.atomic
def send_perpetuation_request(
    project: Project,
    *,
    actor=None,
    recipient_email: str = "",
    recipient_name: str = "",
    cc: Sequence[str] = (),
    note: str = "",
    kind: str = PerpetuationRequest.Kind.INITIAL,
) -> PerpetuationRequest:
    from projects.emails import build_request_email

    if project.is_closed:
        raise LifecycleError("This project is closed.")
    targets = request_targets(project)
    if not targets:
        raise LifecycleError("No monuments in this project are waiting for references.")
    recipient_email = (recipient_email or project.engineer_email).strip()
    recipient_name = (recipient_name or project.engineer_name).strip()
    if not recipient_email:
        raise LifecycleError("Add the project engineer's email address before sending.")

    request = PerpetuationRequest.objects.create(
        project=project,
        kind=kind,
        recipient_email=recipient_email,
        recipient_name=recipient_name,
        cc=", ".join(cc),
        subject="",
        body_text="",
        monument_count=len(targets),
        sent_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    message = build_request_email(request, targets, cc=list(cc), note=note)
    request.subject = message.subject
    request.body_text = message.body
    request.save(update_fields=["subject", "body_text"])
    message.send(fail_silently=False)

    now = timezone.now()
    Perpetuation.objects.filter(pk__in=[t.pk for t in targets], status=Status.IDENTIFIED).update(
        status=Status.REQUESTED, updated_at=now
    )
    refresh_stage(project)
    label = "Reminder" if kind == PerpetuationRequest.Kind.REMINDER else "Perpetuation request"
    log(
        Event.Kind.REQUEST_SENT,
        f"{label} sent to {recipient_email} for {len(targets)} monument"
        f"{'s' if len(targets) != 1 else ''}",
        project=project,
        actor=actor,
    )
    return request


@transaction.atomic
def acknowledge_request(request: PerpetuationRequest, *, name: str, note: str = "") -> None:
    if request.acknowledged_at:
        return
    request.acknowledged_at = timezone.now()
    request.acknowledged_by = name.strip()[:160]
    request.acknowledgment_note = note.strip()
    request.save(update_fields=["acknowledged_at", "acknowledged_by", "acknowledgment_note"])
    log(
        Event.Kind.ACKNOWLEDGED,
        f"{request.acknowledged_by or request.recipient_email} acknowledged the request",
        project=request.project,
    )


# ---------------------------------------------------------------------------
# Field work
# ---------------------------------------------------------------------------


@dataclass
class TieInput:
    reference: str
    distance_ft: float | str
    direction: str = ""
    notes: str = ""


_CONDITION_FROM_FINDING = {
    FieldVisit.Finding.FOUND: Monument.Condition.GOOD,
    FieldVisit.Finding.DISTURBED: Monument.Condition.DISTURBED,
    FieldVisit.Finding.NOT_FOUND: Monument.Condition.NOT_FOUND,
    FieldVisit.Finding.RESET: Monument.Condition.RESET,
    FieldVisit.Finding.WITNESS: Monument.Condition.RESET,
}


_RESET_FINDINGS = (
    FieldVisit.Finding.RESET,
    FieldVisit.Finding.WITNESS,
    FieldVisit.Finding.FOUND,
)


def _make_thumbnail(photo: FieldPhoto) -> None:
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps

    photo.image.open("rb")
    try:
        with Image.open(photo.image) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((640, 640))
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            out = BytesIO()
            img.save(out, "JPEG", quality=82, optimize=True)
    finally:
        photo.image.close()
    photo.thumbnail.save("thumb.jpg", ContentFile(out.getvalue()), save=False)


@transaction.atomic
def record_visit(
    perpetuation: Perpetuation,
    *,
    phase: str,
    finding: str,
    visited_on: date | None = None,
    ties: Sequence[TieInput] = (),
    photos: Sequence[UploadedFile] = (),
    notes: str = "",
    surveyor=None,
    surveyor_name: str = "",
    client_uuid: uuid.UUID | str | None = None,
) -> tuple[FieldVisit, bool]:
    """Store a field visit with its ties and photos and advance the monument's status.

    Returns ``(visit, created)``. A repeated ``client_uuid`` returns the stored
    visit unchanged, which makes offline uploads safe to retry.
    """
    if client_uuid:
        existing = FieldVisit.objects.filter(client_uuid=client_uuid).first()
        if existing:
            return existing, False
    _lock(perpetuation)
    if perpetuation.project.is_closed:
        raise LifecycleError("This project is closed.")
    if phase not in FieldVisit.Phase.values:
        raise LifecycleError("Choose pre-construction or post-construction.")
    if finding not in FieldVisit.Finding.values:
        raise LifecycleError("Choose what was found.")

    visit = FieldVisit.objects.create(
        perpetuation=perpetuation,
        phase=phase,
        finding=finding,
        visited_on=visited_on or timezone.localdate(),
        surveyor=surveyor if getattr(surveyor, "is_authenticated", False) else None,
        surveyor_name=surveyor_name.strip()[:160],
        notes=notes.strip(),
        client_uuid=client_uuid or None,
    )
    for tie in ties:
        Tie.objects.create(
            visit=visit,
            reference=tie.reference.strip()[:200],
            direction=tie.direction.strip()[:64],
            distance_ft=tie.distance_ft,
            notes=tie.notes.strip()[:255],
        )
    for upload in photos:
        photo = FieldPhoto(visit=visit, caption=perpetuation.monument.identifier)
        photo.image.save(upload.name or "photo.jpg", upload, save=False)
        with contextlib.suppress(OSError, ValueError):
            _make_thumbnail(photo)  # keep the original even if it cannot be thumbnailed
        photo.save()

    monument = perpetuation.monument
    monument.condition = _CONDITION_FROM_FINDING[finding]
    if monument.last_visited is None or visit.visited_on >= monument.last_visited:
        monument.last_visited = visit.visited_on
    monument.save(update_fields=["condition", "last_visited", "updated_at"])

    now = timezone.now()
    previous = perpetuation.status
    if phase == FieldVisit.Phase.PRE and perpetuation.status in (
        Status.IDENTIFIED,
        Status.REQUESTED,
    ):
        pre_ties = Tie.objects.filter(
            visit__perpetuation=perpetuation, visit__phase=FieldVisit.Phase.PRE
        ).count()
        if (
            finding in (FieldVisit.Finding.FOUND, FieldVisit.Finding.DISTURBED)
            and pre_ties >= settings.CORNERWATCH["MIN_TIES"]
        ):
            perpetuation.status = Status.REFERENCED
            perpetuation.referenced_at = now
    elif (
        phase == FieldVisit.Phase.POST
        and perpetuation.status in Perpetuation.OPEN_STATUSES
        and finding in _RESET_FINDINGS
    ):
        perpetuation.status = Status.RESET
        perpetuation.reset_at = now
    if perpetuation.status != previous:
        perpetuation.save(update_fields=["status", "referenced_at", "reset_at", "updated_at"])
        refresh_stage(perpetuation.project)

    detail = f"{visit.get_phase_display().split(' (')[0]} visit: {visit.get_finding_display()}"
    if ties:
        detail += f", {len(ties)} tie{'s' if len(ties) != 1 else ''}"
    if photos:
        detail += f", {len(photos)} photo{'s' if len(photos) != 1 else ''}"
    log(
        Event.Kind.ALERT
        if finding in (FieldVisit.Finding.NOT_FOUND, FieldVisit.Finding.DISTURBED)
        else Event.Kind.VISIT,
        f"{monument.identifier}: {detail}",
        project=perpetuation.project,
        monument=monument,
        actor=surveyor,
    )
    return visit, True


@transaction.atomic
def add_corner_record(
    project: Project,
    *,
    document: UploadedFile,
    perpetuations: Sequence[Perpetuation],
    phase: str = CornerRecord.Phase.POST,
    county_number: str = "",
    filed_on: date | None = None,
    surveyor_name: str = "",
    license_number: str = "",
    notes: str = "",
    actor=None,
) -> CornerRecord:
    """Attach a filed corner record to the monuments it covers.

    A post-construction record completes those monuments (``filed``). A
    pre-construction record of references marks them ``referenced``.
    """
    if project.is_closed:
        raise LifecycleError("This project is closed.")
    if not perpetuations:
        raise LifecycleError("Select at least one monument covered by this record.")
    foreign = [p for p in perpetuations if p.project_id != project.pk]
    if foreign:
        raise LifecycleError("Every monument must belong to this project.")

    record = CornerRecord(
        project=project,
        phase=phase,
        original_filename=(document.name or "")[:255],
        county_number=county_number.strip()[:64],
        filed_on=filed_on,
        surveyor_name=surveyor_name.strip()[:160],
        license_number=license_number.strip()[:40],
        notes=notes.strip(),
        uploaded_by=actor if getattr(actor, "is_authenticated", False) else None,
    )
    record.document.save(document.name or "record.pdf", document, save=False)
    record.save()
    record.perpetuations.set(perpetuations)

    now = timezone.now()
    ids = [p.pk for p in perpetuations]
    if phase == CornerRecord.Phase.POST:
        changed = Perpetuation.objects.filter(
            pk__in=ids, status__in=Perpetuation.OPEN_STATUSES
        ).update(status=Status.FILED, filed_at=now, updated_at=now)
    else:
        changed = Perpetuation.objects.filter(
            pk__in=ids, status__in=[Status.IDENTIFIED, Status.REQUESTED]
        ).update(status=Status.REFERENCED, referenced_at=now, updated_at=now)
    refresh_stage(project)
    label = record.county_number or record.original_filename
    log(
        Event.Kind.RECORD,
        f"{record.get_phase_display().split(' (')[0]} corner record {label} uploaded "
        f"for {len(ids)} monument{'s' if len(ids) != 1 else ''}"
        + (f" ({changed} completed)" if phase == CornerRecord.Phase.POST and changed else ""),
        project=project,
        actor=actor,
    )
    return record


# ---------------------------------------------------------------------------
# Excluding, closing and reopening
# ---------------------------------------------------------------------------


@transaction.atomic
def exclude_perpetuation(perpetuation: Perpetuation, *, reason: str, actor=None) -> None:
    reason = reason.strip()
    if not reason:
        raise LifecycleError("Give a reason for excluding this monument.")
    _lock(perpetuation)
    if perpetuation.project.is_closed:
        raise LifecycleError("This project is closed.")
    if perpetuation.status == Status.FILED:
        raise LifecycleError("A monument with a filed corner record cannot be excluded.")
    perpetuation.status = Status.EXCLUDED
    perpetuation.excluded_reason = reason
    perpetuation.save(update_fields=["status", "excluded_reason", "updated_at"])
    refresh_stage(perpetuation.project)
    log(
        Event.Kind.EXCLUDED,
        f"{perpetuation.monument.identifier} excluded: {reason}",
        project=perpetuation.project,
        monument=perpetuation.monument,
        actor=actor,
    )


@transaction.atomic
def restore_perpetuation(perpetuation: Perpetuation, *, actor=None) -> None:
    _lock(perpetuation)
    if perpetuation.status != Status.EXCLUDED:
        return
    if perpetuation.project.is_closed:
        raise LifecycleError("This project is closed.")
    has_pre = perpetuation.visits.filter(phase=FieldVisit.Phase.PRE).exists()
    perpetuation.status = Status.REFERENCED if has_pre else Status.IDENTIFIED
    perpetuation.excluded_reason = ""
    perpetuation.save(update_fields=["status", "excluded_reason", "updated_at"])
    refresh_stage(perpetuation.project)
    log(
        Event.Kind.RESTORED,
        f"{perpetuation.monument.identifier} restored to the project",
        project=perpetuation.project,
        monument=perpetuation.monument,
        actor=actor,
    )


def close_blockers(project: Project) -> list[Perpetuation]:
    """Monuments that still need a post-construction corner record."""
    return list(
        project.perpetuations.filter(status__in=Perpetuation.OPEN_STATUSES)
        .select_related("monument")
        .order_by("monument__identifier")
    )


@transaction.atomic
def close_project(project: Project, *, actor=None) -> None:
    Project.objects.select_for_update().filter(pk=project.pk).exists()
    project.refresh_from_db()
    if project.is_closed:
        raise LifecycleError("This project is already closed.")
    blockers = close_blockers(project)
    if blockers:
        names = ", ".join(p.monument.identifier for p in blockers[:8])
        more = f" and {len(blockers) - 8} more" if len(blockers) > 8 else ""
        raise LifecycleError(
            f"{len(blockers)} monument{'s' if len(blockers) != 1 else ''} still need a "
            f"post-construction corner record: {names}{more}."
        )
    project.closed_at = timezone.now()
    project.closed_by = actor if getattr(actor, "is_authenticated", False) else None
    project.stage = Stage.CLOSED
    project.save(update_fields=["closed_at", "closed_by", "stage", "updated_at"])
    log(Event.Kind.CLOSED, "Project closed: all corner records filed", project=project, actor=actor)


@transaction.atomic
def reopen_project(project: Project, *, actor=None) -> None:
    Project.objects.select_for_update().filter(pk=project.pk).exists()
    project.refresh_from_db()
    if not project.is_closed:
        return
    project.closed_at = None
    project.closed_by = None
    project.save(update_fields=["closed_at", "closed_by", "updated_at"])
    refresh_stage(project)
    log(Event.Kind.REOPENED, "Project reopened", project=project, actor=actor)
