"""Runtime settings, read from environment variables (MEDNAV_*) or a .env file at the repo root.

MEDNAV_KB_BUILD     folder of the compiled pack.json (default kb/build)
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    kb_build_dir: Path


def read_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment over the repo's .env file; `env` replaces both (for tests)."""
    if env is not None:
        return dict(env)
    values: dict[str, str] = {}
    path = REPO_ROOT / ".env"
    if path.exists():
        for line in path.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values[key.strip()] = value.strip().strip('"')
    return {**values, **os.environ}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    e = read_env(env)
    return Settings(kb_build_dir=Path(e.get("MEDNAV_KB_BUILD", str(REPO_ROOT / "kb" / "build"))))
