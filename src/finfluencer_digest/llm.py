"""Gemini client: rotates through models, bounds every request and the whole run in time, and counts tokens.

All requests go through ``Gemini._call(model, **kwargs)``, which tests replace. ``RecordedGemini`` replays recorded
replies for the demo and never touches the network.
"""
from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from types import SimpleNamespace

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from .i18n import t
from .schemas import VideoSummary

logging.getLogger("google_genai.models").setLevel(logging.ERROR)  # library notices unrelated to this program


class OutOfTime(Exception):
    """The time budget is spent: stop sending requests and deliver what is already there."""


def short_error(e: Exception, *, video: bool = False) -> str:
    """An exception in one readable phrase.

    Only errors raised by google.genai are attributed to Gemini; HTTP errors of other services, such as the X posts
    API, are described neutrally. ``video`` marks a request to watch a video, where a 403 usually means a private one.
    """
    code = getattr(e, "code", None)
    if isinstance(e, OutOfTime):
        return str(e)
    if _is_timeout(e):
        return t("errors.timeout")
    if not isinstance(e, genai_errors.APIError):
        if isinstance(code, int):
            reason = getattr(e, "reason", "") or getattr(e, "msg", "")
            if reason:
                return t("errors.http_reason", code=code, reason=str(reason)[:100])
            return t("errors.http", code=code)
        return f"{type(e).__name__}: {str(e)[:150]}"
    if code == 429:
        return t("errors.quota")
    if code in (500, 502, 503, 504):
        return t("errors.busy", code=code)
    if video and code == 403 and "permission" in str(e):
        return t("errors.private_video")
    if code:
        return t("errors.rejected", code=code, reason=getattr(e, "message", "") or str(e)[:150])
    return f"{type(e).__name__}: {str(e)[:150]}"


def _is_timeout(e: Exception) -> bool:
    """A timeout, or a server that hung up after minutes of silence.

    Matched by class name because google-genai has changed its HTTP library between versions (httpx, httpx2).
    """
    return getattr(e, "code", None) == 504 or any(
        "Timeout" in c.__name__ or c.__name__ == "RemoteProtocolError" for c in type(e).__mro__)


def _daily_quota_gone(e: Exception) -> bool:
    """Tell the two kinds of 429 apart: a daily quota is gone until tomorrow, a per-minute limit clears shortly."""
    return "PerDay" in f"{getattr(e, 'details', '')}{e}"


def _quota_name(e: Exception) -> str:
    """The limit behind a 429, so that the log shows which quota was hit; empty for other errors."""
    m = re.search(r"Generate\w+", f"{getattr(e, 'details', '')}") if getattr(e, "code", None) == 429 else None
    return t("errors.quota_name", name=m[0]) if m else ""


def is_transient(e: Exception) -> bool:
    """Whether a later attempt may succeed: overload, timeout, quota, no time left or a broken reply. A 4xx is final."""
    code = getattr(e, "code", None)
    return code is None or code == 429 or code >= 500


class Gemini:
    """Tries several models in order, tuned to the free tier.

    There, each of the better models allows about 20 requests a day, failed ones included, and in production about
    three in four requests to the preferred model were refused as busy. All models but the last therefore take turns
    for at most two rounds. The last one is the fallback and should be the model with the largest daily quota; when it
    is overloaded, it is retried after increasing waits.

    A model that timed out rests for ``cooldown`` seconds, which must be much longer than ``timeout``: otherwise several
    stuck models would be waited for in turns. A model whose daily quota is gone is not tried again. ``timeout`` bounds
    a single request; ``deadline``, a reading of ``clock``, is the moment after which no request is sent.
    """

    FALLBACK_WAITS = (15, 30, 60, 90)  # seconds before each retry of an overloaded fallback model
    ROUND_WAIT = 20  # seconds before the second round of the better models
    RESERVE = 120  # seconds kept for the fallback model: even an "overloaded" reply can take a minute or two
    MIN_SECONDS = 30  # with less time than this left, a request is not worth sending

    def __init__(self, api_key: str, *, sleep=time.sleep, clock=time.monotonic, timeout: float = 360,
                 cooldown: float = 900):
        self._client = genai.Client(api_key=api_key)
        self._call = self._sdk_call
        self._sleep, self._clock = sleep, clock
        self.timeout, self.cooldown = timeout, cooldown
        self.deadline: float | None = None
        self._resting: dict[str, float] = {}  # model -> clock time it may be used again; inf: daily quota gone
        self.usage = defaultdict(lambda: [0, 0, 0])  # model -> [calls, input tokens, output tokens incl. thinking]

    def _sdk_call(self, model: str, *, timeout: float | None = None, config=None, **kwargs):
        config = (config or types.GenerateContentConfig()).model_copy(
            update={"http_options": types.HttpOptions(timeout=int((timeout or self.timeout) * 1000))})
        return self._client.models.generate_content(model=model, config=config, **kwargs)

    def limit_time(self, seconds: float) -> None:
        """Allow this many more seconds from now on; the timeout of a single request is capped by what is left."""
        self.deadline = self._clock() + seconds

    def seconds_left(self) -> float:
        return float("inf") if self.deadline is None else self.deadline - self._clock()

    def _usable(self, model: str) -> bool:
        return self._resting.get(model, 0) <= self._clock()

    def _rest(self, model: str, seconds: float) -> None:
        self._resting[model] = max(self._resting.get(model, 0), self._clock() + seconds)

    def _try(self, model: str, label: str, kwargs: dict, reserve: float = 0):
        """One request, returned as ``(response, error)``. Puts the model to rest where the error calls for it."""
        left = self.seconds_left() - reserve
        if left < self.MIN_SECONDS:
            raise OutOfTime(t("errors.out_of_time"))
        try:
            return self._call(model, timeout=min(self.timeout, left), **kwargs), None
        except Exception as e:
            code = getattr(e, "code", None)
            error = short_error(e, video=label.startswith("video:")) + _quota_name(e)
            print(t("errors.request_failed", label=label, model=model, error=error), flush=True)
            if code == 403:
                raise  # the video is not public or the key lacks permission: no other model can help
            if code == 429:
                self._rest(model, float("inf") if _daily_quota_gone(e) else 60)
            elif _is_timeout(e):
                self._rest(model, self.cooldown)
            return None, e

    def generate(self, models: list[str], *, label: str = "", **kwargs):
        """Try the models in order and return ``(response, model used)``.

        ``label`` names the call, for example ``video:<id>``, in the log and in recorded replies.
        """
        *better, fallback = dict.fromkeys(models)
        error = None
        for turn in range(2):
            better = [m for m in better if self._usable(m)]
            if turn and better:
                self._pause(self.ROUND_WAIT)
            for model in list(better):
                # Another thread may just have found the model stuck or out of quota, or the time left is
                # reserved for the fallback
                if not self._usable(model) or self.seconds_left() < self.RESERVE + self.MIN_SECONDS:
                    continue
                resp, error = self._try(model, label, kwargs, self.RESERVE)
                if error is None:
                    return resp, model
                if not is_transient(error):
                    better.remove(model)  # rejected: asking again would give the same answer
        for wait in (*self.FALLBACK_WAITS, None):
            resp, error = self._try(fallback, label, kwargs)
            if error is None:
                return resp, fallback
            if wait is None or _is_timeout(error) or not is_transient(error) or _daily_quota_gone(error):
                raise error
            self._pause(max(wait, 60) if getattr(error, "code", None) == 429 else wait)

    def _pause(self, seconds: float) -> None:
        self._sleep(min(seconds, max(self.seconds_left(), 0)))

    def ask(self, models: list[str], *, label: str = "", **kwargs):
        """Like ``generate``, but records the token usage and returns only the response."""
        resp, model = self.generate(models, label=label, **kwargs)
        self.add_usage(model, resp.usage_metadata)
        return resp

    def add_usage(self, model: str, meta) -> None:
        u = self.usage[model]
        u[0] += 1
        u[1] += getattr(meta, "prompt_token_count", 0) or 0
        u[2] += (getattr(meta, "candidates_token_count", 0) or 0) + (getattr(meta, "thoughts_token_count", 0) or 0)

    def usage_text(self) -> str:
        if not self.usage:
            return ""
        unit = int(t("digest.usage_token_unit"))  # languages count large numbers in different units
        models = [t("digest.usage_model", model=model, n=calls, input=tokens_in / unit, output=tokens_out / unit)
                  for model, (calls, tokens_in, tokens_out) in self.usage.items()]
        return t("digest.usage", models=t("common.clause_separator").join(models))


class RecordedGemini(Gemini):
    """Replays recorded replies by call label, without a client, a key or a network.

    A dict is parsed as a ``VideoSummary``, a string becomes the response text, and an unknown label raises
    ``KeyError``. Every call is counted with the same ``tokens`` (input, output), so the usage line still appears.
    """

    def __init__(self, responses: dict, *, tokens: tuple[int, int] = (1000, 200)):
        self._responses = responses
        self._tokens = tokens
        self._clock, self.deadline = time.monotonic, None
        self.usage = defaultdict(lambda: [0, 0, 0])

    def generate(self, models: list[str], *, label: str = "", **kwargs):
        value = self._responses[label]
        is_json = isinstance(value, dict)
        resp = SimpleNamespace(
            parsed=VideoSummary.model_validate(value) if is_json else None,
            text=json.dumps(value, ensure_ascii=False) if is_json else value,
            usage_metadata=SimpleNamespace(prompt_token_count=self._tokens[0],
                                           candidates_token_count=self._tokens[1], thoughts_token_count=0),
        )
        return resp, models[0]
