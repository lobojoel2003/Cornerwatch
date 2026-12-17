"""A self-contained demo: the fictional town of Riverbend and its paving program.

Everything here is synthetic. Street names, monuments, engineers and corner
records are invented; dates are relative to the day the demo is loaded so the
countdowns always look current.
"""

from __future__ import annotations

import io
import json
import math
import random
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib.gis.geos import LineString, MultiLineString, Point, Polygon
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test.utils import override_settings
from django.utils import timezone

from monuments.geo import WGS84, work_zone
from monuments.models import ImportBatch, Monument, ReferenceFeature, ReferenceLayer
from projects import roles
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
    TieInput,
    add_corner_record,
    close_project,
    match_project,
    record_visit,
    send_perpetuation_request,
)

CENTER_LON, CENTER_LAT = -120.9620, 37.5520
UTM = 32610
BLOCK = 201.17  # one-eighth mile, in meters
NS_STREETS = ["Ash", "Birch", "Cedar", "Dogwood", "Elm", "Fir", "Grove", "Hazel", "Ivy", "Juniper"]
EW_STREETS = [f"{n}{'st' if n == 1 else 'nd' if n == 2 else 'rd' if n == 3 else 'th'}" for n in range(1, 11)]  # fmt: skip
BLVD_INDEX = 5  # the 6th east-west street is Riverbend Boulevard

ENGINEERS = [
    ("Dana Whitfield, PE", "dana.whitfield@riverbend.example"),
    ("Marcus Ochoa, PE", "marcus.ochoa@riverbend.example"),
    ("Priya Natarajan, PE", "priya.natarajan@riverbend.example"),
]
CONTRACTORS = ["Valley Paving Co.", "Delta Underground Inc.", "Granite Ridge Construction"]
SURVEYORS = ["J. Ruiz, PLS 9876", "K. Albright, PLS 8812", "T. Nguyen, PLS 9420"]
REFERENCE_MARKS = [
    "Lead and tack in top of curb",
    "Nail and washer in power pole",
    "Spike in back of walk",
    "Chiseled X in curb face",
    "Nail and tag in fence post",
    "Brass tag on light standard base",
]


@dataclass
class Grid:
    origin: Point  # UTM

    def xy(self, col: float, row: float) -> tuple[float, float]:
        return (self.origin.x + col * BLOCK, self.origin.y + row * BLOCK)

    def lonlat(self, col: float, row: float) -> Point:
        x, y = self.xy(col, row)
        return Point(x, y, srid=UTM).transform(WGS84, clone=True)

    def line(self, points: list[tuple[float, float]]) -> LineString:
        line = LineString([self.xy(c, r) for c, r in points], srid=UTM)
        return line.transform(WGS84, clone=True)

    def polygon(self, ring: list[tuple[float, float]]) -> Polygon:
        coords = [self.xy(c, r) for c, r in ring]
        coords.append(coords[0])
        return Polygon(coords, srid=UTM).transform(WGS84, clone=True)


def ew_name(row: int) -> str:
    return "Riverbend Blvd" if row == BLVD_INDEX else f"{EW_STREETS[row]} Ave"


def ns_name(col: int) -> str:
    return f"{NS_STREETS[col]} St"


def make_grid() -> Grid:
    center = Point(CENTER_LON, CENTER_LAT, srid=WGS84).transform(UTM, clone=True)
    half = (len(NS_STREETS) - 1) / 2 * BLOCK
    return Grid(Point(center.x - half, center.y - half, srid=UTM))


def river_points() -> list[tuple[float, float]]:
    return [(-1.2 + i * 0.25, -0.6 + 0.35 * math.sin(i / 3.2) + i * 0.012) for i in range(50)]


# ---------------------------------------------------------------------------
# Generated documents and photos
# ---------------------------------------------------------------------------


def _font(size: int):
    from PIL import ImageFont

    for name in ("DejaVuSans.ttf", "Arial.ttf", "LiberationSans-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def monument_photo(identifier: str, kind: str, seed: int) -> bytes:
    """A stylised photo of a monument in pavement (asphalt, disk, chalk arrow)."""
    from PIL import Image, ImageDraw, ImageFilter

    rng = random.Random(seed)
    w, h = 960, 720
    img = Image.new("RGB", (w, h), (78, 80, 84))
    px = img.load()
    for _ in range(26000):
        x, y = rng.randrange(w), rng.randrange(h)
        shade = rng.randint(50, 125)
        px[x, y] = (shade, shade, shade + rng.randint(-4, 4))
    img = img.filter(ImageFilter.GaussianBlur(0.8))
    draw = ImageDraw.Draw(img)
    cx, cy = w // 2 + rng.randint(-60, 60), h // 2 + rng.randint(-40, 40)
    if kind in ("street_well", "concrete"):
        draw.rectangle([cx - 150, cy - 150, cx + 150, cy + 150], fill=(150, 148, 140))
        draw.ellipse([cx - 120, cy - 120, cx + 120, cy + 120], fill=(42, 44, 46))
        draw.ellipse([cx - 112, cy - 112, cx + 112, cy + 112], fill=(98, 96, 90))
        draw.text((cx - 62, cy - 100), "MONUMENT", fill=(60, 60, 58), font=_font(24))
    radius = 46 if kind != "lead_tack" else 18
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=(196, 152, 66) if kind != "lead_tack" else (150, 150, 155),
        outline=(120, 86, 30),
        width=4,
    )
    draw.line([cx - 16, cy, cx + 16, cy], fill=(70, 50, 20), width=3)
    draw.line([cx, cy - 16, cx, cy + 16], fill=(70, 50, 20), width=3)
    ax, ay = cx + 190, cy + 120
    draw.line([ax, ay, cx + 70, cy + 40], fill=(235, 235, 220), width=7)
    draw.polygon([(cx + 62, cy + 34), (cx + 98, cy + 44), (cx + 80, cy + 66)], fill=(235, 235, 220))
    draw.text((ax - 40, ay + 10), identifier, fill=(240, 240, 228), font=_font(30))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=84)
    return out.getvalue()


def corner_record_pdf(number: str, project: Project, identifiers: list[str], phase: str) -> bytes:
    """A one-page corner record form rendered to PDF."""
    from PIL import Image, ImageDraw

    w, h = 1275, 1650  # US letter at 150 dpi
    img = Image.new("RGB", (w, h), "white")
    d = ImageDraw.Draw(img)
    title, body, small = _font(44), _font(26), _font(20)
    d.rectangle([60, 60, w - 60, h - 60], outline="black", width=3)
    d.text((90, 90), "CORNER RECORD", fill="black", font=title)
    d.text(
        (90, 150),
        "County of Riverbend - Office of the County Surveyor (demo)",
        fill="black",
        font=small,
    )
    d.text((w - 420, 96), f"Doc. No. {number}", fill="black", font=body)
    lines = [
        f"Project: {project.number} {project.name}",
        f"Phase: {'Post-construction reset' if phase == 'post' else 'Pre-construction references'}",
        f"Monuments: {', '.join(identifiers[:10])}{' ...' if len(identifiers) > 10 else ''}",
        "Business and Professions Code Sections 8771 and 8773",
        "",
        "Monuments were located and referenced prior to construction and",
        "reset in the surface of the new construction. Ties to reference",
        "marks are shown below.",
    ]
    for i, text in enumerate(lines):
        d.text((90, 240 + i * 44), text, fill="black", font=body)
    cx, cy = w // 2, 1000
    d.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], outline="black", width=3)
    for angle, dist in ((20, 250), (140, 200), (260, 230)):
        rad = math.radians(angle)
        ex, ey = cx + dist * math.cos(rad), cy - dist * math.sin(rad)
        d.line([cx, cy, ex, ey], fill="black", width=2)
        d.rectangle([ex - 8, ey - 8, ex + 8, ey + 8], outline="black", width=2)
    d.text((90, h - 220), "Surveyor: J. Ruiz, PLS 9876 (fictional)", fill="black", font=body)
    d.text(
        (90, h - 170),
        "This document was generated for the Cornerwatch demo.",
        fill="black",
        font=small,
    )
    out = io.BytesIO()
    img.save(out, "PDF", resolution=150)
    return out.getvalue()


# ---------------------------------------------------------------------------
# Loader
# ---------------------------------------------------------------------------


@contextmanager
def backdate(when: datetime):
    """Give every Event created inside the block the timestamp ``when``."""
    last = Event.objects.order_by("-id").values_list("id", flat=True).first() or 0
    yield
    Event.objects.filter(id__gt=last).update(created_at=when)


def _ensure_users(password: str):
    User = get_user_model()
    roles.ensure_roles()
    people = [
        ("coordinator", "Avery", "Brooks", roles.COORDINATOR, True),
        ("surveyor", "Jordan", "Ruiz", roles.SURVEYOR, False),
        ("viewer", "Sam", "Lee", roles.VIEWER, False),
    ]
    users = {}
    for username, first, last, role, staff in people:
        user, _ = User.objects.get_or_create(username=username)
        user.first_name, user.last_name = first, last
        user.email = f"{username}@riverbend.example"
        user.is_staff = staff
        user.set_password(password)
        user.save()
        user.groups.set([Group.objects.get(name=role)])
        users[username] = user
    return users


def _reference_layers(grid: Grid) -> None:
    n = len(NS_STREETS)
    streets, _ = ReferenceLayer.objects.update_or_create(
        name="Street centerlines",
        defaults={"color": "#b7c0c9", "sort_order": 1, "description": "Demo streets"},
    )
    streets.features.all().delete()
    features = []
    for col in range(n):
        line = grid.line([(col, -0.6), (col, n - 0.4)])
        features.append(ReferenceFeature(layer=streets, geom=line, label=ns_name(col)))
    for row in range(n):
        line = grid.line([(-0.6, row), (n - 0.4, row)])
        features.append(ReferenceFeature(layer=streets, geom=line, label=ew_name(row)))
    ReferenceFeature.objects.bulk_create(features)

    parcels, _ = ReferenceLayer.objects.update_or_create(
        name="Parcels",
        defaults={"color": "#d9dee3", "sort_order": 2, "description": "Demo parcels"},
    )
    parcels.features.all().delete()
    row_w = 22 / BLOCK / 2  # half right-of-way in grid units
    features = []
    apn = 100
    for col in range(n - 1):
        for row in range(n - 1):
            if row == BLVD_INDEX - 1 and col in (3, 4):
                continue  # Riverbend Park
            x0, x1 = col + row_w, col + 1 - row_w
            y0, y1 = row + row_w, row + 1 - row_w
            lots = 6
            for ya, yb in ((y0, (y0 + y1) / 2), ((y0 + y1) / 2, y1)):
                for k in range(lots):
                    xa = x0 + (x1 - x0) * k / lots
                    xb = x0 + (x1 - x0) * (k + 1) / lots
                    apn += 1
                    features.append(
                        ReferenceFeature(
                            layer=parcels,
                            geom=grid.polygon([(xa, ya), (xb, ya), (xb, yb), (xa, yb)]),
                            label=f"APN 041-{apn // 100:03d}-{apn % 100:03d}",
                        )
                    )
    ReferenceFeature.objects.bulk_create(features, batch_size=500)

    water, _ = ReferenceLayer.objects.update_or_create(
        name="Waterways",
        defaults={"color": "#7fb3d5", "sort_order": 0, "description": "Sandy Creek"},
    )
    water.features.all().delete()
    ReferenceFeature.objects.create(
        layer=water, geom=grid.line(river_points()), label="Sandy Creek"
    )
    park, _ = ReferenceLayer.objects.update_or_create(
        name="Parks", defaults={"color": "#9fd3a8", "sort_order": 3}
    )
    park.features.all().delete()
    ReferenceFeature.objects.create(
        layer=park,
        geom=grid.polygon(
            [(3 + row_w, BLVD_INDEX - 1 + row_w), (5 - row_w, BLVD_INDEX - 1 + row_w),
             (5 - row_w, BLVD_INDEX - row_w), (3 + row_w, BLVD_INDEX - row_w)]
        ),
        label="Riverbend Park",
    )  # fmt: skip


def _monuments(grid: Grid, rng: random.Random, batch: ImportBatch) -> dict[str, Monument]:
    n = len(NS_STREETS)
    created: dict[str, Monument] = {}

    def add(identifier, col, row, **values):
        jitter_c = rng.uniform(-0.004, 0.004)
        jitter_r = rng.uniform(-0.004, 0.004)
        values.setdefault("condition", Monument.Condition.UNKNOWN)
        monument, _ = Monument.objects.update_or_create(
            identifier=identifier,
            defaults={"geom": grid.lonlat(col + jitter_c, row + jitter_r), "import_batch": batch, **values},
        )  # fmt: skip
        created[identifier] = monument

    for col in range(n):
        for row in range(n):
            identifier = f"RB-{100 + col * 10 + row:04d}"
            kind = rng.choice(["street_well", "street_well", "brass_disk", "concrete"])
            visited = None
            condition = Monument.Condition.UNKNOWN
            if rng.random() < 0.55:
                visited = date(rng.randint(1987, 2023), rng.randint(1, 12), rng.randint(1, 28))
                condition = rng.choice(
                    [Monument.Condition.GOOD] * 6 + [Monument.Condition.DISTURBED]
                )
            add(
                identifier,
                col,
                row,
                kind=kind,
                corner_type="Centerline intersection",
                description=f"{ns_name(col)} and {ew_name(row)}. "
                + {
                    "street_well": "3\" brass disk in monument well, stamped RCE.",
                    "brass_disk": "Brass disk in concrete, flush with pavement.",
                    "concrete": "6\" concrete monument with punched brass cap.",
                }[kind],
                record_reference=f"Tract {3000 + col * 7 + row}; CR {1990 + (col + row) % 30}-{rng.randint(10, 900):04d}",
                condition=condition,
                last_visited=visited,
            )  # fmt: skip
    # Mid-block centerline points (curve and line points)
    k = 0
    for col in range(n):
        for row in range(n - 1):
            if rng.random() < 0.28:
                k += 1
                add(
                    f"RB-L{k:03d}",
                    col,
                    row + 0.5,
                    kind=rng.choice(["lead_tack", "brass_disk"]),
                    corner_type="Centerline line point",
                    description=f"{ns_name(col)}, mid-block between {ew_name(row)} and {ew_name(row + 1)}.",
                    record_reference=f"RS {rng.randint(10, 40)}-{rng.randint(1, 99):02d}",
                )  # fmt: skip
    # PLSS corners: four section/quarter corners not visited since the 1980s.
    for i, (col, row, label) in enumerate(
        [(0, 0, "Section corner"), (n - 1, 0, "Quarter corner"),
         (0, n - 1, "Quarter corner"), (n - 1, n - 1, "Section corner")]
    ):  # fmt: skip
        add(
            f"PLSS-T3S-R9E-{i + 1}",
            col - 0.02,
            row + 0.02,
            kind=Monument.Kind.STONE if i % 2 == 0 else Monument.Kind.BRASS_DISK,
            corner_type=label,
            description=f"{label}, T3S R9E MDM. Stone with 1984 BLM brass cap reference.",
            record_reference="BLM plat 1879; CR 1985-0031",
            priority=True,
            last_visited=date(1985, rng.randint(1, 12), rng.randint(1, 28)),
            condition=Monument.Condition.GOOD,
        )
    # Property corners at block corners, just off the right-of-way.
    k = 0
    for col in range(n - 1):
        for row in range(n - 1):
            if rng.random() < 0.22:
                k += 1
                add(
                    f"RB-P{k:03d}",
                    col + 0.07,
                    row + 0.07,
                    kind=rng.choice(["rebar", "iron_pipe", "lead_tack", "nail_tag"]),
                    corner_type="Property corner",
                    description=f"Block corner NE of {ns_name(col)} and {ew_name(row)}.",
                    record_reference=f"PM {rng.randint(1, 60)}-{rng.randint(1, 99):02d}",
                )  # fmt: skip
    return created


@dataclass
class DemoProject:
    number: str
    name: str
    kind: str
    path: list[tuple[float, float]] | None
    start: int | None  # days from today
    duration: int
    scenario: str
    fy: str = "FY 2026-27"
    point: tuple[float, float] | None = None


DEMO_PROJECTS = [
    DemoProject("CIP 26-101", "Elm St Overlay, 1st Ave to 6th Ave", "paving", [(4, 0), (4, 5)], 9, 30, "partial"),
    DemoProject("CIP 26-102", "Riverbend Blvd Rehabilitation", "reconstruction", [(1, 5), (8, 5)], 34, 90, "identified"),
    DemoProject("CIP 26-103", "3rd Ave Slurry Seal", "seal", [(0, 2), (6, 2)], 75, 14, "identified"),
    DemoProject("CIP 26-104", "Cedar St Water Main Replacement", "utility", [(2, 3), (2, 8)], -12, 60, "requested"),
    DemoProject("CIP 26-105", "7th Ave Overlay", "paving", [(5, 6), (9, 6)], 21, 21, "referenced"),
    DemoProject("CIP 26-106", "Hazel St Reconstruction", "reconstruction", [(7, 0), (7, 4)], -40, 75, "construction"),
    DemoProject("CIP 26-107", "Birch St Curb Ramps and Sidewalk", "concrete", [(1, 6), (1, 9)], -95, 45, "ready"),
    DemoProject("CIP 25-088", "Grove St Overlay", "paving", [(6, 7), (6, 9)], -210, 30, "closed", fy="FY 2025-26"),
    DemoProject("CIP 26-108", "9th Ave Sewer Rehabilitation", "utility", [(0, 8), (5, 8)], 120, 60, "identified"),
    DemoProject("CIP 26-109", "Fir St Chip Seal", "seal", [(5, 0), (5, 3)], None, 10, "identified"),
    DemoProject("CIP 26-110", "Ivy St Mill and Fill", "paving", [(8, 1), (8, 4)], 5, 20, "identified"),
    DemoProject("CIP 26-111", "Riverbend Park Storm Drain Inlet", "utility", None, 50, 10, "clear", point=(3.5, 4.5)),
]  # fmt: skip


def _visit_ties(rng: random.Random, count: int) -> list[TieInput]:
    marks = rng.sample(REFERENCE_MARKS, count)
    ties = []
    for mark in marks:
        bearing = (
            f"{rng.choice('NS')} {rng.randint(0, 89)}°{rng.randint(0, 59):02d}' {rng.choice('EW')}"
        )
        ties.append(
            TieInput(reference=mark, direction=bearing, distance_ft=round(rng.uniform(12, 85), 2))
        )
    return ties


def _photo(identifier: str, kind: str, seed: int) -> SimpleUploadedFile:
    return SimpleUploadedFile(
        f"{identifier}.jpg", monument_photo(identifier, kind, seed), content_type="image/jpeg"
    )


def _at(day: date, hour: int = 10) -> datetime:
    return timezone.make_aware(datetime.combine(day, time(hour, 15)))


def _reference(p: Perpetuation, rng, users, day: date, photos: bool = True) -> None:
    with backdate(_at(day, rng.randint(8, 15))):
        record_visit(
            p,
            phase=FieldVisit.Phase.PRE,
            finding=FieldVisit.Finding.FOUND,
            visited_on=day,
            ties=_visit_ties(rng, rng.randint(2, 4)),
            photos=[_photo(p.monument.identifier, p.monument.kind, p.pk)] if photos else [],
            surveyor=users["surveyor"],
            surveyor_name=rng.choice(SURVEYORS),
            notes=rng.choice(["", "", "Cleaned well lid; disk legible.", "Traffic control by contractor."]),
        )  # fmt: skip


def _reset(p: Perpetuation, rng, users, day: date) -> None:
    with backdate(_at(day, rng.randint(8, 15))):
        record_visit(
            p,
            phase=FieldVisit.Phase.POST,
            finding=rng.choice([FieldVisit.Finding.RESET] * 3 + [FieldVisit.Finding.WITNESS]),
            visited_on=day,
            ties=_visit_ties(rng, 2),
            photos=[_photo(p.monument.identifier, p.monument.kind, p.pk + 7)],
            surveyor=users["surveyor"],
            surveyor_name=rng.choice(SURVEYORS),
        )


def _file_record(
    project: Project, perps: list[Perpetuation], phase: str, day: date, seq: int, users
) -> None:
    number = f"CR {day.year}-{seq:04d}"
    pdf = corner_record_pdf(number, project, [p.monument.identifier for p in perps], phase)
    with backdate(_at(day, 16)):
        add_corner_record(
            project,
            document=SimpleUploadedFile(f"{number.replace(' ', '_')}.pdf", pdf, content_type="application/pdf"),
            perpetuations=perps,
            phase=phase,
            county_number=number,
            filed_on=day,
            surveyor_name="J. Ruiz",
            license_number="PLS 9876",
            actor=users["coordinator"],
        )  # fmt: skip


def _request(project: Project, day: date, users) -> None:
    with backdate(_at(day, 9)):
        req = send_perpetuation_request(project, actor=users["coordinator"])
    PerpetuationRequest.objects.filter(pk=req.pk).update(sent_at=_at(day, 9))


@transaction.atomic
def load_demo(password: str = "cornerwatch-demo", seed: int = 2026, reset: bool = False) -> dict:
    rng = random.Random(seed)
    today = timezone.localdate()
    if reset:
        Project.objects.all().delete()
        Monument.objects.all().delete()
        ReferenceLayer.objects.all().delete()
        Event.objects.all().delete()
        ImportBatch.objects.all().delete()
    # Loading again replaces the demo's own projects so every scenario starts fresh.
    Project.objects.filter(number__in=[spec.number for spec in DEMO_PROJECTS]).delete()
    ImportBatch.objects.filter(
        source_name__in=["riverbend_monuments.geojson", "paving_program_fy2026-27.geojson"]
    ).delete()
    users = _ensure_users(password)
    grid = make_grid()
    _reference_layers(grid)

    batch = ImportBatch.objects.create(
        kind=ImportBatch.Kind.MONUMENTS,
        source_name="riverbend_monuments.geojson",
        source_format=ImportBatch.Format.GEOJSON,
        imported_by=users["coordinator"],
        finished_at=timezone.now(),
    )
    monuments = _monuments(grid, rng, batch)
    batch.total_rows = batch.created_count = len(monuments)
    batch.save()

    pbatch = ImportBatch.objects.create(
        kind=ImportBatch.Kind.PROJECTS,
        source_name="paving_program_fy2026-27.geojson",
        source_format=ImportBatch.Format.GEOJSON,
        imported_by=users["coordinator"],
        total_rows=len(DEMO_PROJECTS),
        created_count=len(DEMO_PROJECTS),
        finished_at=timezone.now(),
    )
    record_seq = 100
    with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
        for i, spec in enumerate(DEMO_PROJECTS):
            engineer = ENGINEERS[i % len(ENGINEERS)]
            source = grid.lonlat(*spec.point) if spec.point else grid.line(spec.path)
            zone = work_zone(source, 30, 50)
            start = today + timedelta(days=spec.start) if spec.start is not None else None
            project, _ = Project.objects.update_or_create(
                number=spec.number,
                defaults={
                    "name": spec.name,
                    "kind": spec.kind,
                    "description": f"{Project.Kind(spec.kind).label} - {spec.name}.",
                    "agency": "Riverbend Public Works - Streets",
                    "fiscal_year": spec.fy,
                    "engineer_name": engineer[0],
                    "engineer_email": engineer[1],
                    "contractor": CONTRACTORS[i % len(CONTRACTORS)] if spec.start is not None and spec.start < 40 else "",
                    "start_date": start,
                    "end_date": start + timedelta(days=spec.duration) if start else None,
                    "geom": zone,
                    "source_geom": source,
                    "import_batch": pbatch,
                    "closed_at": None,
                },
            )  # fmt: skip
            imported_on = today - timedelta(days=150 if spec.scenario == "closed" else 60)
            with backdate(_at(imported_on, 8)):
                Event.objects.create(
                    project=project,
                    kind=Event.Kind.IMPORTED,
                    message=f"Imported from {pbatch.source_name}",
                    actor=users["coordinator"],
                )
                match_project(project, actor=users["coordinator"])
            perps = list(
                project.perpetuations.select_related("monument").order_by("monument__identifier")
            )
            _apply_scenario(project, spec, perps, rng, users, today, start, record_seq)
            record_seq += 10

    return {
        "monuments": Monument.objects.count(),
        "projects": Project.objects.count(),
        "perpetuations": Perpetuation.objects.count(),
        "photos": FieldPhoto.objects.count(),
        "records": CornerRecord.objects.count(),
        "users": sorted(users),
    }


def _apply_scenario(project, spec, perps, rng, users, today, start, seq) -> None:
    scenario = spec.scenario
    if scenario in ("identified", "clear") or not perps:
        return
    request_day = (start or today) - timedelta(days=rng.randint(45, 70))
    request_day = min(request_day, today - timedelta(days=3))
    _request(project, request_day, users)
    if scenario == "requested":
        return
    ref_day = min(request_day + timedelta(days=rng.randint(10, 25)), today - timedelta(days=1))
    if scenario == "partial":
        for p in perps[: max(1, len(perps) // 2)]:
            _reference(p, rng, users, ref_day)
        _ack(project, request_day + timedelta(days=2))
        return
    for p in perps:
        _reference(p, rng, users, ref_day)
    _file_record(project, perps, CornerRecord.Phase.PRE, ref_day + timedelta(days=4), seq, users)
    _ack(project, request_day + timedelta(days=3))
    if scenario == "referenced":
        return
    reset_day = min(start + timedelta(days=spec.duration // 2), today - timedelta(days=1))
    if scenario == "construction":
        done = perps[: len(perps) // 2]
        for p in done:
            _reset(p, rng, users, reset_day)
        filed = done[: max(1, len(done) // 2)]
        for p in filed:
            p.refresh_from_db()
        _file_record(
            project, filed, CornerRecord.Phase.POST, reset_day + timedelta(days=6), seq + 1, users
        )
        return
    for p in perps:
        _reset(p, rng, users, reset_day)
    for p in perps:
        p.refresh_from_db()
    _file_record(
        project, perps, CornerRecord.Phase.POST, reset_day + timedelta(days=9), seq + 1, users
    )
    if scenario == "closed":
        with backdate(_at(reset_day + timedelta(days=12), 11)):
            close_project(project, actor=users["coordinator"])
        Project.objects.filter(pk=project.pk).update(
            closed_at=_at(reset_day + timedelta(days=12), 11)
        )


def _ack(project: Project, day: date) -> None:
    req = project.requests.order_by("sent_at").first()
    if req and not req.acknowledged_at:
        with backdate(_at(day, 14)):
            from projects.services import acknowledge_request

            acknowledge_request(req, name=req.recipient_name, note="Surveyor scheduled; thanks.")
        PerpetuationRequest.objects.filter(pk=req.pk).update(acknowledged_at=_at(day, 14))


# ---------------------------------------------------------------------------
# Sample import files
# ---------------------------------------------------------------------------


def write_samples(directory: Path, seed: int = 2026) -> list[Path]:
    """Write sample monument and paving-list files that exercise every importer."""
    directory.mkdir(parents=True, exist_ok=True)
    grid = make_grid()
    rng = random.Random(seed)
    written = []

    monuments = []
    for col in range(len(NS_STREETS)):
        for row in range(len(EW_STREETS)):
            pt = grid.lonlat(col + rng.uniform(-0.004, 0.004), row + rng.uniform(-0.004, 0.004))
            monuments.append(
                {
                    "PT_NUM": f"RB-{100 + col * 10 + row:04d}",
                    "MON_TYPE": rng.choice(["3in brass disk in well", "Brass disk in conc", "6in conc mon"]),
                    "CORNER": "Centerline intersection",
                    "DESCR": f"{ns_name(col)} and {ew_name(row)}",
                    "RECORD": f"Tract {3000 + col * 7 + row}",
                    "LAST_VISIT": f"{rng.randint(1987, 2023)}-0{rng.randint(1, 9)}-1{rng.randint(0, 9)}",
                    "lon": round(pt.x, 7),
                    "lat": round(pt.y, 7),
                }
            )  # fmt: skip

    geojson_path = directory / "riverbend_monuments.geojson"
    geojson_path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [m["lon"], m["lat"]]},
                        "properties": {k: v for k, v in m.items() if k not in ("lon", "lat")},
                    }
                    for m in monuments
                ],
            },
            indent=1,
        )
    )
    written.append(geojson_path)

    csv_path = directory / "riverbend_monuments.csv"
    header = list(monuments[0].keys())
    lines = [",".join(header)]
    for m in monuments:
        lines.append(",".join(f'"{m[h]}"' if isinstance(m[h], str) else str(m[h]) for h in header))
    csv_path.write_text("\n".join(lines) + "\n")
    written.append(csv_path)

    projected_path = directory / "riverbend_monuments_ca_zone3.csv"
    lines = ["POINT_ID,TYPE,EASTING_FT,NORTHING_FT,REMARKS"]
    for m in monuments[:40]:
        pt = Point(m["lon"], m["lat"], srid=WGS84).transform(2227, clone=True)
        lines.append(f'{m["PT_NUM"]},"{m["MON_TYPE"]}",{pt.x:.3f},{pt.y:.3f},"{m["DESCR"]}"')
    projected_path.write_text("\n".join(lines) + "\n")
    written.append(projected_path)

    paving = []
    for index, spec in enumerate(DEMO_PROJECTS):
        if not spec.path:
            continue
        # Split each project into per-block segments, the way paving lists usually are.
        (c0, r0), (c1, r1) = spec.path
        steps = int(max(abs(c1 - c0), abs(r1 - r0)))
        engineer = ENGINEERS[index % len(ENGINEERS)]
        start = (date(2027, 2, 1) + timedelta(days=19 * index)).isoformat()
        for s in range(steps):
            a = (c0 + (c1 - c0) * s / steps, r0 + (r1 - r0) * s / steps)
            b = (c0 + (c1 - c0) * (s + 1) / steps, r0 + (r1 - r0) * (s + 1) / steps)
            seg = grid.line([a, b])
            paving.append(
                {
                    "CIP_NO": spec.number,
                    "PROJECT": spec.name,
                    "TREATMENT": Project.Kind(spec.kind).label,
                    "SEGMENT": f"Segment {s + 1} of {steps}",
                    "FY": spec.fy,
                    "ENGINEER": engineer[0],
                    "ENG_EMAIL": engineer[1],
                    "START_DATE": start,
                    "coords": [list(c) for c in seg.coords],
                }
            )

    paving_geojson = directory / "paving_program_fy2026-27.geojson"
    paving_geojson.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [
                    {
                        "type": "Feature",
                        "geometry": {"type": "LineString", "coordinates": [[round(x, 7), round(y, 7)] for x, y in p["coords"]]},
                        "properties": {k: v for k, v in p.items() if k != "coords"},
                    }
                    for p in paving
                ],
            },
            indent=1,
        )
    )  # fmt: skip
    written.append(paving_geojson)

    paving_csv = directory / "paving_program_fy2026-27.csv"
    header = [
        "CIP_NO",
        "PROJECT",
        "TREATMENT",
        "SEGMENT",
        "FY",
        "ENGINEER",
        "ENG_EMAIL",
        "START_DATE",
        "wkt",
    ]
    rows = [",".join(header)]
    for p in paving:
        line = MultiLineString(LineString([(round(x, 7), round(y, 7)) for x, y in p["coords"]]))
        values = {**p, "wkt": line.wkt}
        rows.append(",".join(f'"{values[h]}"' for h in header))
    paving_csv.write_text("\n".join(rows) + "\n")
    written.append(paving_csv)
    return written
