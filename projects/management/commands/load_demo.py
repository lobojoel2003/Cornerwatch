import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from django.core.management.base import BaseCommand

from projects.demo import load_demo, write_samples


class Command(BaseCommand):
    help = (
        "Load the fictional town of Riverbend: monuments, a paving program at every stage, "
        "field visits, photos and corner records. Creates demo users."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default="cornerwatch-demo",
            help="Password for the demo users coordinator, surveyor and viewer.",
        )
        parser.add_argument("--seed", type=int, default=2026)
        parser.add_argument(
            "--reset",
            action="store_true",
            help="Delete all projects, monuments and layers first. Destroys real data.",
        )
        parser.add_argument(
            "--write-samples",
            metavar="DIR",
            help="Write sample import files to DIR instead of loading the demo.",
        )

    def handle(self, *args, **options):
        if options["write_samples"]:
            directory = Path(options["write_samples"])
            written = write_samples(directory, seed=options["seed"])
            shapefile = self._shapefile(directory / "riverbend_monuments.geojson", directory)
            if shapefile:
                written.append(shapefile)
            for path in written:
                self.stdout.write(f"wrote {path}")
            return
        stats = load_demo(options["password"], seed=options["seed"], reset=options["reset"])
        self.stdout.write(
            self.style.SUCCESS(
                f"Riverbend demo loaded: {stats['monuments']} monuments, {stats['projects']} "
                f"projects, {stats['perpetuations']} monuments in work zones, "
                f"{stats['photos']} photos, {stats['records']} corner records."
            )
        )
        self.stdout.write(
            f"Sign in as {', '.join(stats['users'])} with the password you chose "
            "(default: cornerwatch-demo)."
        )

    def _shapefile(self, geojson: Path, directory: Path) -> Path | None:
        if not shutil.which("ogr2ogr"):
            self.stdout.write(self.style.WARNING("ogr2ogr not found; skipping shapefile sample"))
            return None
        with tempfile.TemporaryDirectory() as tmp:
            shp = Path(tmp) / "riverbend_monuments.shp"
            subprocess.run(
                ["ogr2ogr", "-f", "ESRI Shapefile", "-t_srs", "EPSG:2227", str(shp), str(geojson)],
                check=True,
            )
            target = directory / "riverbend_monuments_shapefile.zip"
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
                for part in sorted(Path(tmp).iterdir()):
                    archive.write(part, part.name)
        return target
