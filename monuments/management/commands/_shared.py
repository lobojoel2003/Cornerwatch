"""Helpers shared by the import commands."""

from __future__ import annotations

from django.core.management.base import CommandError

from monuments.importers import ImportError_, ImportResult


def add_common_arguments(parser) -> None:
    parser.add_argument("path", help="Zipped shapefile, .shp, GeoJSON or CSV file.")
    parser.add_argument(
        "--srid",
        type=int,
        default=None,
        help="Coordinate system of the source (EPSG code) when the file does not say.",
    )


def report(command, result: ImportResult) -> None:
    batch = result.batch
    style = command.style
    command.stdout.write(
        style.SUCCESS(
            f"{batch.source_name}: {batch.total_rows} rows, {result.created} created, "
            f"{result.updated} updated, {result.skipped} skipped."
        )
    )
    for error in result.errors[:20]:
        row = f"row {error['row']}: " if error.get("row") else ""
        command.stdout.write(style.WARNING(f"  {row}{error['message']}"))
    if len(result.errors) > 20:
        command.stdout.write(style.WARNING(f"  ... and {len(result.errors) - 20} more"))


def run_import(func, *args, **kwargs) -> ImportResult:
    try:
        return func(*args, **kwargs)
    except ImportError_ as exc:
        raise CommandError(str(exc)) from exc
