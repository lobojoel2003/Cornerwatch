"""Built-in roles, created (and kept up to date) after every ``migrate``.

* **Coordinator** - county surveyor staff: imports data, sends perpetuation
  requests, uploads records, closes projects.
* **Field surveyor** - records visits, ties and photos and uploads corner
  records.
* **Viewer** - read-only access, for example project engineers or inspectors.
"""

from __future__ import annotations

from django.contrib.auth.models import Group, Permission

COORDINATOR = "Coordinator"
SURVEYOR = "Field surveyor"
VIEWER = "Viewer"

_VIEW = [
    "monuments.view_monument",
    "monuments.view_referencelayer",
    "monuments.view_importbatch",
    "projects.view_project",
    "projects.view_perpetuation",
    "projects.view_fieldvisit",
    "projects.view_cornerrecord",
]

_SURVEYOR = _VIEW + [
    "projects.record_fieldwork",
    "projects.add_fieldvisit",
    "projects.add_tie",
    "projects.add_fieldphoto",
    "projects.add_cornerrecord",
]

_COORDINATOR = _SURVEYOR + [
    "monuments.import_data",
    "monuments.add_monument",
    "monuments.change_monument",
    "monuments.add_referencelayer",
    "monuments.change_referencelayer",
    "monuments.delete_referencelayer",
    "projects.add_project",
    "projects.change_project",
    "projects.send_request",
    "projects.close_project",
    "projects.exclude_monument",
]

ROLE_PERMISSIONS = {VIEWER: _VIEW, SURVEYOR: _SURVEYOR, COORDINATOR: _COORDINATOR}


def _permissions(codes: list[str]) -> list[Permission]:
    perms = []
    for code in codes:
        app_label, codename = code.split(".", 1)
        perm = Permission.objects.filter(
            content_type__app_label=app_label, codename=codename
        ).first()
        if perm is not None:
            perms.append(perm)
    return perms


def ensure_roles(**kwargs) -> None:
    for name, codes in ROLE_PERMISSIONS.items():
        group, _ = Group.objects.get_or_create(name=name)
        group.permissions.set(_permissions(codes))
