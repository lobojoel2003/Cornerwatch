"""Site-wide endpoints: health, version, protected files and the offline app shell."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import connection
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.cache import cache_control, never_cache
from django.views.decorators.http import require_GET

from cornerwatch.buildinfo import get_build_info


@require_GET
@never_cache
def healthz(request: HttpRequest) -> JsonResponse:
    """Liveness and readiness probe: checks the database and PostGIS."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT postgis_lib_version()")
            postgis = cursor.fetchone()[0]
    except Exception as exc:  # pragma: no cover - exercised only when the DB is down
        return JsonResponse({"status": "error", "detail": str(exc)}, status=503)
    return JsonResponse({"status": "ok", "version": get_build_info().version, "postgis": postgis})


@require_GET
def version(request: HttpRequest) -> JsonResponse:
    return JsonResponse(get_build_info().as_dict())


@require_GET
@login_required
@cache_control(private=True, max_age=86400)
def protected_file(request: HttpRequest, path: str) -> FileResponse:
    """Serve uploaded photos and corner records to signed-in users only."""
    root = Path(settings.MEDIA_ROOT).resolve()
    target = (root / path).resolve()
    if root not in target.parents or not target.is_file():
        raise Http404("File not found")
    content_type, _ = mimetypes.guess_type(target.name)
    response = FileResponse(
        target.open("rb"), content_type=content_type or "application/octet-stream"
    )
    if request.GET.get("download"):
        response["Content-Disposition"] = f'attachment; filename="{target.name}"'
    return response


@require_GET
def service_worker(request: HttpRequest) -> HttpResponse:
    response = render(
        request,
        "sw.js",
        {"cache_version": get_build_info().label},
        content_type="application/javascript",
    )
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


@require_GET
def manifest(request: HttpRequest) -> HttpResponse:
    return render(request, "manifest.webmanifest", content_type="application/manifest+json")


@require_GET
def offline(request: HttpRequest) -> HttpResponse:
    return render(request, "offline.html")
