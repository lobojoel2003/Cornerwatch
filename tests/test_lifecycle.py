import uuid
from datetime import timedelta
from io import BytesIO

import pytest
from django.core import mail, signing
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.utils import timezone
from PIL import Image

from monuments.geo import work_zone
from monuments.models import Monument
from projects.emails import ack_token, read_ack_token
from projects.models import CornerRecord, Event, FieldVisit, Perpetuation, Project
from projects.services import (
    LifecycleError,
    TieInput,
    acknowledge_request,
    add_corner_record,
    close_blockers,
    close_project,
    compute_stage,
    exclude_perpetuation,
    match_open_projects,
    match_project,
    record_visit,
    reopen_project,
    restore_perpetuation,
    send_perpetuation_request,
)
from tests.conftest import at, line

pytestmark = pytest.mark.django_db
S = Perpetuation.Status


def jpeg(name="photo.jpg") -> SimpleUploadedFile:
    out = BytesIO()
    Image.new("RGB", (1200, 900), (120, 110, 90)).save(out, "JPEG")
    return SimpleUploadedFile(name, out.getvalue(), content_type="image/jpeg")


def pdf(name="record.pdf") -> SimpleUploadedFile:
    return SimpleUploadedFile(name, b"%PDF-1.4\n%fake\n", content_type="application/pdf")


TWO_TIES = [TieInput("Lead and tack in curb", 21.35, "N 10° E"), TieInput("Nail in pole", 40.2)]


def reference_all(project, surveyor=None):
    for p in project.perpetuations.all():
        record_visit(p, phase="pre", finding="found", ties=TWO_TIES, surveyor=surveyor)


def reset_all(project):
    for p in project.perpetuations.all():
        record_visit(p, phase="post", finding="reset", ties=TWO_TIES)


# --------------------------------------------------------------------------- matching


def test_matching_finds_monuments_in_the_zone(project, monuments):
    identifiers = set(project.perpetuations.values_list("monument__identifier", flat=True))
    # NEAR is 12 m (39 ft) off the centerline: outside the 30 ft half-width, inside +25 ft.
    assert identifiers == {"M-0", "M-1", "M-2", "M-3", "M-4", "NEAR"}
    near = project.perpetuations.get(monument__identifier="NEAR")
    assert 0 < near.distance_ft < 25
    assert project.perpetuations.get(monument__identifier="M-2").distance_ft == 0
    assert project.stage == Project.Stage.IDENTIFIED
    assert Event.objects.filter(project=project, kind=Event.Kind.MATCHED).exists()


@override_settings(
    CORNERWATCH={**__import__("django.conf").conf.settings.CORNERWATCH, "MATCH_BUFFER_FT": 0}
)
def test_matching_buffer_is_configurable(make_project, monuments):
    project = make_project()
    result = match_project(project)
    assert result.total == 5


def test_rematch_after_zone_change_keeps_work(project, monuments):
    m0 = project.perpetuations.get(monument__identifier="M-0")
    record_visit(m0, phase="pre", finding="found", ties=TWO_TIES)
    # Shrink the work zone to the east end only.
    project.geom = work_zone(line((250, 0), (420, 0)), 30, 50)
    project.save()
    result = match_project(project)
    remaining = dict(project.perpetuations.values_list("monument__identifier", "in_zone"))
    assert remaining == {"M-0": False, "M-3": True, "M-4": True}
    assert result.removed == 3 and result.left_zone == 1
    # Growing it back restores the flag.
    project.geom = work_zone(line((-20, 0), (420, 0)), 30, 50)
    project.save()
    match_project(project)
    assert project.perpetuations.get(monument__identifier="M-0").in_zone is True


def test_match_open_projects_skips_closed(make_project, monuments):
    open_project = make_project(number="OPEN")
    closed = make_project(number="CLOSED", geometry=line((5000, 0), (5100, 0)))
    close_project(closed)
    results = match_open_projects()
    assert [r.project.number for r in results] == ["OPEN"]
    with pytest.raises(LifecycleError):
        match_project(closed)
    assert open_project.perpetuations.count() == 6


def test_project_without_monuments_is_clear(make_project, monuments):
    project = make_project(geometry=line((5000, 0), (5100, 0)))
    match_project(project)
    assert project.stage == Project.Stage.CLEAR
    assert project.urgency() == Project.Urgency.CLEAR


# --------------------------------------------------------------------------- urgency


@pytest.mark.parametrize(
    ("start_in", "expected"),
    [
        (-3, "overdue"),
        (0, "overdue"),
        (7, "critical"),
        (30, "warning"),
        (90, "scheduled"),
        (None, "unscheduled"),
    ],
)
def test_urgency_bands(make_project, monuments, start_in, expected):
    project = make_project(start_in=start_in)
    match_project(project)
    assert project.urgency() == expected


def test_urgency_after_references(project):
    reference_all(project)
    project.refresh_from_db()
    assert project.stage == Project.Stage.REFERENCED
    assert project.urgency() == Project.Urgency.REFERENCED
    project.start_date = timezone.localdate() - timedelta(days=2)
    assert project.urgency() == Project.Urgency.CONSTRUCTION


def test_countdown_labels(make_project):
    p = make_project(start_in=1)
    assert p.countdown_label() == "Starts in 1 day"
    p.start_date = timezone.localdate()
    assert p.countdown_label() == "Starts today"
    p.start_date = timezone.localdate() - timedelta(days=3)
    assert p.countdown_label() == "Started 3 days ago"
    p.start_date = None
    assert p.countdown_label() == "No start date"


# --------------------------------------------------------------------------- requests


def test_send_request_emails_engineer_and_advances(project, coordinator):
    request = send_perpetuation_request(
        project, actor=coordinator, cc=["inspector@example.test"], note="Call first."
    )
    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["pe@example.test"]
    assert message.cc == ["inspector@example.test"]
    assert "Monument perpetuation required" in message.subject
    assert "8771" in message.body
    assert "M-3" in message.body
    assert "Call first." in message.body
    assert "https://cornerwatch.test/ack/" in message.body
    html = message.alternatives[0][0]
    assert "Acknowledge request" in html
    name, content, mimetype = message.attachments[0]
    assert name.endswith("_monuments.csv") and mimetype == "text/csv"
    assert content.count("\n") == 7  # header + 6 monuments
    assert request.monument_count == 6
    assert set(project.perpetuations.values_list("status", flat=True)) == {S.REQUESTED}
    project.refresh_from_db()
    assert project.stage == Project.Stage.REQUESTED


def test_request_needs_email_and_targets(make_project, monuments):
    project = make_project(engineer_email="")
    match_project(project)
    with pytest.raises(LifecycleError, match="email"):
        send_perpetuation_request(project)
    empty = make_project(number="EMPTY", geometry=line((5000, 0), (5100, 0)))
    match_project(empty)
    with pytest.raises(LifecycleError, match="No monuments"):
        send_perpetuation_request(empty)


def test_ack_token_round_trip(project):
    request = send_perpetuation_request(project)
    token = ack_token(request)
    assert read_ack_token(token) == request.pk
    with pytest.raises(signing.BadSignature):
        read_ack_token(token + "x")
    acknowledge_request(request, name="Pat Engineer", note="Scheduled")
    request.refresh_from_db()
    assert request.acknowledged_by == "Pat Engineer"
    first = request.acknowledged_at
    acknowledge_request(request, name="Someone else")
    request.refresh_from_db()
    assert request.acknowledged_at == first


# --------------------------------------------------------------------------- field work


def test_pre_visit_with_enough_ties_references(project, surveyor):
    p = project.perpetuations.get(monument__identifier="M-1")
    visit, created = record_visit(
        p,
        phase="pre",
        finding="found",
        ties=TWO_TIES,
        photos=[jpeg()],
        surveyor=surveyor,
        surveyor_name="J. Ruiz, PLS 1",
    )
    assert created
    p.refresh_from_db()
    assert p.status == S.REFERENCED and p.referenced_at
    assert visit.ties.count() == 2
    photo = visit.photos.get()
    assert photo.thumbnail
    with Image.open(photo.thumbnail.path) as thumb:
        assert max(thumb.size) <= 640
    p.monument.refresh_from_db()
    assert p.monument.condition == Monument.Condition.GOOD
    assert p.monument.last_visited == timezone.localdate()


def test_one_tie_is_not_enough_until_a_second_visit(project):
    p = project.perpetuations.get(monument__identifier="M-1")
    record_visit(p, phase="pre", finding="found", ties=TWO_TIES[:1])
    p.refresh_from_db()
    assert p.status == S.IDENTIFIED
    record_visit(p, phase="pre", finding="found", ties=TWO_TIES[1:])
    p.refresh_from_db()
    assert p.status == S.REFERENCED


def test_not_found_raises_an_alert(project):
    p = project.perpetuations.get(monument__identifier="M-1")
    record_visit(p, phase="pre", finding="not_found", ties=TWO_TIES)
    p.refresh_from_db()
    assert p.status == S.IDENTIFIED
    assert Event.objects.filter(kind=Event.Kind.ALERT, monument=p.monument).exists()
    p.monument.refresh_from_db()
    assert p.monument.condition == Monument.Condition.NOT_FOUND


def test_post_visit_resets(project):
    reference_all(project)
    p = project.perpetuations.get(monument__identifier="M-2")
    record_visit(p, phase="post", finding="witness")
    p.refresh_from_db()
    assert p.status == S.RESET and p.reset_at
    project.refresh_from_db()
    assert project.stage == Project.Stage.POST


def test_client_uuid_makes_uploads_idempotent(project):
    p = project.perpetuations.first()
    key = uuid.uuid4()
    first, created = record_visit(p, phase="pre", finding="found", ties=TWO_TIES, client_uuid=key)
    again, created_again = record_visit(
        p, phase="pre", finding="found", ties=TWO_TIES, client_uuid=str(key)
    )
    assert created and not created_again
    assert first.pk == again.pk
    assert FieldVisit.objects.count() == 1


def test_invalid_visits_are_rejected(project):
    p = project.perpetuations.first()
    with pytest.raises(LifecycleError):
        record_visit(p, phase="during", finding="found")
    with pytest.raises(LifecycleError):
        record_visit(p, phase="pre", finding="maybe")


# --------------------------------------------------------------------------- records and closing


def test_project_closes_only_after_post_construction_records(project, coordinator):
    send_perpetuation_request(project)
    reference_all(project)
    pre = add_corner_record(
        project, document=pdf(), perpetuations=list(project.perpetuations.all()), phase="pre"
    )
    assert pre.phase == CornerRecord.Phase.PRE
    with pytest.raises(LifecycleError, match="6 monuments still need"):
        close_project(project, actor=coordinator)

    reset_all(project)
    perps = list(project.perpetuations.order_by("monument__identifier"))
    add_corner_record(
        project, document=pdf("a.pdf"), perpetuations=perps[:3], county_number="CR 2027-0001"
    )
    project.refresh_from_db()
    assert project.stage == Project.Stage.POST
    assert len(close_blockers(project)) == 3
    with pytest.raises(LifecycleError, match="3 monuments still need"):
        close_project(project)

    add_corner_record(
        project, document=pdf("b.pdf"), perpetuations=perps[3:], county_number="CR 2027-0002"
    )
    project.refresh_from_db()
    assert project.stage == Project.Stage.READY
    assert set(project.perpetuations.values_list("status", flat=True)) == {S.FILED}
    close_project(project, actor=coordinator)
    project.refresh_from_db()
    assert project.is_closed and project.stage == Project.Stage.CLOSED
    assert project.closed_by == coordinator
    with pytest.raises(LifecycleError, match="already closed"):
        close_project(project)
    with pytest.raises(LifecycleError, match="closed"):
        record_visit(perps[0], phase="post", finding="reset")

    reopen_project(project, actor=coordinator)
    project.refresh_from_db()
    assert not project.is_closed and project.stage == Project.Stage.READY


def test_pre_record_marks_monuments_referenced(project):
    perps = list(project.perpetuations.all())
    add_corner_record(project, document=pdf(), perpetuations=perps, phase="pre")
    assert set(project.perpetuations.values_list("status", flat=True)) == {S.REFERENCED}


def test_record_validation(project, make_project):
    with pytest.raises(LifecycleError, match="at least one"):
        add_corner_record(project, document=pdf(), perpetuations=[])
    other = make_project(number="OTHER")
    match_project(other)
    with pytest.raises(LifecycleError, match="belong"):
        add_corner_record(
            project, document=pdf(), perpetuations=list(other.perpetuations.all()[:1])
        )


def test_exclusion_counts_as_done_and_can_be_restored(project):
    reference_all(project)
    perps = list(project.perpetuations.order_by("monument__identifier"))
    add_corner_record(project, document=pdf(), perpetuations=perps[:-1])
    with pytest.raises(LifecycleError, match="reason"):
        exclude_perpetuation(perps[-1], reason="  ")
    exclude_perpetuation(perps[-1], reason="Outside limits of work per sheet C-3")
    project.refresh_from_db()
    assert project.stage == Project.Stage.READY
    with pytest.raises(LifecycleError, match="filed"):
        exclude_perpetuation(perps[0], reason="no")
    restore_perpetuation(perps[-1])
    perps[-1].refresh_from_db()
    assert perps[-1].status == S.REFERENCED
    project.refresh_from_db()
    assert project.stage == Project.Stage.POST


def test_compute_stage_matrix(project):
    perps = list(project.perpetuations.all())
    assert compute_stage(project) == Project.Stage.IDENTIFIED
    Perpetuation.objects.filter(pk__in=[p.pk for p in perps]).update(status=S.REFERENCED)
    assert compute_stage(project) == Project.Stage.REFERENCED
    Perpetuation.objects.filter(pk=perps[0].pk).update(status=S.FILED)
    assert compute_stage(project) == Project.Stage.POST
    Perpetuation.objects.filter(pk__in=[p.pk for p in perps]).update(status=S.EXCLUDED)
    assert compute_stage(project) == Project.Stage.CLEAR


def test_monument_kind_helpers(monuments):
    m = monuments["M-0"]
    assert m.latitude == pytest.approx(at(0, 0).y)
    assert "google.com/maps" in m.maps_url
    assert str(m) == "M-0"
