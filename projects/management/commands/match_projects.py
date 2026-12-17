from django.core.management.base import BaseCommand

from projects.services import match_open_projects


class Command(BaseCommand):
    help = "Re-match every open project to the monuments in its work zone."

    def handle(self, *args, **options):
        results = match_open_projects()
        for r in results:
            if r.added or r.removed or r.left_zone:
                self.stdout.write(
                    f"{r.project.number}: {r.total} monuments "
                    f"(+{r.added} / -{r.removed} / {r.left_zone} left zone)"
                )
        self.stdout.write(self.style.SUCCESS(f"Checked {len(results)} open projects."))
