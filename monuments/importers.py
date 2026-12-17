"""Importers for monument layers, paving lists and reference layers.

Supported sources:

* **Shapefile** - a ``.shp`` path (with its sidecar files) or a ``.zip`` that
  contains one. The ``.prj`` file supplies the coordinate system.
* **GeoJSON** - RFC 7946 files are WGS 84; legacy files with a ``crs`` member
  are honoured.
* **CSV** - longitude/latitude columns, projected x/y (easting/northing)
  columns with an explicit SRID, or a WKT geometry column.

Column names are matched case-insensitively against common aliases (``PT_NUM``,
``Monument ID``, ``Start Date`` and so on). Anything that cannot be matched can
be mapped explicitly, e.g. ``identifier=PT_NUM``. Rows are upserted on their
identifier (monuments) or project number (projects), so re-importing next
year's list updates what changed and keeps the history.
"""

from __future__ import annotations

import csv
import io
import json
import re
import shutil
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.gis.gdal import DataSource, GDALException, OGRGeometry, SpatialReference
from django.contrib.gis.geos import GEOSException, GEOSGeometry, Point
from django.db import transaction
from django.utils import timezone

from monuments.geo import WGS84, to_wgs84, work_zone
from monuments.models import ImportBatch, Monument, ReferenceFeature, ReferenceLayer

MAX_STORED_ERRORS = 250


class ImportError_(Exception):
    """Raised when a whole file cannot be read (as opposed to a bad row)."""


# ---------------------------------------------------------------------------
# Reading features from files
# ---------------------------------------------------------------------------


@dataclass
class SourceRow:
    number: int
    geometry: GEOSGeometry | None
    properties: dict[str, Any]
    error: str = ""


@dataclass
class ImportResult:
    batch: ImportBatch
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    touched_ids: list[int] = field(default_factory=list)


def detect_format(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".zip", ".shp"}:
        return ImportBatch.Format.SHAPEFILE
    if suffix in {".geojson", ".json"}:
        return ImportBatch.Format.GEOJSON
    if suffix in {".csv", ".txt"}:
        return ImportBatch.Format.CSV
    raise ImportError_(
        f"Unsupported file type '{suffix or path.name}'. Use a zipped shapefile, GeoJSON or CSV."
    )


def _safe_extract(archive: zipfile.ZipFile, target: Path) -> None:
    root = target.resolve()
    limit = settings.CORNERWATCH["MAX_IMPORT_MB"] * 1024 * 1024 * 20
    if sum(member.file_size for member in archive.infolist()) > limit:
        raise ImportError_("The .zip file expands to more data than Cornerwatch will import.")
    for member in archive.infolist():
        destination = (target / member.filename).resolve()
        if root != destination and root not in destination.parents:
            raise ImportError_(f"Refusing to extract '{member.filename}' outside the archive.")
    archive.extractall(target)


@contextmanager
def _shapefile_path(path: Path) -> Iterator[Path]:
    if path.suffix.lower() == ".shp":
        yield path
        return
    tmp = Path(tempfile.mkdtemp(prefix="cornerwatch-shp-"))
    try:
        try:
            with zipfile.ZipFile(path) as archive:
                _safe_extract(archive, tmp)
        except zipfile.BadZipFile as exc:
            raise ImportError_("The .zip file is damaged or is not a zip archive.") from exc
        shapefiles = sorted(p for p in tmp.rglob("*") if p.suffix.lower() == ".shp")
        shapefiles = [p for p in shapefiles if "__MACOSX" not in p.parts]
        if not shapefiles:
            raise ImportError_("The .zip file does not contain a .shp file.")
        yield shapefiles[0]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _read_ogr(path: Path, srid: int | None) -> Iterator[SourceRow]:
    try:
        source = DataSource(str(path))
    except GDALException as exc:
        raise ImportError_(f"Could not open {path.name}: {exc}") from exc
    if len(source) == 0:
        raise ImportError_(f"{path.name} contains no layers.")
    layer = source[0]
    source_srs: SpatialReference | None
    source_srs = SpatialReference(srid) if srid else layer.srs
    is_geojson = path.suffix.lower() in {".geojson", ".json"}
    if source_srs is None:
        if is_geojson:
            source_srs = SpatialReference(WGS84)
        else:
            raise ImportError_(
                "The shapefile has no .prj file, so its coordinate system is unknown. "
                "Include the .prj or give the SRID (for example 2227 for California zone 3)."
            )
    fields = list(layer.fields)
    for index, feature in enumerate(layer, start=1):
        properties = {}
        for name in fields:
            try:
                properties[name] = _json_safe(feature.get(name))
            except (GDALException, UnicodeDecodeError, ValueError):
                properties[name] = None
        try:
            ogr_geom: OGRGeometry | None = feature.geom
        except GDALException:
            ogr_geom = None
        if ogr_geom is None:
            yield SourceRow(index, None, properties, "Feature has no geometry.")
            continue
        try:
            ogr_geom = ogr_geom.clone()
            ogr_geom.srs = source_srs
            if int(source_srs.srid or 0) != WGS84:
                ogr_geom.transform(WGS84)
            geos = GEOSGeometry(ogr_geom.wkb, srid=WGS84)
        except (GDALException, GEOSException, ValueError) as exc:
            yield SourceRow(index, None, properties, f"Invalid geometry: {exc}")
            continue
        yield SourceRow(index, geos, properties)


_LON_KEYS = ("lon", "long", "longitude", "lng", "x_wgs84")
_LAT_KEYS = ("lat", "latitude", "y_wgs84")
_X_KEYS = ("x", "easting", "east", "eastingft", "eastingm", "pointx", "xcoord", "xcoordinate")
_Y_KEYS = ("y", "northing", "north", "northingft", "northingm", "pointy", "ycoord", "ycoordinate")
_WKT_KEYS = ("wkt", "geometry", "geom", "thegeom", "shape", "wktgeometry")


def normalize_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(name).lower())


def _parse_number(value: str) -> float | None:
    value = (value or "").strip().replace(",", "")
    if not value:
        return None
    return float(value)


def _looks_like_lonlat(rows: list[dict[str, str]], x_col: str, y_col: str) -> bool:
    checked = 0
    for row in rows[:50]:
        try:
            x, y = _parse_number(row.get(x_col, "")), _parse_number(row.get(y_col, ""))
        except ValueError:
            return False
        if x is None or y is None:
            continue
        if not (-180 <= x <= 180 and -90 <= y <= 90):
            return False
        checked += 1
    return checked > 0


def _read_csv(path: Path, srid: int | None, mapping: dict[str, str]) -> Iterator[SourceRow]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ImportError_("The CSV file has no header row.")
    rows = list(reader)
    keys = {normalize_key(name): name for name in reader.fieldnames}

    def pick(explicit: str, aliases: tuple[str, ...]) -> str | None:
        if mapping.get(explicit):
            wanted = mapping[explicit]
            if wanted not in reader.fieldnames:
                raise ImportError_(f"Column '{wanted}' (mapped to {explicit}) is not in the file.")
            return wanted
        for alias in aliases:
            if alias in keys:
                return keys[alias]
        return None

    wkt_col = pick("wkt", _WKT_KEYS)
    lon_col, lat_col = pick("lon", _LON_KEYS), pick("lat", _LAT_KEYS)
    x_col, y_col = pick("x", _X_KEYS), pick("y", _Y_KEYS)
    if wkt_col:
        mode, source_srid = "wkt", srid or WGS84
    elif lon_col and lat_col:
        mode, source_srid = "lonlat", srid or WGS84
        x_col, y_col = lon_col, lat_col
    elif x_col and y_col:
        if not srid and _looks_like_lonlat(rows, x_col, y_col):
            srid = WGS84
        if not srid:
            raise ImportError_(
                f"Columns '{x_col}' and '{y_col}' look like projected coordinates. "
                "Give the SRID of the coordinate system (for example 2227)."
            )
        mode, source_srid = "xy", srid
    else:
        raise ImportError_(
            "Could not find coordinates. Add longitude/latitude columns, x/y columns with an "
            "SRID, or a WKT column."
        )
    geometry_columns = {c for c in (wkt_col, x_col, y_col) if c}

    for index, row in enumerate(rows, start=2):  # row 1 is the header
        properties = {k: (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k}
        for column in geometry_columns:
            properties.pop(column, None)
        try:
            if mode == "wkt":
                text_geom = (row.get(wkt_col) or "").strip()
                if not text_geom:
                    yield SourceRow(index, None, properties, "Empty geometry.")
                    continue
                geom = GEOSGeometry(text_geom)
                if geom.srid is None:
                    geom.srid = source_srid
            else:
                xv, yv = _parse_number(row.get(x_col, "")), _parse_number(row.get(y_col, ""))
                if xv is None or yv is None:
                    yield SourceRow(index, None, properties, "Missing coordinates.")
                    continue
                geom = Point(xv, yv, srid=source_srid)
            geom = to_wgs84(geom)
        except (GEOSException, GDALException, ValueError) as exc:
            yield SourceRow(index, None, properties, f"Invalid geometry: {exc}")
            continue
        if mode == "lonlat" and not (-180 <= geom.x <= 180 and -90 <= geom.y <= 90):
            yield SourceRow(index, None, properties, "Longitude/latitude out of range.")
            continue
        yield SourceRow(index, geom, properties)


@contextmanager
def open_features(
    path: Path, srid: int | None = None, mapping: dict[str, str] | None = None
) -> Iterator[tuple[str, Iterator[SourceRow]]]:
    fmt = detect_format(path)
    mapping = mapping or {}
    if fmt == ImportBatch.Format.CSV:
        yield fmt, _read_csv(path, srid, mapping)
    elif fmt == ImportBatch.Format.GEOJSON:
        _check_geojson(path)
        yield fmt, _read_ogr(path, srid)
    else:
        with _shapefile_path(path) as shp:
            yield fmt, _read_ogr(shp, srid)


def _check_geojson(path: Path) -> None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportError_(f"{path.name} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict) or data.get("type") not in {
        "FeatureCollection",
        "Feature",
    }:
        raise ImportError_("GeoJSON must be a FeatureCollection or a Feature.")


# ---------------------------------------------------------------------------
# Value parsing and field mapping
# ---------------------------------------------------------------------------

DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%m/%d/%Y",
    "%m/%d/%y",
    "%m-%d-%Y",
    "%d %b %Y",
    "%b %d %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%B %d %Y",
    "%Y%m%d",
)


def parse_date(value: Any) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    if "T" in text:
        text = text.split("T", 1)[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date '{value}'. Use YYYY-MM-DD.")


def parse_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    if isinstance(value, int | float):
        return value != 0
    return str(value).strip().lower() in {"1", "y", "yes", "true", "t", "x", "priority", "control"}


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


MONUMENT_ALIASES: dict[str, tuple[str, ...]] = {
    "identifier": (
        "identifier", "monumentid", "monid", "monno", "monumentno", "monumentnumber",
        "pointid", "ptnum", "pointno", "pointnumber", "cornerid", "pt", "id", "name",
    ),
    "kind": ("kind", "type", "montype", "monumenttype", "monument", "category"),
    "corner_type": ("cornertype", "corner", "class", "cornerclass", "marks"),
    "description": ("description", "desc", "descr", "remarks", "comment", "comments"),
    "record_reference": (
        "recordreference", "record", "records", "cornerrecord", "cr", "source", "reference", "doc",
    ),
    "condition": ("condition", "cond", "status", "lastcondition"),
    "last_visited": ("lastvisited", "lastvisit", "visited", "datevisited", "lastinspected"),
    "priority": ("priority", "control", "isprioritiy", "ispriority", "plss"),
    "notes": ("notes", "note"),
}  # fmt: skip

PROJECT_ALIASES: dict[str, tuple[str, ...]] = {
    "number": (
        "number", "projectno", "projectnumber", "projno", "projectid", "cip", "cipno",
        "cipnumber", "contract", "contractno", "workorder", "id",
    ),
    "name": ("name", "projectname", "title", "street", "streetname", "location"),
    "kind": ("kind", "worktype", "type", "treatment", "category", "projecttype"),
    "description": ("description", "desc", "scope", "limits", "fromto", "remarks", "segment"),
    "agency": ("agency", "department", "dept", "owner", "division"),
    "fiscal_year": ("fiscalyear", "fy", "programyear", "year"),
    "engineer_name": (
        "engineername", "engineer", "projectengineer", "pm", "projectmanager", "contact",
    ),
    "engineer_email": (
        "engineeremail", "engemail", "peemail", "email", "pmemail", "contactemail",
        "projectengineeremail",
    ),
    "contractor": ("contractor", "contractorname"),
    "start_date": (
        "startdate", "start", "begin", "constructionstart", "scheduledstart", "ntp", "startdt",
    ),
    "end_date": ("enddate", "end", "finish", "completion", "constructionend", "enddt"),
}  # fmt: skip

REFERENCE_LABEL_ALIASES = (
    "label", "name", "fullname", "streetname", "street", "stname", "apn", "parcel", "title",
)  # fmt: skip


class FieldMapper:
    """Finds the source column for each model field."""

    def __init__(self, aliases: dict[str, tuple[str, ...]], mapping: dict[str, str]):
        self.aliases = aliases
        self.mapping = {k: v for k, v in (mapping or {}).items() if v}

    def resolve(self, properties: dict[str, Any]) -> dict[str, str]:
        keys = {normalize_key(k): k for k in properties}
        resolved: dict[str, str] = {}
        used: set[str] = set()
        for target, column in self.mapping.items():
            if target in self.aliases and column in properties:
                resolved[target] = column
                used.add(column)
        for target, aliases in self.aliases.items():
            if target in resolved:
                continue
            for alias in aliases:
                column = keys.get(alias)
                if column and column not in used:
                    resolved[target] = column
                    used.add(column)
                    break
        if "engineer_email" in self.aliases and "engineer_email" not in resolved:
            # Any remaining column that is clearly an email address column.
            for key, column in keys.items():
                if "email" in key and column not in used:
                    resolved["engineer_email"] = column
                    break
        return resolved


def parse_mapping(text: str | list[str] | None) -> dict[str, str]:
    """Parse ``field=COLUMN`` pairs from a textarea or repeated CLI options."""
    if not text:
        return {}
    items = text if isinstance(text, list) else re.split(r"[\n,;]+", text)
    mapping = {}
    for item in items:
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        if key.strip() and value.strip():
            mapping[key.strip()] = value.strip()
    return mapping


_MONUMENT_KIND_WORDS = [
    (Monument.Kind.STREET_WELL, ("well", "monument box", "street mon", "city mon", "standard mon")),
    (Monument.Kind.BRASS_DISK, ("brass", "bronze", "disk", "disc", "tablet")),
    (Monument.Kind.REBAR, ("rebar", "rod", "re-bar", "rbr")),
    (Monument.Kind.IRON_PIPE, ("pipe", "iron", " ip ", "axle")),
    (Monument.Kind.LEAD_TACK, ("lead", "tack", "l&t", " lt ")),
    (Monument.Kind.NAIL_TAG, ("nail", " tag", "spike", " pk ", " mag ", "n&t")),
    (Monument.Kind.STONE, ("stone", "granite", "rock")),
    (Monument.Kind.CONCRETE, ("concrete", "conc", "post")),
]

_CONDITION_WORDS = [
    (Monument.Condition.DESTROYED, ("destroy", "obliterat", "gone", "removed")),
    (Monument.Condition.NOT_FOUND, ("not found", " nf ", "missing", "searched")),
    (Monument.Condition.DISTURBED, ("disturb", "damage", "leaning", "bent", "loose")),
    (Monument.Condition.RESET, ("reset", "replaced", "witness")),
    (Monument.Condition.GOOD, ("good", "found", " ok ", "intact", " fd ")),
]


def classify(value: str, table, default):
    text = f" {value.lower()} "
    for choice, words in table:
        if value.lower() == choice:
            return choice
        if any(word in text for word in words):
            return choice
    return default


_PROJECT_KIND_WORDS = [
    ("seal", ("slurry", "chip seal", " seal", "microsurf", "cape seal")),
    ("reconstruction", ("reconstruct", "rehab", "full depth", "fdr", "rebuild")),
    ("utility", ("sewer", "water", "gas", "utility", "storm", "fiber", "trench", "electric")),
    ("concrete", ("sidewalk", "curb", "gutter", "ramp", " ada ", "concrete")),
    ("paving", ("overlay", "resurfac", "paving", "pave", "mill", "asphalt", "ac ", "grind")),
]


# ---------------------------------------------------------------------------
# Import runners
# ---------------------------------------------------------------------------


def _start_batch(kind: str, path: Path, fmt: str, srid: int | None, user, name: str) -> ImportBatch:
    return ImportBatch.objects.create(
        kind=kind,
        source_name=name or path.name,
        source_format=fmt,
        source_srid=srid,
        imported_by=user if getattr(user, "is_authenticated", False) else None,
    )


def _record_error(result: ImportResult, row: int, message: str) -> None:
    result.skipped += 1
    if len(result.errors) < MAX_STORED_ERRORS:
        result.errors.append({"row": row, "message": message})


def _finish_batch(result: ImportResult, total: int) -> ImportBatch:
    batch = result.batch
    batch.total_rows = total
    batch.created_count = result.created
    batch.updated_count = result.updated
    batch.skipped_count = result.skipped
    batch.errors = result.errors
    batch.finished_at = timezone.now()
    batch.save()
    return batch


def import_monuments(
    path: Path | str,
    *,
    srid: int | None = None,
    mapping: dict[str, str] | None = None,
    user=None,
    source_name: str = "",
) -> ImportResult:
    """Create or update monuments, keyed on their identifier."""
    path = Path(path)
    mapper = FieldMapper(MONUMENT_ALIASES, mapping or {})
    with open_features(path, srid, mapping) as (fmt, rows), transaction.atomic():
        batch = _start_batch(ImportBatch.Kind.MONUMENTS, path, fmt, srid, user, source_name)
        result = ImportResult(batch=batch)
        total = 0
        seen: set[str] = set()
        columns: dict[str, str] | None = None
        for row in rows:
            total += 1
            if row.error:
                _record_error(result, row.number, row.error)
                continue
            if columns is None:
                columns = mapper.resolve(row.properties)
                if "identifier" not in columns:
                    raise ImportError_(
                        "Could not find the monument identifier column. Map it explicitly, "
                        "e.g. identifier=PT_NUM."
                    )
            geom = row.geometry
            if geom.geom_type == "MultiPoint" and len(geom) == 1:
                geom = geom[0]
            if geom.geom_type != "Point":
                _record_error(result, row.number, f"Expected a point, got {geom.geom_type}.")
                continue
            props = row.properties
            identifier = _text(props.get(columns["identifier"]))
            if not identifier:
                _record_error(result, row.number, "Missing monument identifier.")
                continue
            if identifier in seen:
                _record_error(result, row.number, f"Duplicate identifier {identifier}.")
                continue
            seen.add(identifier)
            values: dict[str, Any] = {"geom": geom, "import_batch": batch}
            try:
                if "kind" in columns:
                    raw_kind = _text(props.get(columns["kind"]))
                    values["kind"] = classify(raw_kind, _MONUMENT_KIND_WORDS, "other")
                for name in ("corner_type", "description", "record_reference", "notes"):
                    if name in columns:
                        limit = Monument._meta.get_field(name).max_length
                        text_value = _text(props.get(columns[name]))
                        values[name] = text_value[:limit] if limit else text_value
                if "condition" in columns:
                    raw = _text(props.get(columns["condition"]))
                    if raw:
                        values["condition"] = classify(raw, _CONDITION_WORDS, "unknown")
                if "last_visited" in columns:
                    values["last_visited"] = parse_date(props.get(columns["last_visited"]))
                if "priority" in columns:
                    values["priority"] = parse_bool(props.get(columns["priority"]))
            except ValueError as exc:
                _record_error(result, row.number, str(exc))
                continue
            mapped = set(columns.values())
            values["attributes"] = {k: v for k, v in props.items() if k not in mapped}
            monument, created = Monument.objects.update_or_create(
                identifier=identifier, defaults=values
            )
            result.touched_ids.append(monument.pk)
            if created:
                result.created += 1
            else:
                result.updated += 1
        _finish_batch(result, total)
    return result


def import_projects(
    path: Path | str,
    *,
    srid: int | None = None,
    mapping: dict[str, str] | None = None,
    user=None,
    source_name: str = "",
    default_fiscal_year: str = "",
) -> ImportResult:
    """Create or update projects keyed on project number.

    Rows that share a project number (one row per street segment is common in
    paving lists) are merged into a single work zone.
    """
    from projects.models import Event, Project

    path = Path(path)
    cfg = settings.CORNERWATCH
    mapper = FieldMapper(PROJECT_ALIASES, mapping or {})
    with open_features(path, srid, mapping) as (fmt, rows), transaction.atomic():
        batch = _start_batch(ImportBatch.Kind.PROJECTS, path, fmt, srid, user, source_name)
        result = ImportResult(batch=batch)
        total = 0
        grouped: dict[str, dict[str, Any]] = {}
        columns: dict[str, str] | None = None
        for row in rows:
            total += 1
            if row.error:
                _record_error(result, row.number, row.error)
                continue
            if columns is None:
                columns = mapper.resolve(row.properties)
                if "number" not in columns:
                    raise ImportError_(
                        "Could not find the project number column. Map it explicitly, "
                        "e.g. number=CIP_NO."
                    )
            props = row.properties
            number = _text(props.get(columns["number"]))
            if not number:
                _record_error(result, row.number, "Missing project number.")
                continue
            try:
                zone = work_zone(row.geometry, cfg["LINE_BUFFER_FT"], cfg["POINT_BUFFER_FT"])
                start = (
                    parse_date(props.get(columns["start_date"]))
                    if "start_date" in columns
                    else None
                )
                end = parse_date(props.get(columns["end_date"])) if "end_date" in columns else None
            except (ValueError, GEOSException, GDALException) as exc:
                _record_error(result, row.number, str(exc))
                continue
            entry = grouped.get(number)
            if entry is None:
                values: dict[str, Any] = {}
                for name in (
                    "name", "description", "agency", "fiscal_year", "engineer_name",
                    "engineer_email", "contractor",
                ):  # fmt: skip
                    if name in columns:
                        limit = Project._meta.get_field(name).max_length
                        text_value = _text(props.get(columns[name]))
                        values[name] = text_value[:limit] if limit else text_value
                if "kind" in columns:
                    values["kind"] = classify(
                        _text(props.get(columns["kind"])), _PROJECT_KIND_WORDS, "other"
                    )
                if values.get("engineer_email") and "@" not in values["engineer_email"]:
                    values["engineer_email"] = ""
                if not values.get("fiscal_year") and default_fiscal_year:
                    values["fiscal_year"] = default_fiscal_year
                mapped = set(columns.values())
                values["attributes"] = {k: v for k, v in props.items() if k not in mapped}
                grouped[number] = {
                    "values": values,
                    "zone": zone,
                    "source": row.geometry,
                    "start": start,
                    "end": end,
                    "segments": 1,
                }
            else:
                entry["zone"] = entry["zone"].union(zone)
                entry["source"] = entry["source"].union(row.geometry)
                entry["segments"] += 1
                if start and (entry["start"] is None or start < entry["start"]):
                    entry["start"] = start
                if end and (entry["end"] is None or end > entry["end"]):
                    entry["end"] = end

        for number, entry in grouped.items():
            values = entry["values"]
            values.setdefault("name", number)
            if not values["name"]:
                values["name"] = number
            zone = work_zone(entry["zone"], cfg["LINE_BUFFER_FT"], cfg["POINT_BUFFER_FT"])
            values.update(
                geom=zone,
                source_geom=to_wgs84(entry["source"]),
                start_date=entry["start"],
                end_date=entry["end"],
                import_batch=batch,
            )
            if entry["segments"] > 1:
                values["attributes"]["segments"] = entry["segments"]
            existing = Project.objects.filter(number=number).first()
            if existing and existing.is_closed:
                _record_error(result, 0, f"{number} is closed and was not changed.")
                continue
            project, created = Project.objects.update_or_create(number=number, defaults=values)
            result.touched_ids.append(project.pk)
            Event.objects.create(
                project=project,
                kind=Event.Kind.IMPORTED,
                message=f"{'Imported' if created else 'Updated'} from {batch.source_name}",
                actor=batch.imported_by,
            )
            if created:
                result.created += 1
            else:
                result.updated += 1
        _finish_batch(result, total)
    return result


def import_reference_layer(
    path: Path | str,
    layer_name: str,
    *,
    srid: int | None = None,
    replace: bool = True,
    color: str = "",
    user=None,
    source_name: str = "",
) -> ImportResult:
    """Load context geometry (street centerlines, parcels, city limits) for the map."""
    path = Path(path)
    with open_features(path, srid) as (fmt, rows), transaction.atomic():
        batch = _start_batch(ImportBatch.Kind.REFERENCE, path, fmt, srid, user, source_name)
        result = ImportResult(batch=batch)
        total = 0
        layer, created_layer = ReferenceLayer.objects.get_or_create(name=layer_name)
        if color:
            layer.color = color
            layer.save(update_fields=["color"])
        if replace and not created_layer:
            layer.features.all().delete()
        buffer: list[ReferenceFeature] = []
        label_column: str | None = None
        for row in rows:
            total += 1
            if row.error:
                _record_error(result, row.number, row.error)
                continue
            if label_column is None:
                keys = {normalize_key(k): k for k in row.properties}
                label_column = next((keys[a] for a in REFERENCE_LABEL_ALIASES if a in keys), "")
            label = _text(row.properties.get(label_column)) if label_column else ""
            buffer.append(
                ReferenceFeature(
                    layer=layer,
                    geom=row.geometry,
                    label=label[:255],
                    attributes=row.properties,
                )
            )
            result.created += 1
            if len(buffer) >= 1000:
                ReferenceFeature.objects.bulk_create(buffer)
                buffer.clear()
        if buffer:
            ReferenceFeature.objects.bulk_create(buffer)
        batch.notes = f"Layer: {layer.name}"
        _finish_batch(result, total)
    return result
