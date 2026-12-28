"""Combine the structured summaries: count stances per stock and find consensus and disagreement.

Everything here works on canonical stance codes, whatever language the model answered in. No I/O.
"""
from __future__ import annotations

from collections import defaultdict
from functools import cache

from . import i18n

STANCES = ("bullish", "bearish", "neutral")

# Different tickers of one company or one index, mapped to the ticker used everywhere: in the stock table,
# to match holdings and to mark the reader's own stocks.
SAME_COMPANY = {
    "GOOGL": "GOOG",
    "BRK.A": "BRK.B", "BRK-A": "BRK.B", "BRK/A": "BRK.B", "BRKA": "BRK.B",
    "BRK-B": "BRK.B", "BRK/B": "BRK.B", "BRKB": "BRK.B",
    "TSMC": "TSM", "2330": "TSM", "2330.TW": "TSM",
    # Index symbols, and funds that track the same index or a very close one
    **dict.fromkeys(("SPX", "^SPX", ".SPX", "^GSPC", "GSPC", ".INX", "INX", "VOO", "IVV"), "SPY"),
    **dict.fromkeys(("NDX", "^NDX", ".NDX", "QQQM"), "QQQ"),
    **dict.fromkeys(("SOX", "^SOX", ".SOX"), "SOXX"),
    **dict.fromkeys(("DJI", "^DJI", ".DJI"), "DIA"),
}


@cache
def _stance_codes() -> dict[str, str]:
    return {i18n.catalog(language)[f"stance.{code}"].casefold(): code
            for language in i18n.LANGUAGES for code in STANCES}


def stance_code(text: str, default: str = "neutral") -> str:
    """The canonical code for a stance as the model wrote it, in any supported language, or ``default`` if unknown."""
    return _stance_codes().get(text.casefold(), default)


def stance_label(stance: str) -> str:
    """The label of a stance code in the active language. Any other text is a stance kept as recorded: unchanged."""
    return i18n.t(f"stance.{stance}") if stance in STANCES else stance


def norm_symbol(symbol: str) -> str:
    return symbol.strip().upper().lstrip("$")


def symbol_aliases(cfg: dict | None) -> dict[str, str]:
    """The built-in ticker map plus the optional ``symbol_aliases`` of config.yaml, such as ``{GOOGL: GOOG}``.

    The configuration wins: built-in entries that point at a ticker the user has remapped are dropped, otherwise the
    two maps would send a symbol back and forth.
    """
    extra = {norm_symbol(str(k)): norm_symbol(str(v)) for k, v in ((cfg or {}).get("symbol_aliases") or {}).items()}
    base = {k: v for k, v in SAME_COMPANY.items() if v not in extra}
    return {**base, **extra}


def canonical_symbol(symbol: str, aliases: dict[str, str] | None = None) -> str:
    """Normalize a ticker and merge the tickers of one company into one: ``$googl`` becomes ``GOOG``."""
    aliases = SAME_COMPANY if aliases is None else aliases
    s, seen = norm_symbol(symbol), set()
    while s in aliases and s not in seen:
        seen.add(s)
        s = aliases[s]
    return s


def _index_name(symbol: str) -> str | None:
    """A fixed name for merged index tickers; otherwise the SPY row could carry the name of some other fund."""
    key = f"index_names.{symbol}"
    return i18n.t(key) if i18n.has(key) else None


def stock_mentions(results: list, aliases: dict[str, str] | None = None) -> dict[str, dict]:
    """Per stock: its name, the commentators holding each stance, and every ``(commentator, stance, reason)``."""
    mentions = defaultdict(lambda: {"name": "", **{code: [] for code in STANCES}, "reasons": []})
    for v, summary in results:
        for view in summary.stocks:
            symbol = canonical_symbol(view.symbol, aliases)
            if not symbol:
                continue
            stance, m = stance_code(view.stance), mentions[symbol]
            m["name"] = _index_name(symbol) or m["name"] or view.name
            if v["channel"] not in m[stance]:
                m[stance].append(v["channel"])
            m["reasons"].append((v["channel"], stance, view.reason))
    return mentions


def stance_roster(mentions: dict[str, dict]) -> dict[str, dict]:
    """Decide in code which stocks show consensus and which disagreement; Gemini only writes it up.

    Consensus needs two or more commentators on one side and none on the other; disagreement needs both sides.
    Neutral mentions are not a position and do not count. When a run catches up on several days, one commentator can
    appear on both sides of a stock; such a commentator counts for neither, though the stock table lists both.
    """
    consensus, disagreements = {}, {}
    for symbol, m in mentions.items():
        both = set(m["bullish"]) & set(m["bearish"])
        views = {code: names for code in ("bullish", "bearish") if (names := [n for n in m[code] if n not in both])}
        if len(views) == 2:
            disagreements[symbol] = views
        elif views and len(next(iter(views.values()))) >= 2:
            consensus[symbol] = views
    return {"consensus": consensus, "disagreements": disagreements}


def call_rows(date: str, results: list) -> list[dict]:
    """One row per stock call, appended to data/calls.jsonl so that each commentator's hit rate can be measured later.

    Symbol and stance are stored as the model gave them, not merged or translated: the record stays independent of the
    alias map and of the language setting.
    """
    return [{"date": date, "channel": v["channel"], "video_id": v["id"], "symbol": norm_symbol(view.symbol),
             "name": view.name, "stance": view.stance, "reason": view.reason}
            for v, summary in results for view in summary.stocks if norm_symbol(view.symbol)]
