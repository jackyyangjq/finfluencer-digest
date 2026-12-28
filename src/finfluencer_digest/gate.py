"""Decide whether a scheduled trigger should produce today's digest.

Schedulers such as GitHub Actions delay, drop and repeat triggers. The workflow therefore fires several times a day,
and this check keeps it to one digest a day.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

from .i18n import t


def should_run(now_london: dt.datetime, digest_dir: Path, earliest_hour: int = 8) -> tuple[bool, str]:
    """Returns ``(run now, reason for not running)``.

    A run is due once ``earliest_hour`` has passed and today's digest does not exist. If yesterday was missed
    altogether, it is due at any hour. A missing ``digest_dir`` means that nothing was ever sent.
    """
    today = now_london.date()

    def sent(day: dt.date) -> bool:
        return (digest_dir / f"{day.isoformat()}.md").exists()

    if sent(today):
        return False, t("gate.already_sent", date=today)
    if now_london.hour < earliest_hour and sent(today - dt.timedelta(days=1)):
        return False, t("gate.too_early", hour=earliest_hour)
    return True, ""
