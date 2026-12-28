"""Read recent posts of X (Twitter) accounts through the free public FxTwitter API.

It needs neither a key nor an X account, but it is unofficial and can stop working at any time. An outage is
therefore mentioned in the digest only on Mondays and never affects the rest of the run.
"""
from __future__ import annotations

import datetime as dt
import json

from .i18n import prompt
from .web import http_get

FX_URL = "https://api.fxtwitter.com/2/profile/{handle}/statuses?count=40"


def fetch_statuses(handle: str) -> dict:
    """The raw JSON that the API returns for an account's latest posts."""
    return json.loads(http_get(FX_URL.format(handle=handle)))


def recent_posts(handle: str, since: dt.datetime, seen: dict, *, fetch=fetch_statuses) -> list[dict]:
    """Original posts (no reposts) published after ``since`` and not yet processed, newest first."""
    posts = []
    for status in fetch(handle).get("results") or []:
        created = dt.datetime.fromtimestamp(status["created_timestamp"], dt.UTC)
        key = f"x:{status['id']}"
        if created >= since and key not in seen and not status.get("reposted_by"):
            posts.append({"key": key, "time": created, "text": status.get("text") or "", "url": status.get("url", "")})
    return sorted(posts, key=lambda p: p["time"], reverse=True)


def prompt_for(account: dict, posts: list[dict]) -> str:
    body = "\n\n".join(f"[{p['time']:%m-%d %H:%M} UTC] {p['text']}" for p in posts)
    return prompt("x_posts", handle=account["handle"], account=account["name"], n=len(posts), posts=body)
