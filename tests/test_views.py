import json
import math
import uuid

import pytest
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from monuments.models import ImportBatch, Monument, ReferenceLayer
from projects.emails import ack_token
from projects.models import CornerRecord, FieldVisit, Perpetuation, Project
from projects.services import add_corner_record, record_visit, send_perpetuation_request
from tests.conftest import SAMPLES
from tests.test_lifecycle import TWO_TIES, jpeg, pdf

pytestmark = pytest.mark.django_db
S = Perpetuation.Status


# --------------------------------------------------------------------------- public endpoints


def test_healthz_and_version(client):
    health = client.get("/healthz").json()
    assert health["status"] == "ok" and health["postgis"]
    version = client.get("/version.json").json()
    assert version["version"] and version["label"].startswith("v")


def test_service_worker_and_manifest(client):
    sw = client.get("/sw.js")
    assert sw["Content-Type"].startswith("application/javascript")
    assert sw["Service-Worker-Allowed"] == "/"
    assert b"cornerwatch-shell-" in sw.content
    manifest = client.get("/manifest.webmanifest")
    assert json.loads(manifest.content)["name"] == "Cornerwatch"
    assert client.get("/offline/").status_code == 200


@pytest.mark.parametrize(
    "url",
    [
        "/",
        "/map/",
        "/projects/",
        "/monuments/",
        "/import/",
        "/api/projects.geojson",
        "/tiles/monuments/0/0/0.pbf",
    ],
)
def test_pages_require_login(client, url):
    response = client.get(url)
    assert response.status_code == 302
    assert response["Location"].startswith(reverse("login"))


def test_login_page(client):
    assert client.get(reverse("login")).status_code == 200


# --------------------------------------------------------------------------- pages


def test_main_pages_render(coord_client, project, monuments):
    send_perpetuation_request(project)
    for url in [
        "/",
        "/map/",
        "/projects/",
        "/projects/?closed=1&q=CIP&stage=requested",
        f"/projects/{project.pk}/",
        f"/projects/{project.pk}/edit/",
        f"/projects/{project.pk}/request/",
        f"/projects/{project.pk}/records/new/",
        f"/projects/{project.pk}/field/",
        "/monuments/",
        "/monuments/?q=M-&at_risk=1&condition=unknown",
        f"/monuments/{monuments['M-1'].pk}/",
        "/import/",
    ]:
        response = coord_client.get(url)
        assert response.status_code == 200, url


def test_dashboard_counts(coord_client, project):
    response = coord_client.get("/")
    assert response.context["kpis"]["monuments"] == 7
    assert response.context["kpis"]["at_risk"] == 6
    assert b"Needs a perpetuation request" in response.content


def test_projects_geojson(coord_client, project):
    data = coord_client.get("/api/projects.geojson").json()
    feature = data["features"][0]
    props = feature["properties"]
    assert feature["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert props["total"] == 6 and props["waiting"] == 6
    assert props["urgency"] == "warning"
    assert props["countdown"] == "Starts in 30 days"
    assert len(props["bbox"]) == 4


def test_project_geojson_includes_monuments(coord_client, project):
    data = coord_client.get(f"/api/projects/{project.pk}.geojson").json()
    roles = [f["properties"]["role"] for f in data["features"]]
    assert roles.count("zone") == 1 and roles.count("monument") == 6


def tile_for(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 2**z
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return x, y


def test_vector_tiles(coord_client, project, monuments):
    m = monuments["M-0"].geom
    x, y = tile_for(m.x, m.y, 14)
    response = coord_client.get(f"/tiles/monuments/14/{x}/{y}.pbf")
    assert response.status_code == 200
    assert response["Content-Type"] == "application/vnd.mapbox-vector-tile"
    assert len(response.content) > 50
    assert b"monuments" in response.content
    empty = coord_client.get("/tiles/monuments/14/0/0.pbf")
    assert empty.status_code == 200 and empty.content == b""
    assert coord_client.get("/tiles/monuments/3/99/0.pbf").status_code == 404
    assert coord_client.get("/tiles/secret/1/0/0.pbf").status_code == 404
    assert coord_client.get(f"/tiles/reference/14/{x}/{y}.pbf").status_code == 200


def test_exports(coord_client, project):
    csv_response = coord_client.get(f"/projects/{project.pk}/monuments.csv")
    assert csv_response["Content-Type"] == "text/csv"
    assert csv_response.content.decode().count("\n") == 7
    geo = coord_client.get(f"/projects/{project.pk}/monuments.geojson")
    assert len(json.loads(geo.content)["features"]) == 6


# --------------------------------------------------------------------------- actions


def test_edit_project(coord_client, project):
    response = coord_client.post(
        f"/projects/{project.pk}/edit/",
        {
            "name": "Renamed",
            "kind": "paving",
            "engineer_email": "new@example.test",
            "start_date": "2027-03-01",
            "end_date": "2027-02-01",
        },
    )
    assert response.status_code == 200
    assert "before the start date" in response.content.decode()
    response = coord_client.post(
        f"/projects/{project.pk}/edit/",
        {
            "name": "Renamed",
            "kind": "paving",
            "engineer_email": "new@example.test",
            "start_date": "2027-03-01",
        },
    )
    assert response.status_code == 302
    project.refresh_from_db()
    assert project.name == "Renamed" and project.engineer_email == "new@example.test"


def test_send_request_view(coord_client, project):
    response = coord_client.post(
        f"/projects/{project.pk}/request/",
        {
            "recipient_email": "pe@example.test",
            "recipient_name": "Pat",
            "cc": "a@example.test; b@example.test",
            "note": "",
        },
    )
    assert response.status_code == 302
    assert len(mail.outbox) == 1 and mail.outbox[0].cc == ["a@example.test", "b@example.test"]
    assert project.requests.count() == 1
    bad = coord_client.post(
        f"/projects/{project.pk}/request/", {"recipient_email": "pe@example.test", "cc": "nope"}
    )
    assert "not a valid email" in bad.content.decode()


def test_acknowledgment_page_is_public(client, project):
    request = send_perpetuation_request(project)
    url = reverse("request-ack", args=[ack_token(request)])
    page = client.get(url)
    assert page.status_code == 200 and b"Acknowledge request" in page.content
    response = client.post(url, {"name": "Pat Engineer", "note": "On it"})
    assert response.status_code == 302
    request.refresh_from_db()
    assert request.acknowledged_by == "Pat Engineer"
    assert b"Acknowledged by Pat Engineer" in client.get(url).content
    assert client.get("/ack/not-a-token/").status_code == 400


def test_visit_api_json_flow(client, surveyor, project):
    client.force_login(surveyor)
    p = project.perpetuations.get(monument__identifier="M-1")
    url = reverse("visit-create", args=[p.pk])
    key = str(uuid.uuid4())
    data = {
        "phase": "pre",
        "finding": "found",
        "visited_on": "2026-12-01",
        "client_uuid": key,
        "tie_reference": ["Lead and tack", "Nail in pole", ""],
        "tie_direction": ["N 10° E", "", ""],
        "tie_distance": ["21.35", "40.2'", ""],
        "photos": [jpeg()],
    }
    response = client.post(url, data, HTTP_ACCEPT="application/json")
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "referenced" and body["ties"] == 2 and body["photos"] == 1
    again = client.post(url, {**data, "photos": [jpeg()]}, HTTP_ACCEPT="application/json")
    assert again.status_code == 200 and again.json()["created"] is False
    assert FieldVisit.objects.count() == 1


def test_visit_api_accepts_json_ties_and_html_fallback(client, surveyor, project):
    client.force_login(surveyor)
    p = project.perpetuations.get(monument__identifier="M-2")
    url = reverse("visit-create", args=[p.pk])
    ties = json.dumps(
        [{"reference": "Spike", "distance_ft": "12.5"}, {"reference": "Tag", "distance_ft": 30}]
    )
    response = client.post(url, {"phase": "pre", "finding": "found", "ties": ties})
    assert response.status_code == 302
    assert response["Location"].endswith(f"#m{p.pk}")
    p.refresh_from_db()
    assert p.status == S.REFERENCED


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (
            {"phase": "pre", "finding": "found", "tie_reference": ["Curb"], "tie_distance": [""]},
            "needs a reference mark and a distance",
        ),
        (
            {
                "phase": "pre",
                "finding": "found",
                "tie_reference": ["Curb"],
                "tie_distance": ["far"],
            },
            "is not a distance",
        ),
        (
            {"phase": "pre", "finding": "found", "tie_reference": ["Curb"], "tie_distance": ["-3"]},
            "positive",
        ),
        ({"phase": "pre", "finding": "found", "ties": "{bad"}, "could not be read"),
        ({"phase": "soon", "finding": "found"}, "phase"),
    ],
)
def test_visit_api_validation(client, surveyor, project, payload, message):
    client.force_login(surveyor)
    p = project.perpetuations.first()
    response = client.post(
        reverse("visit-create", args=[p.pk]), payload, HTTP_ACCEPT="application/json"
    )
    assert response.status_code == 400
    assert message.lower() in json.dumps(response.json()).lower()


def test_visit_rejects_non_images(client, surveyor, project):
    client.force_login(surveyor)
    p = project.perpetuations.first()
    bad = SimpleUploadedFile("notes.exe", b"MZ", content_type="application/octet-stream")
    response = client.post(
        reverse("visit-create", args=[p.pk]),
        {"phase": "pre", "finding": "found", "photos": [bad]},
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 400


def test_viewers_cannot_record_or_import(client, viewer, project):
    client.force_login(viewer)
    p = project.perpetuations.first()
    response = client.post(
        reverse("visit-create", args=[p.pk]),
        {"phase": "pre", "finding": "found"},
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 403
    assert (
        client.post(
            reverse("visit-create", args=[p.pk]), {"phase": "pre", "finding": "found"}
        ).status_code
        == 302
    )
    assert client.get("/import/").status_code == 403
    assert client.get(f"/projects/{project.pk}/request/").status_code == 403
    assert client.post(f"/projects/{project.pk}/close/").status_code == 403
    assert client.get(f"/projects/{project.pk}/").status_code == 200


def test_closed_project_rejects_visits(client, surveyor, project):
    client.force_login(surveyor)
    Project.objects.filter(pk=project.pk).update(closed_at="2026-01-01T00:00:00Z")
    p = project.perpetuations.first()
    response = client.post(
        reverse("visit-create", args=[p.pk]),
        {"phase": "pre", "finding": "found"},
        HTTP_ACCEPT="application/json",
    )
    assert response.status_code == 409


def test_record_upload_and_close(coord_client, project):
    for p in project.perpetuations.all():
        record_visit(p, phase="pre", finding="found", ties=TWO_TIES)
        record_visit(p, phase="post", finding="reset")
    blocked = coord_client.post(f"/projects/{project.pk}/close/", follow=True)
    assert "still need a post-construction corner record" in blocked.content.decode()

    ids = list(project.perpetuations.values_list("pk", flat=True))
    bad = coord_client.post(
        f"/projects/{project.pk}/records/new/",
        {"document": SimpleUploadedFile("x.docx", b"x"), "phase": "post", "perpetuations": ids},
    )
    assert "Upload a PDF" in bad.content.decode()
    response = coord_client.post(
        f"/projects/{project.pk}/records/new/",
        {
            "document": pdf(),
            "phase": "post",
            "county_number": "CR 2027-0101",
            "filed_on": "2027-04-01",
            "perpetuations": ids,
        },
        follow=True,
    )
    assert "ready to close" in response.content.decode()
    record = CornerRecord.objects.get()
    assert record.perpetuations.count() == 6

    # The uploaded document is served to signed-in users only.
    file_url = record.document.url
    assert file_url.startswith("/files/records/")
    assert coord_client.get(file_url).status_code == 200
    assert coord_client.get("/files/../settings.py").status_code == 404

    closed = coord_client.post(f"/projects/{project.pk}/close/", follow=True)
    assert "is closed" in closed.content.decode()
    project.refresh_from_db()
    assert project.is_closed
    coord_client.post(f"/projects/{project.pk}/reopen/")
    project.refresh_from_db()
    assert not project.is_closed


def test_protected_files_need_login(client, project):
    p = project.perpetuations.first()
    record = add_corner_record(project, document=pdf(), perpetuations=[p])
    assert client.get(record.document.url).status_code == 302


def test_exclude_and_restore_views(coord_client, project):
    p = project.perpetuations.first()
    coord_client.post(reverse("perpetuation-exclude", args=[p.pk]), {"reason": ""})
    p.refresh_from_db()
    assert p.status == S.IDENTIFIED
    coord_client.post(reverse("perpetuation-exclude", args=[p.pk]), {"reason": "Outside limits"})
    p.refresh_from_db()
    assert p.status == S.EXCLUDED
    coord_client.post(reverse("perpetuation-restore", args=[p.pk]))
    p.refresh_from_db()
    assert p.status == S.IDENTIFIED


def test_rematch_view(coord_client, project):
    response = coord_client.post(f"/projects/{project.pk}/rematch/", follow=True)
    assert "6 monuments in the work zone" in response.content.decode()


def test_import_view_monuments_and_projects(coord_client):
    with open(SAMPLES / "riverbend_monuments.geojson", "rb") as handle:
        response = coord_client.post("/import/", {"kind": "monuments", "file": handle})
    assert response.status_code == 302
    assert Monument.objects.count() == 100
    with open(SAMPLES / "paving_program_fy2026-27.csv", "rb") as handle:
        response = coord_client.post(
            "/import/",
            {"kind": "projects", "file": handle, "fiscal_year": "FY 2026-27"},
            follow=True,
        )
    assert "monuments now linked" in response.content.decode()
    assert Project.objects.count() == 11
    assert Perpetuation.objects.count() > 30
    batch = ImportBatch.objects.filter(kind="projects").get()
    assert coord_client.get(batch.get_absolute_url()).status_code == 200


def test_import_view_errors(coord_client, tmp_path):
    bad = SimpleUploadedFile("data.xlsx", b"x")
    response = coord_client.post("/import/", {"kind": "monuments", "file": bad})
    assert "Upload a .zip shapefile" in response.content.decode()
    broken = SimpleUploadedFile("data.geojson", b"{oops")
    response = coord_client.post("/import/", {"kind": "monuments", "file": broken})
    assert "not valid JSON" in response.content.decode()
    layer = SimpleUploadedFile("data.geojson", b'{"type":"FeatureCollection","features":[]}')
    response = coord_client.post("/import/", {"kind": "reference", "file": layer})
    assert "Name the reference layer" in response.content.decode()


def test_reference_layer_toggle_and_delete(coord_client):
    layer = ReferenceLayer.objects.create(name="Streets")
    coord_client.post(reverse("layer-toggle", args=[layer.pk]))
    layer.refresh_from_db()
    assert layer.visible is False
    coord_client.post(reverse("layer-delete", args=[layer.pk]))
    assert not ReferenceLayer.objects.exists()
