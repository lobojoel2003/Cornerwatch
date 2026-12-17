"""Geometry helpers shared by importers, matching and the map."""

from __future__ import annotations

import math

from django.contrib.gis.geos import (
    GeometryCollection,
    GEOSGeometry,
    MultiPolygon,
    Polygon,
)

FEET_PER_METER = 3.280839895
WGS84 = 4326


def feet_to_meters(feet: float) -> float:
    return feet / FEET_PER_METER


def meters_to_feet(meters: float) -> float:
    return meters * FEET_PER_METER


def utm_srid_for(geom: GEOSGeometry) -> int:
    """EPSG code of the WGS 84 UTM zone containing the geometry's centroid."""
    centroid = geom.centroid
    lon, lat = centroid.x, centroid.y
    zone = min(60, max(1, math.floor((lon + 180) / 6) + 1))
    return (32600 if lat >= 0 else 32700) + zone


def to_wgs84(geom: GEOSGeometry) -> GEOSGeometry:
    if geom.srid is None:
        geom = geom.clone()
        geom.srid = WGS84
        return geom
    if geom.srid != WGS84:
        return geom.transform(WGS84, clone=True)
    return geom


def _as_multipolygon(geom: GEOSGeometry) -> MultiPolygon:
    if isinstance(geom, MultiPolygon):
        result = geom
    elif isinstance(geom, Polygon):
        result = MultiPolygon(geom, srid=geom.srid)
    elif isinstance(geom, GeometryCollection):
        polygons: list[Polygon] = []
        for part in geom:
            if isinstance(part, Polygon):
                polygons.append(part)
            elif isinstance(part, MultiPolygon):
                polygons.extend(part)
        if not polygons:
            raise ValueError("Geometry has no area after buffering.")
        result = MultiPolygon(*polygons, srid=geom.srid)
    else:
        raise ValueError(f"Expected a polygon, got {geom.geom_type}.")
    result.srid = geom.srid
    return result


def work_zone(geom: GEOSGeometry, line_buffer_ft: float, point_buffer_ft: float) -> MultiPolygon:
    """Turn imported project geometry into a work-zone multipolygon in WGS 84.

    Polygons are used as drawn. Street centerlines are buffered by
    ``line_buffer_ft`` on each side and point locations by ``point_buffer_ft``.
    Buffering happens in the local UTM zone so distances are true feet.
    """
    geom = to_wgs84(geom)
    if geom.empty:
        raise ValueError("Geometry is empty.")

    if isinstance(geom, (Polygon, MultiPolygon)):
        zone = geom if geom.valid else geom.make_valid()
        return _as_multipolygon(zone)

    utm = utm_srid_for(geom)
    projected = geom.transform(utm, clone=True)
    pieces = []
    parts = list(projected) if isinstance(projected, GeometryCollection) else [projected]
    for part in parts:
        if part.dims == 2:
            pieces.append(part.buffer(0))
        elif part.dims == 1:
            pieces.append(part.buffer(feet_to_meters(line_buffer_ft), quadsegs=8))
        else:
            pieces.append(part.buffer(feet_to_meters(point_buffer_ft), quadsegs=8))
    merged = pieces[0]
    for piece in pieces[1:]:
        merged = merged.union(piece)
    merged.srid = utm
    return _as_multipolygon(merged.transform(WGS84, clone=True))


def degree_pad(meters: float, latitude: float) -> float:
    """A generous bounding-box pad in degrees for an index pre-filter."""
    cos_lat = max(math.cos(math.radians(latitude)), 0.05)
    return meters / (111_320.0 * cos_lat) * 1.5
