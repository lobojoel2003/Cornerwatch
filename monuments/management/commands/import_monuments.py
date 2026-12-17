from django.core.management.base import BaseCommand

from monuments.importers import import_monuments, parse_mapping
from monuments.management.commands._shared import add_common_arguments, report, run_import


class Command(BaseCommand):
    help = "Import or update survey monuments from a shapefile, GeoJSON or CSV file."

    def add_arguments(self, parser):
        add_common_arguments(parser)
        parser.add_argument(
            "--map",
            action="append",
            default=[],
            metavar="FIELD=COLUMN",
            help="Map a field to a source column, e.g. --map identifier=PT_NUM. Repeatable.",
        )
        parser.add_argument(
            "--no-match",
            action="store_true",
            help="Skip re-matching open projects after the import.",
        )

    def handle(self, *args, **options):
        from projects.services import match_open_projects

        result = run_import(
            import_monuments,
            options["path"],
            srid=options["srid"],
            mapping=parse_mapping(options["map"]),
        )
        report(self, result)
        if not options["no_match"]:
            results = match_open_projects()
            added = sum(r.added for r in results)
            self.stdout.write(f"Re-matched {len(results)} open projects ({added} new links).")
