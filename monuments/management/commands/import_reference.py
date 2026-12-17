from django.core.management.base import BaseCommand

from monuments.importers import import_reference_layer
from monuments.management.commands._shared import add_common_arguments, report, run_import


class Command(BaseCommand):
    help = "Load a reference layer (street centerlines, parcels, city limits) for the map."

    def add_arguments(self, parser):
        add_common_arguments(parser)
        parser.add_argument("--name", required=True, help="Layer name shown in the map legend.")
        parser.add_argument("--color", default="", help="Line colour, e.g. #8a97a3.")
        parser.add_argument(
            "--append",
            action="store_true",
            help="Add to an existing layer instead of replacing its features.",
        )

    def handle(self, *args, **options):
        result = run_import(
            import_reference_layer,
            options["path"],
            options["name"],
            srid=options["srid"],
            replace=not options["append"],
            color=options["color"],
        )
        report(self, result)
