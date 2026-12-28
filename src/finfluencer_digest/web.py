"""HTTP GET for the sources that have no client library: channel feeds, the X posts API and news."""
from __future__ import annotations

from urllib.request import Request, urlopen


def http_get(url: str, *, headers: dict[str, str] | None = None, timeout: float = 30) -> bytes:
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0", **(headers or {})}), timeout=timeout) as r:
        return r.read()
