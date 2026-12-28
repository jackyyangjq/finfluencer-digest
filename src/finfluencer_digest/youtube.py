"""Find new videos: read each channel's RSS feed, or the YouTube Data API when the feed fails, then filter."""
from __future__ import annotations

import datetime as dt
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode

from .i18n import t
from .llm import short_error
from .web import http_get

ATOM_NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015"}


def videos_from_rss(channel_id: str) -> list[dict]:
    return parse_feed(http_get(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"))


def parse_feed(xml: bytes) -> list[dict]:
    """The videos in a channel's Atom feed. The demo calls this directly on its bundled feeds."""
    root = ET.fromstring(xml)
    videos = []
    for entry in root.findall("a:entry", ATOM_NS):
        link = entry.find("a:link", ATOM_NS).get("href", "")
        videos.append({
            "id": entry.find("yt:videoId", ATOM_NS).text,
            "title": entry.find("a:title", ATOM_NS).text or "",
            "published": dt.datetime.fromisoformat(entry.find("a:published", ATOM_NS).text),
            "is_short": "/shorts/" in link,
        })
    return videos


def videos_from_api(channel_id: str, api_key: str) -> list[dict]:
    """The same list from the YouTube Data API, for when RSS is down. The API does not say which videos are Shorts."""
    query = urlencode({"part": "snippet", "playlistId": "UU" + channel_id[2:], "maxResults": 10, "key": api_key})
    data = json.loads(http_get(f"https://www.googleapis.com/youtube/v3/playlistItems?{query}"))
    return [{
        "id": item["snippet"]["resourceId"]["videoId"],
        "title": item["snippet"]["title"],
        "published": dt.datetime.fromisoformat(item["snippet"]["publishedAt"].replace("Z", "+00:00")),
        "is_short": False,
    } for item in data.get("items", [])]


def find_new_videos(cfg: dict, seen: dict, *, now: dt.datetime, fetch_rss=videos_from_rss,
                    fetch_api=videos_from_api, yt_key: str | None = None) -> tuple[list[dict], list[str]]:
    """Unprocessed videos of the last ``lookback_hours``, and a message for every channel that could not be read.

    ``now`` must be timezone-aware. The YouTube Data API is used only when RSS fails and ``yt_key`` is set.
    """
    since = now - dt.timedelta(hours=cfg["lookback_hours"])
    limit = cfg["max_videos_per_channel"]
    picked, errors = [], []
    for ch in cfg["channels"]:
        try:
            videos = fetch_rss(ch["id"])
        except Exception as e:
            try:
                if not yt_key:
                    raise
                videos = fetch_api(ch["id"], yt_key)
            except Exception:
                errors.append(t("pipeline.channel_failed", channel=ch["name"], error=short_error(e)))
                continue
        fresh = [v for v in videos
                 if v["published"] >= since and v["id"] not in seen
                 and not (v["is_short"] and cfg.get("skip_shorts", True))]
        fresh.sort(key=lambda v: v["published"], reverse=True)
        if len(fresh) > limit:
            print(t("pipeline.videos_deferred", channel=ch["name"], n=len(fresh) - limit))
        for turn, v in enumerate(fresh[:limit]):
            v["channel"] = ch["name"]
            v["url"] = f"https://www.youtube.com/watch?v={v['id']}"
            picked.append((turn, v))
    # The newest video of every channel first, then the second newest: when time or quota runs out,
    # the channels at the end of the list are not always the ones left out.
    return [v for _, v in sorted(picked, key=lambda pair: pair[0])], errors


def find_channel_id(handle: str) -> str | None:
    handle = handle if handle.startswith("@") else "@" + handle
    html = http_get(f"https://www.youtube.com/{quote(handle)}").decode("utf-8", "ignore")
    m = (re.search(r"feeds/videos\.xml\?channel_id=(UC[\w-]{22})", html)
         or re.search(r'"externalId":"(UC[\w-]{22})"', html))
    return m.group(1) if m else None
