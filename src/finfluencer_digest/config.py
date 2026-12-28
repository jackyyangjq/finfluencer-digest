"""Load config.yaml and .env. Secrets are read from environment variables only, never from config.yaml."""
from __future__ import annotations

from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

try:
    from dotenv import load_dotenv
except ImportError:  # optional: a scheduled run gets its secrets from the environment
    load_dotenv = None

LOCAL_TZ = ZoneInfo("Europe/London")  # digest dates and the scheduling gate follow UK time


def load_env(root: Path) -> None:
    """Add the variables of ``root/.env``, if there is one, to the environment."""
    if load_dotenv:
        load_dotenv(root / ".env")


def load_config(path: Path | str) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))
