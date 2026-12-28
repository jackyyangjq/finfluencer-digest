"""The digest as Markdown and HTML."""
from finfluencer_digest import i18n
from finfluencer_digest.render import build_digest, fix_md_lists, to_html


def table(md: str) -> str:
    return md.split("## Stock mentions", 1)[1].split("## Key points by commentator", 1)[0]


def test_build_digest_sections(make_result):
    results = [make_result("A", "NVDA", "bullish", vid="v1"), make_result("B", "NVDA", "bearish", vid="v2")]
    md = build_digest("2026-09-23", results, "The synthesis", watch={"NVDA", "TSLA"}, usage_line="Usage: x")
    assert md.startswith("# Market Commentary Digest - 2026-09-23")
    assert "## Consensus and disagreements" in md
    assert "Today's digest covers 2 new videos, by 2 commentators: A, B." in md
    assert "## Your watchlist" in md and "**NVDA** (NVDA)" in md and "- A (bullish): r" in md
    assert "| ⭐ NVDA | NVDA | 1 (A) | 1 (B) |  |" in table(md)
    assert md.count("### ") == 2 and md.rstrip().endswith("Usage: x")


def test_build_digest_in_chinese(make_result):
    i18n.use("zh")
    results = [make_result("A", "NVDA", "看多", vid="v1"), make_result("B", "NVDA", "看空", vid="v2")]
    md = build_digest("2026-09-23", results, "汇总文字", watch={"NVDA"})
    assert md.startswith("# 财经博主日报 · 2026-09-23")
    assert "## 今日共识与分歧" in md and "今天整理了 2 个新视频，来自 2 位博主：A、B。" in md
    assert "| ⭐ NVDA | NVDA | 1（A） | 1（B） |  |" in md and "- A（看多）：r" in md


def test_coverage_line_counts_videos_and_accounts_separately(make_result):
    one = build_digest("d", [make_result("A", "NVDA", "bullish")], "s")
    assert "## Today's commentary" in one and "Today's digest covers 1 new video by A." in one
    results = [make_result("A", "NVDA", "bullish"), make_result("B (X)", "NVDA", "bullish", vid="x:b:2026-09-23")]
    assert "covers 1 new video and posts from 1 X account, by 2 commentators: A, B (X)." in build_digest(
        "d", results, "s")
    assert "Today's digest covers posts from 1 X account by B (X)." in build_digest("d", results[1:], "s")


def test_held_stocks_are_left_out_of_the_watchlist_and_the_title_changes(make_result):
    md = build_digest("d", [make_result("A", "NVDA", "bullish")], "s", watch={"NVDA"}, held={"NVDA"},
                      portfolio_md="## Holdings\n\n(sample)")
    assert md.startswith("# Investment Digest - d") and "## Your watchlist" not in md and "## Holdings" in md


def test_build_digest_empty_and_failures():
    md = build_digest("d", [], "", failures=["channel A failed"])
    assert "No new videos were summarized today." in md and "- channel A failed" in md


def test_same_company_shares_one_starred_row(make_result):
    results = [make_result("A", "GOOGL", "bullish", vid="v1"), make_result("B", "GOOG", "neutral", vid="v2")]
    md = build_digest("d", results, "s", held={"GOOG"})
    assert table(md).count("\n|") == 3, "header, separator and one merged row"
    assert "| ⭐ GOOG | GOOGL | 1 (A) |  | 1 (B) |" in table(md)


def test_table_lists_only_stocks_mentioned_twice_or_owned_by_the_reader(make_result):
    results = [make_result("A", "NVDA", "bullish", vid="v1"), make_result("B", "NVDA", "bearish", vid="v2"),
               make_result("A", "AMD", "bullish", vid="v3"), make_result("B", "TSLA", "bearish", vid="v4")]
    rows = table(build_digest("d", results, "s", watch={"TSLA"}))
    assert "NVDA" in rows and "⭐ TSLA" in rows and "AMD" not in rows


def test_key_points_are_capped_and_leave_out_facts_and_risks(make_result):
    v, s = make_result("A", "NVDA", "bullish")
    s = s.model_copy(update={"main_points": ["one", "two", "three", "four"], "key_facts": ["a fact"],
                             "risks": ["a risk"]})
    md = build_digest("d", [(v, s)], "s")
    assert "- three" in md and "- four" not in md and "a fact" not in md and "a risk" not in md


def test_fix_md_lists_adds_blank_lines_and_indents_sublists():
    src = "Paragraph\n- one\n  - nested\n- two\nEnd"
    assert fix_md_lists(src) == "Paragraph\n\n- one\n    - nested\n- two\n\nEnd"


def test_html_renders_lists_and_uses_fonts_for_the_language():
    html = to_html("# Title\nText\n- one\n- two")
    assert "<h1>Title</h1>" in html and html.count("<li>") == 2 and "Segoe UI" in html
    i18n.use("zh")
    assert "PingFang SC" in to_html("x")
