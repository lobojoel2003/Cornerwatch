from django.apps import AppConfig
from django.db.models.signals import post_migrate


class ProjectsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "projects"
    verbose_name = "Projects"

    def ready(self) -> None:
        from projects.roles import ensure_roles

        post_migrate.connect(ensure_roles, sender=self, dispatch_uid="cornerwatch_roles")
