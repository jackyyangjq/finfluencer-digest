"""Model rotation, tested with scripted replies and a fake clock."""
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from google.genai import errors as genai_errors
from google.genai import types

from finfluencer_digest import i18n
from finfluencer_digest.llm import Gemini, OutOfTime, RecordedGemini, short_error


class Err(Exception):
    def __init__(self, code, details=""):
        super().__init__(f"code {code}")
        self.code, self.details = code, details


class ReadTimeout(Exception):
    """Named like the httpx exception: timeouts are recognized by class name."""


class RemoteProtocolError(Exception):
    pass


class Meta:
    prompt_token_count, candidates_token_count, thoughts_token_count = 100, 20, 5


class Resp:
    text, parsed, usage_metadata = "ok", None, Meta()


def make(script, cost=0, **kw):
    """``script`` maps a model to its replies, exceptions or ``Resp``, in calling order.

    The clock is fake: a request takes ``cost`` seconds, and waiting advances it as well. Returns the client and the
    log of requests and waits.
    """
    calls, now = [], [1000.0]

    def sleep(s):
        calls.append(("sleep", s))
        now[0] += s

    llm = Gemini("k", sleep=sleep, clock=lambda: now[0], **kw)

    def fake(model, *, timeout, **kwargs):
        calls.append(model)
        now[0] += cost
        item = script[model].pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    llm._call = fake
    return llm, calls


def test_busy_model_then_next_model():
    llm, calls = make({"m1": [Err(503)], "m2": [Resp()], "last": []})
    assert llm.generate(["m1", "m2", "last"])[1] == "m2" and calls == ["m1", "m2"]


def test_good_models_get_two_rounds_before_the_fallback():
    llm, calls = make({"m1": [Err(503), Err(503)], "m2": [Err(503), Resp()], "last": []})
    assert llm.generate(["m1", "m2", "last"])[1] == "m2"
    assert calls == ["m1", "m2", ("sleep", 20), "m1", "m2"]


def test_last_model_is_the_fallback_and_retries_with_waits():
    llm, calls = make({"m1": [Err(503), Err(503)], "m2": [Err(503), Err(503), Resp()]})
    assert llm.generate(["m1", "m2"])[1] == "m2"
    assert calls == ["m1", ("sleep", 20), "m1", "m2", ("sleep", 15), "m2", ("sleep", 30), "m2"]


def test_model_that_rejects_the_request_is_not_asked_again():
    llm, calls = make({"m1": [Err(400)], "m2": [Resp()]})
    assert llm.generate(["m1", "m2"])[1] == "m2" and calls == ["m1", "m2"]


def test_model_that_timed_out_rests_until_cooldown_ends():
    llm, calls = make({"m1": [ReadTimeout(""), Resp()], "m2": [Resp(), Resp()]}, cooldown=100)
    assert llm.generate(["m1", "m2"])[1] == "m2"
    assert llm.generate(["m1", "m2"])[1] == "m2" and calls == ["m1", "m2", "m2"], "m1 is not waited for again"
    llm._sleep(101)
    assert llm.generate(["m1", "m2"])[1] == "m1"


@pytest.mark.parametrize("error", [ReadTimeout(""), RemoteProtocolError("disconnected"), Err(504)])
def test_timeout_or_disconnect_is_not_repeated_even_on_fallback(error):
    llm, calls = make({"m1": [error]})
    with pytest.raises(type(error)):
        llm.generate(["m1"])
    assert calls == ["m1"]


def test_daily_quota_gone_skips_model_for_the_rest_of_the_run():
    llm, calls = make({"m1": [Err(429, "GenerateRequestsPerDayPerProjectPerModel-FreeTier")], "m2": [Resp(), Err(400)]})
    llm.generate(["m1", "m2"])
    llm._sleep(99999)
    calls.clear()
    with pytest.raises(Err):
        llm.generate(["m1", "m2"])
    assert calls == ["m2"]


def test_all_daily_quotas_gone_reports_quota_error():
    llm, _ = make({"m1": [Err(429, "PerDay")], "m2": [Err(429, "PerDay"), Err(429, "PerDay")]})
    for _ in range(2):
        with pytest.raises(Err) as e:
            llm.generate(["m1", "m2"])
        assert e.value.code == 429


def test_quota_name_is_printed(capsys):
    llm, _ = make({"m1": [Err(429, "quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier")], "m2": [Resp()]})
    llm.generate(["m1", "m2"])
    assert "[GenerateRequestsPerDayPerProjectPerModel]" in capsys.readouterr().out


def test_per_minute_limit_rests_a_minute_and_fallback_waits_a_minute():
    per_minute = "GenerateContentInputTokensPerModelPerMinute-FreeTier"
    llm, calls = make({"m1": [Err(429, per_minute), Resp()], "m2": [Err(429, per_minute), Resp()]})
    assert llm.generate(["m1", "m2"])[1] == "m2" and calls == ["m1", "m2", ("sleep", 60), "m2"]
    assert llm.generate(["m1", "m2"])[1] == "m1"


def test_time_is_reserved_for_the_fallback_when_good_models_answer_busy_slowly():
    llm, calls = make({"m1": [Err(503)] * 9, "m2": [Err(503)] * 9, "last": [Resp()]}, cost=100)
    llm.limit_time(360)
    assert llm.generate(["m1", "m2", "last"])[1] == "last"


def test_daily_quota_mark_is_not_overwritten_by_a_later_timeout():
    llm, _ = make({})
    llm._rest("m1", float("inf"))
    llm._rest("m1", 60)
    llm._sleep(99999)
    assert not llm._usable("m1")


def test_private_video_403_is_not_tried_on_other_models():
    llm, calls = make({"m1": [Err(403)], "m2": [Resp()]})
    with pytest.raises(Err):
        llm.generate(["m1", "m2"])
    assert calls == ["m1"]


def test_deadline_caps_request_timeout_and_stops_new_requests():
    seen = []
    llm, _ = make({})
    llm._call = lambda model, *, timeout, **kw: seen.append(timeout) or Resp()
    llm.limit_time(120)
    llm.generate(["m1"])
    llm._sleep(110)
    with pytest.raises(OutOfTime):
        llm.generate(["m1"])
    assert seen == [120]


def test_sdk_call_passes_timeout_in_milliseconds_and_keeps_config():
    got = {}
    llm = Gemini("k", timeout=300)
    llm._client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: got.update(kw)))
    llm._call("m1", config=types.GenerateContentConfig(response_mime_type="application/json"), timeout=90, contents="x")
    assert got["config"].http_options.timeout == 90_000 and got["config"].response_mime_type == "application/json"
    llm._call("m1", contents="x")
    assert got["config"].http_options.timeout == 300_000


def test_all_models_fail_raises_last_error():
    llm, _ = make({"m1": [Err(429, "PerDay")], "m2": [Err(400)]})
    with pytest.raises(Err) as e:
        llm.generate(["m1", "m2"], contents="x")
    assert e.value.code == 400


def test_ask_records_usage_and_text():
    llm, _ = make({"m1": [Resp(), Resp()]})
    llm.ask(["m1"], contents="x")
    llm.ask(["m1"], contents="y")
    assert llm.usage["m1"] == [2, 200, 50]


def test_usage_text_counts_tokens_in_the_unit_of_the_language():
    llm, _ = make({})
    assert llm.usage_text() == ""
    llm.usage.update({"m1": [12, 590_400, 33_000], "m2": [1, 1_250_000, 800]})
    assert llm.usage_text() == ("Gemini usage today: m1, 12 calls (590k input and 33k output tokens); "
                                "m2, 1 call (1,250k input and 1k output tokens)")
    i18n.use("zh")
    assert llm.usage_text() == ("今日 Gemini 用量：m1 调用 12 次（输入约 59.0 万、输出约 3.3 万 tokens）；"
                                "m2 调用 1 次（输入约 125.0 万、输出约 0.1 万 tokens）")


def test_recorded_gemini_replays_by_label():
    summary = {"is_market_related": True, "one_line": "In short", "main_points": [], "stocks": [], "key_facts": [],
               "risks": []}
    llm = RecordedGemini({"video:v1": summary, "synth": "the synthesis"})
    resp, model = llm.generate(["m1", "m2"], label="video:v1", contents="x")
    assert model == "m1" and resp.parsed.one_line == "In short"
    llm.add_usage(model, resp.usage_metadata)
    assert llm.ask(["p"], label="synth").text == "the synthesis" and llm.ask(["p"], label="synth").parsed is None
    assert llm.usage == {"m1": [1, 1000, 200], "p": [2, 2000, 400]}
    with pytest.raises(KeyError):
        llm.generate(["m1"], label="video:not-recorded")


def test_short_error_names_gemini_only_for_genai_errors():
    x_error = HTTPError("https://api.fxtwitter.com/x", 404, "Not Found", {}, None)
    assert short_error(x_error) == "the API returned 404 (Not Found)"
    assert "Gemini" not in short_error(Err(404)) and "Gemini" not in short_error(Err(503))
    gemini_error = genai_errors.ClientError(404, {"error": {"code": 404, "message": "model not found"}})
    assert short_error(gemini_error) == "Gemini rejected the request (404): model not found"
    overloaded = genai_errors.ServerError(503, {"error": {"code": 503}})
    assert short_error(overloaded) == "Gemini is temporarily overloaded (503)"
    assert short_error(ValueError("bad")) == "ValueError: bad"
    i18n.use("zh")
    assert short_error(x_error) == "接口返回 404（Not Found）"


def test_short_error_explains_a_video_that_is_not_public():
    error = genai_errors.ClientError(403, {"error": {"code": 403, "message": "no permission to access the video"}})
    assert "not public yet" in short_error(error, video=True)
    assert "no permission to access the video" in short_error(error), "without a video, the API's own words are kept"
