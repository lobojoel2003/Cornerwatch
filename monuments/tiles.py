"""Mapbox Vector Tiles rendered straight from PostGIS with ST_AsMVT.

Vector tiles keep the map fast with a county's full monument inventory (tens
of thousands of points) and with large reference layers such as parcels.
"""

from __future__ import annotations

from django.db import connection

EXTENT = 4096
BUFFER = 64

MONUMENT_TILE_SQL = f"""
WITH bounds AS (
    SELECT ST_TileEnvelope(%(z)s, %(x)s, %(y)s) AS env
),
open_work AS (
    SELECT DISTINCT ON (pp.monument_id)
        pp.monument_id, pp.status, pp.project_id
    FROM projects_perpetuation pp
    JOIN projects_project p ON p.id = pp.project_id
    WHERE p.closed_at IS NULL
      AND pp.status IN ('identified', 'requested', 'referenced', 'reset')
    ORDER BY pp.monument_id,
        CASE pp.status
            WHEN 'identified' THEN 0 WHEN 'requested' THEN 1
            WHEN 'referenced' THEN 2 ELSE 3
        END,
        p.start_date NULLS LAST
)
SELECT ST_AsMVT(tile.*, 'monuments', {EXTENT}, 'geom', 'id')
FROM (
    SELECT
        m.id,
        m.identifier,
        m.kind,
        m.condition,
        m.priority,
        COALESCE(w.status, '') AS status,
        COALESCE(w.project_id, 0) AS project_id,
        ST_AsMVTGeom(ST_Transform(m.geom, 3857), b.env, {EXTENT}, {BUFFER}, true) AS geom
    FROM monuments_monument m
    CROSS JOIN bounds b
    LEFT JOIN open_work w ON w.monument_id = m.id
    WHERE m.geom && ST_Transform(b.env, 4326)
) AS tile
WHERE tile.geom IS NOT NULL
"""

REFERENCE_TILE_SQL = f"""
WITH bounds AS (
    SELECT ST_TileEnvelope(%(z)s, %(x)s, %(y)s) AS env
)
SELECT ST_AsMVT(tile.*, 'reference', {EXTENT}, 'geom', 'id')
FROM (
    SELECT
        f.id,
        f.layer_id,
        l.name AS layer,
        l.color AS color,
        f.label,
        ST_Dimension(f.geom) AS dim,
        ST_AsMVTGeom(ST_Transform(f.geom, 3857), b.env, {EXTENT}, {BUFFER}, true) AS geom
    FROM monuments_referencefeature f
    JOIN monuments_referencelayer l ON l.id = f.layer_id AND l.visible
    CROSS JOIN bounds b
    WHERE f.geom && ST_Transform(b.env, 4326)
) AS tile
WHERE tile.geom IS NOT NULL
"""

LAYERS = {"monuments": MONUMENT_TILE_SQL, "reference": REFERENCE_TILE_SQL}


def valid_tile(z: int, x: int, y: int) -> bool:
    if not 0 <= z <= 24:
        return False
    limit = 2**z
    return 0 <= x < limit and 0 <= y < limit


def render_tile(layer: str, z: int, x: int, y: int) -> bytes:
    sql = LAYERS[layer]
    with connection.cursor() as cursor:
        cursor.execute(sql, {"z": z, "x": x, "y": y})
        row = cursor.fetchone()
    data = row[0] if row else None
    return bytes(data) if data else b""
