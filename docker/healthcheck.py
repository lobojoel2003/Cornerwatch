"""Container health check: GET /healthz with a Host header Django will accept."""

import os
import sys
import urllib.request

allowed = os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost")
hosts = [h.strip() for h in allowed.split(",") if h.strip()]
host = next((h.lstrip(".") for h in hosts if h != "*"), "localhost")
request = urllib.request.Request(
    "http://127.0.0.1:8000/healthz",
    headers={"Host": host, "X-Forwarded-Proto": "https"},
)
try:
    with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - fixed local URL
        sys.exit(0 if response.status == 200 else 1)
except Exception as exc:
    print(f"unhealthy: {exc}", file=sys.stderr)
    sys.exit(1)
