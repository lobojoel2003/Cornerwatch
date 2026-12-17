"""Perpetuation request and reminder emails."""

from __future__ import annotations

import csv
import io

from django.conf import settings
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse

from projects.models import Perpetuation, PerpetuationRequest

ACK_SALT = "cornerwatch.request-ack"


def ack_token(request: PerpetuationRequest) -> str:
    return signing.dumps({"r": request.pk}, salt=ACK_SALT)


def read_ack_token(token: str) -> int:
    """Return the request id, or raise ``signing.BadSignature``."""
    max_age = settings.CORNERWATCH["ACK_LINK_DAYS"] * 86400
    data = signing.loads(token, salt=ACK_SALT, max_age=max_age)
    return int(data["r"])


def absolute(path: str) -> str:
    return f"{settings.CORNERWATCH['SITE_URL']}{path}"


def monuments_csv(perpetuations: list[Perpetuation]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(
        [
            "identifier",
            "kind",
            "corner_type",
            "description",
            "record_reference",
            "latitude",
            "longitude",
            "distance_to_work_zone_ft",
            "status",
        ]
    )
    for p in perpetuations:
        m = p.monument
        writer.writerow(
            [
                m.identifier,
                m.get_kind_display(),
                m.corner_type,
                m.description,
                m.record_reference,
                f"{m.geom.y:.7f}",
                f"{m.geom.x:.7f}",
                f"{p.distance_ft:.1f}",
                p.get_status_display(),
            ]
        )
    return out.getvalue()


def build_request_email(
    request: PerpetuationRequest,
    targets: list[Perpetuation],
    *,
    cc: list[str] | None = None,
    note: str = "",
) -> EmailMultiAlternatives:
    project = request.project
    cfg = settings.CORNERWATCH
    context = {
        "request": request,
        "project": project,
        "targets": targets,
        "note": note,
        "agency_name": cfg["AGENCY_NAME"],
        "statute": cfg["STATUTE"],
        "project_url": absolute(project.get_absolute_url()),
        "field_url": absolute(reverse("project-field", args=[project.pk])),
        "ack_url": absolute(reverse("request-ack", args=[ack_token(request)])),
        "is_reminder": request.kind == PerpetuationRequest.Kind.REMINDER,
        "countdown": project.countdown_label(),
    }
    prefix = "Reminder: " if context["is_reminder"] else ""
    subject = f"{prefix}Monument perpetuation required - {project.number} {project.name}"
    subject = " ".join(subject.split())  # no line breaks in headers
    text = render_to_string("email/perpetuation_request.txt", context)
    html = render_to_string("email/perpetuation_request.html", context)
    reply_to = [cfg["COORDINATOR_EMAIL"]] if cfg["COORDINATOR_EMAIL"] else None
    message = EmailMultiAlternatives(
        subject=subject[:255],
        body=text,
        to=[request.recipient_email],
        cc=cc or None,
        reply_to=reply_to,
    )
    message.attach_alternative(html, "text/html")
    message.attach(
        f"{project.number.replace(' ', '_')}_monuments.csv",
        monuments_csv(targets),
        "text/csv",
    )
    return message
