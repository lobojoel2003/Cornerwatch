"""Version and build metadata.

The semantic version comes from ``cornerwatch.__version__``. The build number,
commit and build date are stamped into the Docker image by CI through
environment variables, so a running instance can always say exactly which
build it is.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

from cornerwatch import __version__

BASE_DIR = Path(__file__).resolve().parent.parent


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short=12", "HEAD"],
            cwd=BASE_DIR,
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


@dataclass(frozen=True)
class BuildInfo:
    version: str
    build: str
    commit: str
    built_at: str
    channel: str

    @property
    def label(self) -> str:
        """Human readable label, e.g. ``v1.0.0 (build 42, 1a2b3c4d5e6f)``."""
        details = []
        if self.build:
            details.append(f"build {self.build}")
        if self.commit:
            details.append(self.commit[:12])
        suffix = f" ({', '.join(details)})" if details else ""
        return f"v{self.version}{suffix}"

    def as_dict(self) -> dict[str, str]:
        data = asdict(self)
        data["label"] = self.label
        return data


@lru_cache(maxsize=1)
def get_build_info() -> BuildInfo:
    return BuildInfo(
        version=__version__,
        build=os.environ.get("CORNERWATCH_BUILD", "").strip(),
        commit=os.environ.get("CORNERWATCH_COMMIT", "").strip() or _git_commit(),
        built_at=os.environ.get("CORNERWATCH_BUILT_AT", "").strip(),
        channel=os.environ.get("CORNERWATCH_CHANNEL", "dev").strip() or "dev",
    )
