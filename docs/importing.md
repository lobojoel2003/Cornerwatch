# Importing data

Cornerwatch reads three kinds of data. Import from the **Import** page or with
management commands. Every import is logged with the rows it skipped and why.

| Kind | What it is | Key |
| --- | --- | --- |
| Monuments | Your monument inventory (points) | identifier |
| Projects | Paving list or capital program (lines, polygons or points) | project number |
| Reference layers | Context for the map: street centerlines, parcels, city limits | layer name |

Re-importing updates existing records by key and leaves the rest alone, so you can load
next year's list into the same database. Closed projects are never changed.

## Formats

- **Shapefile**: upload a `.zip` with the `.shp`, `.shx`, `.dbf` and `.prj`. The `.prj`
  gives the coordinate system; without it, pass the EPSG code.
- **GeoJSON**: WGS 84, as RFC 7946 requires.
- **CSV**: one of
  - `lon` and `lat` (or `longitude`/`latitude`) in degrees,
  - projected `x`/`y` (or `easting`/`northing`) with an EPSG code, e.g. `2227` for NAD83
    California zone 3 in US feet,
  - a `wkt` column with any geometry.

## Columns

Column names are matched without regard to case, spaces or underscores.

**Monuments**: identifier (`PT_NUM`, `Monument ID`, `Point No`, `Corner ID`…), type
(`MON_TYPE`, `Type`), corner type (`Corner`, `Class`), description (`DESCR`, `Remarks`),
record reference (`Record`, `CR`, `Source`), condition, last visited, priority (`Control`,
`PLSS`). Types such as "3in brass disk in well" or "L&T in curb" are classified
automatically; the original text is kept in the description or attributes. Every other
column is kept as an attribute and shown on the monument page.

**Projects**: number (`CIP_NO`, `Project No`, `Contract`), name (`Project`, `Street`),
work type (`Treatment`, `Work Type`), description or limits, agency, fiscal year,
engineer name and email, contractor, start and end date. Dates may be `2027-03-01`,
`3/1/2027` or `Mar 1, 2027`.

If a column is not recognised, map it explicitly: on the Import page enter one
`field=COLUMN` per line, or on the command line repeat `--map`.

## Work zones

- Polygons are used as drawn.
- Lines (street centerlines) are buffered by `CORNERWATCH_LINE_BUFFER_FT` on each side
  (default 30 ft, a 60 ft right of way).
- Points are buffered by `CORNERWATCH_POINT_BUFFER_FT` (default 50 ft).
- Rows that share a project number are merged, so a list with one row per block becomes
  one project.

Monuments within `CORNERWATCH_MATCH_BUFFER_FT` (default 25 ft) of the work zone are
matched to it. Buffers are computed in the local UTM zone, so they are true distances.

## Commands

```bash
python manage.py import_monuments monuments.zip
python manage.py import_monuments points.csv --srid 2227 --map identifier=POINT_ID
python manage.py import_projects paving_fy2027.geojson --fiscal-year "FY 2026-27"
python manage.py import_reference centerlines.zip --name "Street centerlines" --color "#b7c0c9"
python manage.py match_projects   # re-match every open project
```

The `samples/` folder has one file for every format.
