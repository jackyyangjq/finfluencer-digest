"""What persists between runs: processed videos and posts, recorded stock calls, and the digest archive."""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

KEEP_DAYS = 60  # well beyond the lookback window, so that a processed video is not picked up again


class Paths:
    """Every file location, relative to one root: the directory of the configuration file."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.state_file = self.root / "state" / "seen.json"
        self.calls_file = self.root / "data" / "calls.jsonl"  # raw material for measuring commentators' hit rates
        self.digest_dir = self.root / "digests"
        self.holdings_root = self.root  # holds the manual holdings file and the portfolio/*.json snapshots

    @classmethod
    def from_config(cls, config_path: Path | str) -> Paths:
        return cls(Path(config_path).resolve().parent)


def load_seen(paths: Paths) -> dict:
    return json.loads(paths.state_file.read_text(encoding="utf-8")) if paths.state_file.exists() else {}


def save_seen(paths: Paths, seen: dict, today: dt.date) -> None:
    cutoff = (today - dt.timedelta(days=KEEP_DAYS)).isoformat()
    seen = {key: day for key, day in seen.items() if day >= cutoff}
    paths.state_file.parent.mkdir(exist_ok=True)
    paths.state_file.write_text(json.dumps(seen, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


def save_calls(paths: Paths, rows: list[dict]) -> None:
    paths.calls_file.parent.mkdir(exist_ok=True)
    with paths.calls_file.open("a", encoding="utf-8") as f:
        f.writelines(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
