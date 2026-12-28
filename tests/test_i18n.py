"""The two languages must stay interchangeable: same keys, same placeholders, nothing left untranslated."""
import ast
import re
from itertools import product
from pathlib import Path
from string import Formatter

import pytest

from finfluencer_digest import i18n
from finfluencer_digest.schemas import VideoSummary, localized

ROOT = Path(i18n.__file__).parent
CODE = {p: ast.parse(p.read_text(encoding="utf-8")) for p in ROOT.rglob("*.py")}
EN, ZH = i18n.catalog("en"), i18n.catalog("zh")
ANY = r"[\w.]+"  # part of a key that is only known at run time
CJK = re.compile("[\u2018-\u201d\u2026\u3000-\u30ff\u3400-\u9fff\uf900-\ufaff\uff00-\uffef]")  # and fullwidth marks


def forms(message) -> list[str]:
    return list(message.values()) if isinstance(message, dict) else [message]


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in Formatter().parse(text) if name is not None}


def prompts(language: str) -> dict[str, str]:
    return {p.name: p.read_text(encoding="utf-8") for p in (ROOT / "prompts" / language).iterdir()}


def test_catalogs_have_the_same_keys():
    assert EN.keys() == ZH.keys()


def test_messages_take_the_same_placeholders():
    def fields(catalog):
        return {key: set().union(*map(placeholders, forms(message))) for key, message in catalog.items()}
    assert fields(EN) == fields(ZH)


@pytest.mark.parametrize("catalog", [EN, ZH], ids=["en", "zh"])
def test_every_value_is_text_or_a_plural_that_counts_n(catalog):
    for key, message in catalog.items():
        assert all(isinstance(form, str) for form in forms(message)), key
        if isinstance(message, dict):
            assert message.keys() == {"one", "other"} and "n" in placeholders(message["other"]), key


def test_english_text_contains_no_chinese_characters_or_punctuation():
    texts = {key: form for key, message in EN.items() for form in forms(message)} | prompts("en")
    assert [name for name, text in texts.items() if CJK.search(text)] == []


def test_prompts_exist_in_both_languages_with_the_same_placeholders():
    en, zh = prompts("en"), prompts("zh")
    assert en.keys() == zh.keys()
    for name in en:
        assert placeholders(en[name]) == placeholders(zh[name]), name


def key_patterns(node: ast.AST) -> list[str]:
    """Regular expressions for the keys an expression can stand for: a literal, an f-string, or a choice of two."""
    match node:
        case ast.Constant(value=str(text)):
            return [re.escape(text)]
        case ast.IfExp(body=first, orelse=second):
            return key_patterns(first) + key_patterns(second)
        case ast.FormattedValue(value=value):
            return key_patterns(value)
        case ast.JoinedStr(values=parts):
            return ["".join(combination) for combination in product(*map(key_patterns, parts))]
    return [ANY]


def matches(pattern: str) -> set[str]:
    return {key for key in EN if re.fullmatch(pattern, key)}


def test_every_message_the_code_asks_for_exists():
    calls = [node for tree in CODE.values() for node in ast.walk(tree) if isinstance(node, ast.Call) and node.args
             and getattr(node.func, "id", getattr(node.func, "attr", None)) == "t"]
    asked = {pattern for call in calls for pattern in key_patterns(call.args[0])}
    assert len(asked) > 100
    assert [pattern for pattern in asked if not matches(pattern)] == []


def test_every_message_is_used_by_the_code():
    strings = [node for tree in CODE.values() for node in ast.walk(tree)
               if isinstance(node, ast.JoinedStr) or isinstance(node, ast.Constant) and isinstance(node.value, str)]
    patterns = {pattern for node in strings for pattern in key_patterns(node)
                if re.search(r"[a-z]", rest := pattern.replace(ANY, "")) and re.search(r"[._]", rest)}
    assert EN.keys() - set().union(*map(matches, patterns)) == set()


def test_code_contains_no_chinese_text():
    assert [p.name for p in CODE if CJK.search(p.read_text(encoding="utf-8"))] == []


def test_plural_picks_the_form_by_n():
    assert i18n.t("pipeline.videos_found", n=1) == "Found 1 new video"
    assert i18n.t("pipeline.videos_found", n=0) == "Found 0 new videos"
    i18n.use("zh")
    assert i18n.t("pipeline.videos_found", n=1) == "找到 1 个新视频"


def test_use_rejects_unknown_languages_and_keeps_the_active_one():
    i18n.use("zh")
    with pytest.raises(ValueError, match="en, zh"):
        i18n.use("fr")
    assert i18n.language() == "zh"
    i18n.use(None)
    assert i18n.language() == "en"


def test_response_schema_is_described_in_the_active_language():
    def descriptions():
        schema = localized(VideoSummary).model_json_schema()
        return [field["description"] for model in (schema, schema["$defs"]["StockView"])
                for field in model["properties"].values()]
    assert not any(CJK.search(text) for text in descriptions())
    i18n.use("zh")
    assert all(CJK.search(text) for text in descriptions())
