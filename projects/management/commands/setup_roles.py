from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError

from projects.roles import ROLE_PERMISSIONS, ensure_roles


class Command(BaseCommand):
    help = "Create the built-in roles and optionally add a user to one."

    def add_arguments(self, parser):
        parser.add_argument("--user", help="Username to add to a role.")
        parser.add_argument("--role", choices=sorted(ROLE_PERMISSIONS), help="Role to grant.")

    def handle(self, *args, **options):
        ensure_roles()
        self.stdout.write(self.style.SUCCESS(f"Roles ready: {', '.join(ROLE_PERMISSIONS)}"))
        if options["user"] or options["role"]:
            if not (options["user"] and options["role"]):
                raise CommandError("Give both --user and --role.")
            user = get_user_model().objects.filter(username=options["user"]).first()
            if user is None:
                raise CommandError(f"No user named {options['user']}.")
            user.groups.add(Group.objects.get(name=options["role"]))
            self.stdout.write(f"Added {user.username} to {options['role']}.")
