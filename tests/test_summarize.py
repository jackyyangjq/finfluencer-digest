"""The requests sent to Gemini, and what is done with odd or missing replies."""
import json

import pytest

from finfluencer_digest import i18n
from finfluencer_digest.summarize import summarize_video, synthesize


class FakeLLM:
    def __init__(self, text="**Consensus**\n\n- x"):
        self.prompts, self.text = [], text

    def ask(self, models, *, label="", contents="", **kwargs):
        self.prompts.append(contents)
        return type("R", (), {"text": self.text})()


CFG = {"synth_models": ["m"]}


def test_synthesis_prompt_contains_the_verdicts_of_the_program(make_result):
    llm = FakeLLM()
    results = [make_result("A", "GOOGL", "bullish", vid="v1"), make_result("B", "GOOG", "bearish", vid="v2"),
               make_result("A", "TSM", "bullish", vid="v3"), make_result("C", "2330.TW", "bullish", vid="v4"),
               make_result("A", "NVDA", "neutral", vid="v5"), make_result("B", "NVDA", "neutral", vid="v6")]
    assert synthesize(llm, CFG, results).startswith("**Consensus**")
    prompt = llm.prompts[0]
    roster = json.loads(prompt.split("Consensus and disagreement lists:\n", 1)[1].split("\n", 1)[0])
    assert roster == {"Consensus": {"TSM": {"bullish": ["A", "C"]}},
                      "Disagreements": {"GOOG": {"bullish": ["A"], "bearish": ["B"]}}}
    assert "none added or left out" in prompt and "8 items at most" in prompt and "2 at most" in prompt


def test_synthesis_prompt_in_chinese(make_result):
    i18n.use("zh")
    llm = FakeLLM()
    synthesize(llm, CFG, [make_result("A", "TSM", "看多", vid="v1"), make_result("B", "TSM", "看多", vid="v2")])
    assert '{"共识": {"TSM": {"看多": ["A", "B"]}}, "分歧": {}}' in llm.prompts[0]
    assert '"博主": "A"' in llm.prompts[0] and "不得增减" in llm.prompts[0]


def test_single_commentator_gets_no_consensus_prompt(make_result):
    llm = FakeLLM("- one")
    synthesize(llm, CFG, [make_result("A", "NVDA", "bullish", vid="v1"), make_result("A", "AMD", "bullish", vid="v2")])
    assert "the only finance commentator" in llm.prompts[0] and "onsensus" not in llm.prompts[0]


def test_synthesis_falls_back_to_the_counted_stances(make_result):
    results = [make_result("A", "NVDA", "bullish", vid="v1"), make_result("B", "NVDA", "bullish", vid="v2")]
    text = synthesize(FakeLLM(None), CFG, results)  # the text is None when a reply is filtered or cut off
    assert "- NVDA: bullish (A, B)" in text and "**Disagreements**\n\n- None today" in text


@pytest.mark.parametrize(("language", "reply", "expected"), [
    ("en", "## Consensus and Disagreements\n### Consensus\n- x", "**Consensus**\n- x"),
    ("zh", "## 今日共识与分歧\n### 共识\n- x", "**共识**\n- x"),
])
def test_headings_added_by_the_model_are_removed_or_turned_into_bold(make_result, language, reply, expected):
    i18n.use(language)
    results = [make_result("A", "NVDA", "bullish", vid="v1"), make_result("B", "NVDA", "bullish", vid="v2")]
    assert synthesize(FakeLLM(reply), CFG, results) == expected


def test_video_request_carries_the_url_the_rules_and_a_localized_schema():
    sent = {}

    class LLM:
        def generate(self, models, *, label, contents, config):
            sent.update(label=label, parts=contents.parts, config=config)
            return type("R", (), {"parsed": "summary", "usage_metadata": None})(), models[0]

    video = {"id": "v1", "url": "https://www.youtube.com/watch?v=v1", "channel": "Some channel", "title": "Some title"}
    cfg = {"video_models": ["m"], "video_fps": 0.2, "max_minutes": 10, "video_thinking": "low"}
    assert summarize_video(LLM(), cfg, video) == ("summary", "m", None)
    media, text = sent["parts"]
    assert media.file_data.file_uri == video["url"] and media.video_metadata.end_offset == "600s"
    assert "channel: Some channel; title: Some title" in text.text
    assert "billion" in text.text and "misheard" in text.text, "rules on units and on misheard words"
    symbol = sent["config"].response_schema.model_json_schema()["$defs"]["StockView"]["properties"]["symbol"]
    assert symbol["description"].startswith("US ticker symbol")


def test_video_without_a_parsed_reply_is_an_error():
    class LLM:
        def generate(self, models, **kwargs):
            return type("R", (), {"parsed": None, "text": "I cannot", "usage_metadata": None})(), models[0]

    video = {"id": "v1", "url": "u", "channel": "c", "title": "t"}
    with pytest.raises(ValueError, match="no valid result: I cannot"):
        summarize_video(LLM(), {"video_models": ["m"], "video_fps": 0.2}, video)
