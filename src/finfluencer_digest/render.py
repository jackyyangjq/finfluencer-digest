"""Build the digest as Markdown and convert it to HTML for the email."""
from __future__ import annotations

import re
from collections.abc import Collection

import markdown

from .aggregate import STANCES, canonical_symbol, stance_label, stock_mentions
from .i18n import join, t

MAX_POINTS = 3  # per video; the remaining points, facts and risks only feed the consensus section
MINE = "⭐ "  # marks stocks the reader holds or follows


def digest_title(with_portfolio: bool) -> str:
    return t("digest.title_with_portfolio" if with_portfolio else "digest.title")


def build_digest(date_label: str, results: list, synthesis: str, *, failures: Collection[str] = (),
                 skipped: Collection[tuple] = (), watch: Collection[str] = (), held: Collection[str] = (),
                 aliases: dict | None = None, portfolio_md: str = "", portfolio_detail: str = "",
                 usage_line: str = "") -> str:
    """The digest in reading order: portfolio overview, consensus, watchlist, stock table, key points per commentator,
    portfolio detail, then what was skipped or failed.

    ``aliases`` comes from ``aggregate.symbol_aliases``; mentions, watchlist and holdings are all compared by
    canonical symbol.
    """
    out = [f"# {t('digest.heading', title=digest_title(bool(portfolio_md)), date=date_label)}", "",
           t("digest.disclaimer"), ""]
    if portfolio_md:
        out += [portfolio_md, ""]
    if results:
        out += _commentary(results, synthesis, watch, held, aliases)
    else:
        out += [f"## {t('digest.empty_heading')}", "", t("digest.no_videos"), ""]
    if portfolio_detail:
        out += [portfolio_detail, ""]
    if skipped:
        out += ["---", "", t("digest.skipped"), ""]
        out += [f"- {t('digest.skipped_item', channel=v['channel'], title=v['title'])}" for v, _ in skipped] + [""]
    if failures:
        out += ["---", "", t("digest.failures"), "", *(f"- {f}" for f in failures), ""]
    if usage_line:
        out += ["---", "", usage_line, ""]
    return "\n".join(out)


def _commentary(results: list, synthesis: str, watch: Collection[str], held: Collection[str],
                aliases: dict | None) -> list[str]:
    channels = list(dict.fromkeys(v["channel"] for v, _ in results))
    n_accounts = sum(v["id"].startswith("x:") for v, _ in results)
    if n_accounts == len(results):
        items = t("digest.coverage_accounts_only", n=n_accounts)
    else:
        items = t("digest.coverage_videos", n=len(results) - n_accounts)
        items += t("digest.coverage_accounts", n=n_accounts) if n_accounts else ""
    heading = t("digest.synthesis_heading" if len(channels) > 1 else "digest.single_heading")

    mentions = stock_mentions(results, aliases)
    watch = {canonical_symbol(s, aliases) for s in watch}
    held = {canonical_symbol(s, aliases) for s in held}
    return [f"## {heading}", "", t("digest.coverage", items=items, n=len(channels), names=join(channels)), "",
            synthesis, "",
            *_watchlist(mentions, watch - held),  # held stocks already have a card in the portfolio section
            *_stock_table(mentions, watch | held),
            *_key_points(results, channels)]


def _watchlist(mentions: dict, symbols: set[str]) -> list[str]:
    hits = [s for s in sorted(symbols) if s in mentions]
    if not hits:
        return []
    out = [f"## {t('digest.watchlist_heading')}", ""]
    for symbol in hits:
        m = mentions[symbol]
        out += [t("digest.stock_title", symbol=symbol, name=m["name"]), ""]
        out += [f"- {t('digest.view', channel=channel, stance=stance_label(stance), reason=reason)}"
                for channel, stance, reason in m["reasons"]]
        out.append("")
    return out


def _stock_table(mentions: dict, mine: set[str]) -> list[str]:
    """Stocks mentioned by two or more commentators, and any stock of the reader's own."""
    def commentators(m: dict) -> set[str]:
        return {channel for code in STANCES for channel in m[code]}

    def cell(names: list[str]) -> str:
        return t("digest.table_cell", n=len(names), names=join(names)) if names else ""

    listed = {s: m for s, m in mentions.items() if len(commentators(m)) >= 2 or s in mine}
    if not listed:
        return []
    out = [f"## {t('digest.mentions_heading')}", "", t("digest.table_header"), "|---|---|---|---|---|"]
    for symbol, m in sorted(listed.items(), key=lambda item: -sum(len(item[1][code]) for code in STANCES)):
        name = m["name"].replace("|", "/")  # a pipe would shift the table columns
        cells = " | ".join(cell(m[code]) for code in STANCES)
        out.append(f"| {MINE if symbol in mine else ''}{symbol} | {name} | {cells} |")
    return [*out, ""]


def _key_points(results: list, channels: list[str]) -> list[str]:
    out = [f"## {t('digest.points_heading')}", ""]
    for v, summary in sorted(results, key=lambda r: channels.index(r[0]["channel"])):
        out += [f"### {t('digest.item_title', channel=v['channel'], title=v['title'], url=v['url'])}", ""]
        if v.get("note"):
            out += [f"*{v['note']}*", ""]
        out += [t("digest.one_line", text=summary.one_line), ""]
        if summary.main_points:
            out += [f"- {point}" for point in summary.main_points[:MAX_POINTS]] + [""]
    return out


HTML_TEMPLATE = """<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><style>
body{{font-family:{font_family};max-width:760px;margin:auto;line-height:1.6;color:#222;padding:0 8px}}
h1{{font-size:22px}} h2{{font-size:19px;border-bottom:1px solid #ddd;padding-bottom:4px}} h3{{font-size:16px}} ul{{padding-left:20px}}
table{{border-collapse:collapse}} td,th{{border:1px solid #ddd;padding:4px 6px;font-size:14px;text-align:left}}
</style></head><body>{body}</body></html>"""  # noqa: E501

LIST_ITEM = re.compile(r"\s*([-*+]|\d+\.)\s")


def fix_md_lists(md_text: str) -> str:
    """Add the blank lines around lists and the four-space indent of nested lists that Python-Markdown requires.

    Text written by Gemini often has neither, and would render as one run-on paragraph.
    """
    out = []
    for line in md_text.splitlines():
        line = re.sub(r"^ {2,3}(?=[-*+] |\d+\. )", "    ", line)
        prev = out[-1] if out else ""
        is_item = bool(LIST_ITEM.match(line))
        prev_in_list = bool(LIST_ITEM.match(prev)) or prev.startswith(" ")
        entering = is_item and not prev_in_list
        leaving = line.strip() and not is_item and not line.startswith(" ") and prev_in_list
        if prev.strip() and (entering or leaving):
            out.append("")
        out.append(line)
    return "\n".join(out)


def to_html(md: str) -> str:
    body = markdown.markdown(fix_md_lists(md), extensions=["tables"])
    return HTML_TEMPLATE.format(font_family=t("mail.font_family"), body=body)
