"""Daily job: remind engineers about monuments that still need references.

Run it from cron or a scheduler once a day, for example::

    15 6 * * *  python manage.py cornerwatch_reminders
"""

from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.template.loader import render_to_string
from django.utils import timezone

from projects.models import PerpetuationRequest, Project
from projects.services import LifecycleError, send_perpetuation_request, with_counts


class Command(BaseCommand):
    help = "Send reminders for projects that start soon with monuments still unreferenced."

    def add_arguments(self, parser):
        parser.add_argument(
            "--days",
            type=int,
            default=settings.CORNERWATCH["CRITICAL_DAYS"],
            help="Remind when construction starts within this many days.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=7,
            help="Minimum days between messages to the same project.",
        )
        parser.add_argument(
            "--send-initial",
            action="store_true",
            help="Also send first requests for projects that were never requested.",
        )
        parser.add_argument("--dry-run", action="store_true", help="List what would be sent.")

    def handle(self, *args, **options):
        today = timezone.localdate()
        horizon = today + timedelta(days=options["days"])
        quiet_since = timezone.now() - timedelta(days=options["interval"])
        candidates = with_counts(
            Project.objects.filter(
                closed_at__isnull=True,
                start_date__isnull=False,
                start_date__lte=horizon,
                stage__in=[Project.Stage.IDENTIFIED, Project.Stage.REQUESTED],
            )
        ).order_by("start_date")

        sent = 0
        digest = []
        for project in candidates:
            digest.append(project)
            last = project.requests.order_by("-sent_at").first()
            if last is None and not options["send_initial"]:
                continue
            if last is not None and last.sent_at > quiet_since:
                continue
            if not project.engineer_email:
                self.stdout.write(self.style.WARNING(f"{project.number}: no engineer email"))
                continue
            kind = (
                PerpetuationRequest.Kind.REMINDER
                if last is not None
                else PerpetuationRequest.Kind.INITIAL
            )
            if options["dry_run"]:
                self.stdout.write(f"Would send {kind} for {project.number} ({project.n_waiting})")
                continue
            try:
                send_perpetuation_request(project, kind=kind)
            except LifecycleError as exc:
                self.stdout.write(self.style.WARNING(f"{project.number}: {exc}"))
                continue
            sent += 1
            self.stdout.write(f"Sent {kind} for {project.number}")

        coordinator = settings.CORNERWATCH["COORDINATOR_EMAIL"]
        if digest and coordinator and not options["dry_run"]:
            body = render_to_string(
                "email/coordinator_digest.txt",
                {
                    "projects": digest,
                    "today": today,
                    "site_url": settings.CORNERWATCH["SITE_URL"],
                    "agency_name": settings.CORNERWATCH["AGENCY_NAME"],
                },
            )
            send_mail(
                f"Cornerwatch: {len(digest)} project(s) start soon with unreferenced monuments",
                body,
                None,
                [coordinator],
            )
        self.stdout.write(self.style.SUCCESS(f"{sent} message(s) sent, {len(digest)} at risk."))
