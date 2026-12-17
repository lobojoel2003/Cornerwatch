import pytest
from django.contrib.gis.geos import GeometryCollection, MultiPolygon, Point, Polygon

from monuments.geo import (
    degree_pad,
    feet_to_meters,
    meters_to_feet,
    to_wgs84,
    utm_srid_for,
    work_zone,
)
from tests.conftest import UTM, at, line


def test_feet_meters_round_trip():
    assert feet_to_meters(3.280839895) == pytest.approx(1.0)
    assert meters_to_feet(feet_to_meters(123.4)) == pytest.approx(123.4)


def test_utm_zone_for_central_california():
    assert utm_srid_for(Point(-120.96, 37.55, srid=4326)) == 32610
    assert utm_srid_for(Point(151.2, -33.9, srid=4326)) == 32756


def test_line_is_buffered_to_true_width():
    street = line((0, 0), (400, 0))
    zone = work_zone(street, line_buffer_ft=30, point_buffer_ft=50)
    assert isinstance(zone, MultiPolygon)
    assert zone.srid == 4326
    projected = zone.transform(UTM, clone=True)
    # 400 m long, 2 x 30 ft wide, with round caps.
    width = 2 * feet_to_meters(30)
    assert projected.area == pytest.approx(400 * width + 3.1416 * (width / 2) ** 2, rel=0.02)
    assert zone.contains(at(200, 8))
    assert not zone.contains(at(200, 12))


def test_point_projects_get_a_radius():
    zone = work_zone(at(0, 0), line_buffer_ft=30, point_buffer_ft=50)
    radius = feet_to_meters(50)
    assert zone.contains(at(radius - 1, 0))
    assert not zone.contains(at(radius + 1, 0))


def test_polygons_are_used_as_drawn():
    square = Polygon(
        (at(0, 0).coords, at(50, 0).coords, at(50, 50).coords, at(0, 50).coords, at(0, 0).coords),
        srid=4326,
    )
    zone = work_zone(square, 30, 50)
    assert isinstance(zone, MultiPolygon)
    assert zone.area == pytest.approx(square.area)


def test_mixed_collection_is_merged():
    collection = GeometryCollection(line((0, 0), (100, 0)), at(300, 0), srid=4326)
    zone = work_zone(collection, 30, 50)
    assert zone.contains(at(50, 0))
    assert zone.contains(at(300, 5))
    assert not zone.contains(at(200, 0))


def test_empty_geometry_is_rejected():
    with pytest.raises(ValueError):
        work_zone(GeometryCollection(srid=4326), 30, 50)


def test_to_wgs84_transforms_and_defaults():
    projected = at(0, 0).transform(2227, clone=True)
    back = to_wgs84(projected)
    assert back.srid == 4326
    assert back.x == pytest.approx(-120.9620, abs=1e-6)
    unknown = Point(1, 2)
    assert to_wgs84(unknown).srid == 4326


def test_degree_pad_grows_with_latitude():
    assert degree_pad(100, 60) > degree_pad(100, 0)
