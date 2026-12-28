"""What the tracked commentators said about the holdings over the last few days."""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

from ..aggregate import canonical_symbol, stance_code, stance_label
from ..config import LOCAL_TZ
from ..i18n import t
from .holdings import base_symbol


def blogger_views(held: dict[str, str], today_rows: list[dict], days: int, calls_file: Path,
                  aliases: dict | None = None) -> dict[str, list[dict]]:
    """Views of the last ``days`` days, today included, oldest first, per Yahoo ticker.

    ``held`` maps canonical tickers to Yahoo tickers. Both sides go through ``canonical_symbol``, so a call on GOOGL
    reaches a GOOG holding. When the two differ, the view names the ticker that was meant: QQQ and QQQM track the same
    index, but one costs more than twice the other, so a price level for one is wrong for the other.

    ``stance`` is a canonical code. A recorded stance that is none of the three, such as "cautiously optimistic", is
    kept as it is: it is shown, but not counted.
    """
    since = (dt.datetime.now(LOCAL_TZ).date() - dt.timedelta(days=days - 1)).isoformat()
    past = ([json.loads(line) for line in calls_file.read_text(encoding="utf-8").splitlines()]
            if calls_file.exists() else [])
    views, seen = defaultdict(list), set()
    for call in past + today_rows:
        said = base_symbol(call["symbol"])
        symbol = canonical_symbol(said, aliases)
        key = (call["video_id"], symbol)
        if call["date"] < since or symbol not in held or key in seen:
            continue
        seen.add(key)
        reason = call["reason"]
        if said != base_symbol(held[symbol]):
            reason = t("portfolio.commentary.other_symbol", symbol=said, reason=reason)
        views[held[symbol]].append({"date": call["date"], "channel": call["channel"],
                                    "stance": stance_code(call["stance"], default=call["stance"]), "reason": reason})
    for v in views.values():
        v.sort(key=lambda x: x["date"])
    return views


def view_text(view: dict) -> str:
    return t("portfolio.commentary.view", date=view["date"][5:], channel=view["channel"],
             stance=stance_label(view["stance"]), reason=view["reason"])
