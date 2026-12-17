from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.gis.geos import LineString, Point
from django.utils import timezone

from monuments.geo import WGS84, work_zone
from monuments.models import Monument
from projects import roles
from projects.models import Project
from projects.services import match_project

ORIGIN = (-120.9620, 37.5520)
UTM = 32610
SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def at(east_m: float, north_m: float) -> Point:
    """A WGS 84 point offset from ORIGIN by metres east and north."""
    base = Point(*ORIGIN, srid=WGS84).transform(UTM, clone=True)
    return Point(base.x + east_m, base.y + north_m, srid=UTM).transform(WGS84, clone=True)


def line(*points_m: tuple[float, float]) -> LineString:
    pts = [at(e, n) for e, n in points_m]
    return LineString([p.coords for p in pts], srid=WGS84)


@pytest.fixture
def make_user(db):
    def factory(username: str, role: str | None = None, **extra):
        roles.ensure_roles()
        user = get_user_model().objects.create_user(
            username=username, password="pw-for-tests", first_name=username.title(), **extra
        )
        if role:
            user.groups.add(Group.objects.get(name=role))
        return user

    return factory


@pytest.fixture
def coordinator(make_user):
    return make_user("coord", roles.COORDINATOR, email="coord@example.test")


@pytest.fixture
def surveyor(make_user):
    return make_user("surv", roles.SURVEYOR)


@pytest.fixture
def viewer(make_user):
    return make_user("view", roles.VIEWER)


@pytest.fixture
def coord_client(client, coordinator):
    client.force_login(coordinator)
    return client


@pytest.fixture
def monuments(db):
    """Five monuments along an east-west street and two well away from it."""
    created = {}
    for i, east in enumerate([0, 100, 200, 300, 400]):
        created[f"M-{i}"] = Monument.objects.create(
            identifier=f"M-{i}", geom=at(east, 0), kind=Monument.Kind.BRASS_DISK
        )
    created["NEAR"] = Monument.objects.create(identifier="NEAR", geom=at(150, 12))  # 12 m off
    created["FAR"] = Monument.objects.create(identifier="FAR", geom=at(150, 300))
    return created


@pytest.fixture
def make_project(db):
    def factory(number="CIP 1", geometry=None, start_in=30, engineer_email="pe@example.test", **kw):
        geometry = geometry or line((-20, 0), (420, 0))
        project = Project.objects.create(
            number=number,
            name=kw.pop("name", f"Project {number}"),
            geom=work_zone(geometry, 30, 50),
            source_geom=geometry,
            start_date=timezone.localdate() + timedelta(days=start_in)
            if start_in is not None
            else None,
            engineer_name="Pat Engineer",
            engineer_email=engineer_email,
            **kw,
        )
        return project

    return factory


@pytest.fixture
def project(make_project, monuments):
    p = make_project()
    match_project(p)
    p.refresh_from_db()
    return p


def geojson_file(tmp_path: Path, name: str, features: list[dict]) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    return path
