#!/usr/bin/env python3
"""Write the compose file attached to a release: pinned to the version, no build step.

Usage: scripts/release_compose.py 1.0.0 > cornerwatch-1.0.0-docker-compose.yml
"""

import re
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "docker-compose.yml"


def render(version: str) -> str:
    text = SOURCE.read_text(encoding="utf-8")
    text = re.sub(r"^    build:\n(?:      .*\n)+", "", text, flags=re.MULTILINE)
    text = text.replace("${CORNERWATCH_TAG:-latest}", f"${{CORNERWATCH_TAG:-{version}}}")
    text = text.replace("docker compose up --build", "docker compose up")
    return f"# Cornerwatch {version}\n" + text


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.stdout.write(render(sys.argv[1].lstrip("v")))
