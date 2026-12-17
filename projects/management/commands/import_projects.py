from django.core.management.base import BaseCommand

from monuments.importers import import_projects, parse_mapping
from monuments.management.commands._shared import add_common_arguments, report, run_import
from projects.services import match_open_projects


class Command(BaseCommand):
    help = (
        "Import or update capital projects (for example the year's paving list) and match "
        "them to the monuments inside their work zones."
    )

    def add_arguments(self, parser):
        add_common_arguments(parser)
        parser.add_argument(
            "--map",
            action="append",
            default=[],
            metavar="FIELD=COLUMN",
            help="Map a field to a source column, e.g. --map number=CIP_NO. Repeatable.",
        )
        parser.add_argument(
            "--fiscal-year", default="", help="Fiscal year for rows that do not give one."
        )

    def handle(self, *args, **options):
        result = run_import(
            import_projects,
            options["path"],
            srid=options["srid"],
            mapping=parse_mapping(options["map"]),
            default_fiscal_year=options["fiscal_year"],
        )
        report(self, result)
        matches = match_open_projects(result.touched_ids)
        total = sum(m.total for m in matches)
        self.stdout.write(
            self.style.SUCCESS(f"Matched {total} monuments across {len(matches)} projects.")
        )
