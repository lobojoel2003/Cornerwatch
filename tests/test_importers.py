import zipfile
from datetime import date

import pytest

from monuments.importers import (
    MONUMENT_ALIASES,
    FieldMapper,
    ImportError_,
    classify,
    import_monuments,
    import_projects,
    import_reference_layer,
    parse_bool,
    parse_date,
    parse_mapping,
)
from monuments.models import ImportBatch, Monument, ReferenceLayer
from projects.models import Project
from projects.services import close_project
from tests.conftest import SAMPLES, at, geojson_file, line

pytestmark = pytest.mark.django_db


def point_feature(identifier, point, **props):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [point.x, point.y]},
        "properties": {"PT_NUM": identifier, **props},
    }


# --------------------------------------------------------------------------- parsing


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-03-01", date(2026, 3, 1)),
        ("3/1/2026", date(2026, 3, 1)),
        ("03/01/26", date(2026, 3, 1)),
        ("2026/03/01", date(2026, 3, 1)),
        ("Mar 1, 2026", date(2026, 3, 1)),
        ("2026-03-01T08:00:00", date(2026, 3, 1)),
        (date(2026, 3, 1), date(2026, 3, 1)),
        ("", None),
        (None, None),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value) == expected


def test_parse_date_rejects_garbage():
    with pytest.raises(ValueError, match="Unrecognised date"):
        parse_date("next tuesday")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("Y", True), ("yes", True), (1, True), ("0", False), (None, False), ("", False)],
)
def test_parse_bool(value, expected):
    assert parse_bool(value) is expected


def test_parse_mapping_accepts_lines_and_lists():
    assert parse_mapping("identifier=PT\nkind = TYPE\n\nbad") == {
        "identifier": "PT",
        "kind": "TYPE",
    }
    assert parse_mapping(["number=CIP"]) == {"number": "CIP"}
    assert parse_mapping(None) == {}


def test_classify_monument_kinds():
    from monuments.importers import _MONUMENT_KIND_WORDS

    assert classify("3in brass disk in well", _MONUMENT_KIND_WORDS, "other") == "street_well"
    assert classify("Brass disk in conc", _MONUMENT_KIND_WORDS, "other") == "brass_disk"
    assert classify("1/2in rebar w/ cap", _MONUMENT_KIND_WORDS, "other") == "rebar"
    assert classify("L&T in curb", _MONUMENT_KIND_WORDS, "other") == "lead_tack"
    assert classify("mystery", _MONUMENT_KIND_WORDS, "other") == "other"


def test_field_mapper_prefers_explicit_mapping():
    mapper = FieldMapper(MONUMENT_ALIASES, {"identifier": "CODE"})
    resolved = mapper.resolve({"CODE": "A", "PT_NUM": "B", "Monument Type": "disk"})
    assert resolved["identifier"] == "CODE"
    assert resolved["kind"] == "Monument Type"


# --------------------------------------------------------------------------- monuments


def test_geojson_monuments_import_and_reimport(tmp_path):
    path = geojson_file(
        tmp_path,
        "mons.geojson",
        [
            point_feature(
                "A-1", at(0, 0), MON_TYPE="Brass disk", LAST_VISIT="1985-06-01", CONTROL="Y"
            ),
            point_feature("A-2", at(50, 0), MON_TYPE="rebar", COND="destroyed", EXTRA="kept"),
            point_feature("", at(60, 0)),
            point_feature("A-1", at(70, 0)),
        ],
    )
    result = import_monuments(path, mapping={"priority": "CONTROL", "condition": "COND"})
    assert (result.created, result.updated, result.skipped) == (2, 0, 2)
    messages = [e["message"] for e in result.errors]
    assert "Missing monument identifier." in messages
    assert "Duplicate identifier A-1." in messages
    a1 = Monument.objects.get(identifier="A-1")
    assert a1.kind == Monument.Kind.BRASS_DISK
    assert a1.priority is True
    assert a1.last_visited == date(1985, 6, 1)
    a2 = Monument.objects.get(identifier="A-2")
    assert a2.condition == Monument.Condition.DESTROYED
    assert a2.attributes["EXTRA"] == "kept"
    assert result.batch.kind == ImportBatch.Kind.MONUMENTS
    assert result.batch.source_format == ImportBatch.Format.GEOJSON

    again = import_monuments(path, mapping={"priority": "CONTROL"})
    assert (again.created, again.updated) == (0, 2)
    assert Monument.objects.count() == 2


def test_monuments_must_be_points(tmp_path):
    path = geojson_file(
        tmp_path,
        "lines.geojson",
        [
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [[0, 0], [1, 1]]},
                "properties": {"PT_NUM": "X"},
            }
        ],
    )
    result = import_monuments(path)
    assert result.created == 0
    assert "Expected a point" in result.errors[0]["message"]


def test_missing_identifier_column_is_a_file_error(tmp_path):
    path = geojson_file(
        tmp_path,
        "noid.geojson",
        [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0, 0]},
                "properties": {"foo": "bar"},
            }
        ],
    )
    with pytest.raises(ImportError_, match="identifier"):
        import_monuments(path)
    assert not ImportBatch.objects.exists()  # rolled back


def test_sample_csv_lonlat():
    result = import_monuments(SAMPLES / "riverbend_monuments.csv")
    assert result.created == 100
    assert result.skipped == 0
    m = Monument.objects.get(identifier="RB-0100")
    assert m.corner_type == "Centerline intersection"
    assert m.description == "Ash St and 1st Ave"
    assert -121 < m.geom.x < -120.9 and 37.5 < m.geom.y < 37.6


def test_sample_csv_state_plane_needs_srid():
    with pytest.raises(ImportError_, match="SRID"):
        import_monuments(SAMPLES / "riverbend_monuments_ca_zone3.csv")
    result = import_monuments(
        SAMPLES / "riverbend_monuments_ca_zone3.csv",
        srid=2227,
        mapping={"identifier": "POINT_ID", "x": "EASTING_FT", "y": "NORTHING_FT"},
    )
    assert result.created == 40
    # The projected file and the WGS 84 file describe the same points.
    m = Monument.objects.get(identifier="RB-0100")
    assert m.geom.x == pytest.approx(-120.9724703, abs=1e-6)
    assert m.geom.y == pytest.approx(37.544022, abs=1e-6)
    geojson_result = import_monuments(SAMPLES / "riverbend_monuments.geojson")
    assert geojson_result.updated == 40 and geojson_result.created == 60


def test_csv_xy_columns_in_degrees_are_detected(tmp_path):
    path = tmp_path / "xy.csv"
    path.write_text("ID,X,Y\nP1,-120.96,37.55\n")
    result = import_monuments(path)
    assert result.created == 1


def test_csv_bad_coordinates(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("id;lon;lat\nP1;abc;37.5\nP2;;\nP3;-500;37\nP4;-120.9;37.5\n")
    result = import_monuments(path)
    assert result.created == 1
    assert result.skipped == 3


def test_csv_without_coordinates(tmp_path):
    path = tmp_path / "none.csv"
    path.write_text("id,name\n1,a\n")
    with pytest.raises(ImportError_, match="Could not find coordinates"):
        import_monuments(path)


def test_shapefile_zip_import_uses_prj():
    shapefile = SAMPLES / "riverbend_monuments_shapefile.zip"
    result = import_monuments(shapefile)
    assert result.batch.source_format == ImportBatch.Format.SHAPEFILE
    assert result.created == 100
    m = Monument.objects.get(identifier="RB-0100")
    assert m.geom.x == pytest.approx(-120.9724703, abs=1e-5)
    assert m.geom.y == pytest.approx(37.544022, abs=1e-5)


def test_zip_without_shapefile(tmp_path):
    path = tmp_path / "empty.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("readme.txt", "nothing here")
    with pytest.raises(ImportError_, match=r"does not contain a \.shp"):
        import_monuments(path)


def test_zip_slip_is_refused(tmp_path):
    path = tmp_path / "evil.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("../../evil.shp", "x")
    with pytest.raises(ImportError_, match="outside the archive"):
        import_monuments(path)


def test_damaged_zip(tmp_path):
    path = tmp_path / "broken.zip"
    path.write_bytes(b"not a zip")
    with pytest.raises(ImportError_, match="damaged"):
        import_monuments(path)


def test_unsupported_extension(tmp_path):
    path = tmp_path / "data.xlsx"
    path.write_bytes(b"")
    with pytest.raises(ImportError_, match="Unsupported file type"):
        import_monuments(path)


def test_invalid_geojson(tmp_path):
    path = tmp_path / "bad.geojson"
    path.write_text("{not json")
    with pytest.raises(ImportError_, match="not valid JSON"):
        import_monuments(path)
    path.write_text('{"type": "Point", "coordinates": [0, 0]}')
    with pytest.raises(ImportError_, match="FeatureCollection"):
        import_monuments(path)


# --------------------------------------------------------------------------- projects


def test_sample_paving_list_merges_segments():
    result = import_projects(SAMPLES / "paving_program_fy2026-27.geojson")
    assert result.created == 11
    elm = Project.objects.get(number="CIP 26-101")
    assert elm.attributes["segments"] == 5
    assert elm.kind == Project.Kind.PAVING
    assert elm.engineer_email == "dana.whitfield@riverbend.example"
    assert elm.fiscal_year == "FY 2026-27"
    assert elm.start_date == date(2027, 2, 1)
    assert elm.geom.geom_type == "MultiPolygon"
    assert elm.source_geom is not None


def test_csv_paving_list_with_wkt_and_default_year(tmp_path):
    path = tmp_path / "list.csv"
    a, b, c = at(0, 0), at(100, 0), at(200, 0)
    path.write_text(
        "Project No,Street,Work Type,Start Date,End Date,Email,wkt\n"
        f'P-1,Main St,Overlay,3/1/2027,4/1/2027,pe@example.test,"LINESTRING ({a.x} {a.y}, {b.x} {b.y})"\n'
        f'P-1,Main St,Overlay,2/15/2027,5/1/2027,pe@example.test,"LINESTRING ({b.x} {b.y}, {c.x} {c.y})"\n'
        f'P-2,Oak St,Sewer replacement,,,not-an-email,"POINT ({a.x} {a.y})"\n'
        "P-3,Bad,Overlay,someday,,,POINT (0 0)\n"
    )
    result = import_projects(path, default_fiscal_year="FY 2026-27")
    assert result.created == 2
    assert result.skipped == 1
    p1 = Project.objects.get(number="P-1")
    assert p1.name == "Main St"
    assert p1.start_date == date(2027, 2, 15)  # earliest segment
    assert p1.end_date == date(2027, 5, 1)  # latest segment
    assert p1.fiscal_year == "FY 2026-27"
    p2 = Project.objects.get(number="P-2")
    assert p2.kind == Project.Kind.UTILITY
    assert p2.engineer_email == ""


def test_closed_projects_are_not_changed_by_reimport(tmp_path, make_project, monuments):
    project = make_project(number="P-9", geometry=line((5000, 0), (5100, 0)))
    close_project(project)
    a, b = at(0, 0), at(100, 0)
    path = tmp_path / "list.csv"
    path.write_text(f'number,name,wkt\nP-9,Renamed,"LINESTRING ({a.x} {a.y}, {b.x} {b.y})"\n')
    result = import_projects(path)
    assert result.created == result.updated == 0
    assert "closed" in result.errors[0]["message"]
    project.refresh_from_db()
    assert project.name != "Renamed"


def test_missing_project_number_column(tmp_path):
    path = geojson_file(
        tmp_path,
        "p.geojson",
        [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [0, 0]},
                "properties": {"street": "x"},
            }
        ],
    )
    with pytest.raises(ImportError_, match="project number"):
        import_projects(path)


# --------------------------------------------------------------------------- reference layers


def test_reference_layer_import_replace_and_append(tmp_path):
    features = [
        {
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [list(at(0, 0).coords), list(at(100, 0).coords)],
            },
            "properties": {"FULLNAME": "Main St"},
        },
        {"type": "Feature", "geometry": None, "properties": {"FULLNAME": "broken"}},
    ]
    path = geojson_file(tmp_path, "streets.geojson", features)
    result = import_reference_layer(path, "Streets", color="#123456")
    assert result.created == 1 and result.skipped == 1
    layer = ReferenceLayer.objects.get(name="Streets")
    assert layer.color == "#123456"
    assert layer.features.get().label == "Main St"
    import_reference_layer(path, "Streets", replace=False)
    assert layer.features.count() == 2
    import_reference_layer(path, "Streets")
    assert layer.features.count() == 1


def test_zip_bomb_guard(tmp_path, settings):
    settings.CORNERWATCH = {**settings.CORNERWATCH, "MAX_IMPORT_MB": 0}
    path = tmp_path / "big.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("big.shp", b"0" * 4096)
    with pytest.raises(ImportError_, match="expands"):
        import_monuments(path)
