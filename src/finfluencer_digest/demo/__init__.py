"""Demo material: invented channels and posts plus recorded model replies, to run the whole pipeline without keys or
network access.

Each language has its own folder with the same layout:

``config.yaml``            the demo configuration
``rss/<channel ID>.xml``   channel feeds, in YouTube's format
``x/<handle>.json``        raw replies of the X posts API
``responses.json``         model replies by call label (``video:<video ID>``, ``x:<handle>``, ``synth``)

The tickers are real; the channels, posts, opinions and figures are not. Environment variables are ignored, and the
clock and the watchlist are fixed, so every run writes the same digest.
"""
from __future__ import annotations

import datetime as dt
import json
from collections.abc import Callable
from importlib.resources import files
from typing import NamedTuple

import yaml

from ..llm import RecordedGemini
from ..youtube import parse_feed

NOW = dt.datetime(2026, 9, 23, 9, 0, tzinfo=dt.UTC)
WATCH = frozenset({"NVDA"})  # a real run reads this from the WATCHLIST environment variable
TOKENS = (48000, 3000)  # input and output tokens booked per call, about what a real video costs


class Demo(NamedTuple):
    """The outside world as the pipeline sees it in demo mode."""

    cfg: dict
    fetch_rss: Callable[[str], list[dict]]  # channel ID -> videos
    fetch_x: Callable[[str], dict]  # X handle -> raw API reply
    llm: RecordedGemini
    now: dt.datetime
    watch: frozenset[str]


def load_demo(language: str) -> Demo:
    """The demo material in one language (a member of ``i18n.LANGUAGES``)."""
    root = files(__name__) / language

    def text(*parts: str) -> str:
        return root.joinpath(*parts).read_text(encoding="utf-8")

    return Demo(
        cfg=yaml.safe_load(text("config.yaml")),
        fetch_rss=lambda channel_id: parse_feed(text("rss", f"{channel_id}.xml").encode()),
        fetch_x=lambda handle: json.loads(text("x", f"{handle}.json")),
        llm=RecordedGemini(json.loads(text("responses.json")), tokens=TOKENS),
        now=NOW,
        watch=WATCH,
    )
