"""The requests to Gemini: summarize a video, summarize an X account's posts, write the consensus section."""
from __future__ import annotations

import json
import re

from google.genai import types

from . import x_posts
from .aggregate import stance_label, stance_roster, stock_mentions, symbol_aliases
from .i18n import join, prompt, t
from .schemas import VideoSummary, localized


def reply_config(thinking: str | None = None, **kwargs) -> types.GenerateContentConfig:
    """``thinking`` is low, medium or high; without it the model's default applies.

    Recent models default to high, which takes several minutes per video.
    """
    if thinking:
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking)
    return types.GenerateContentConfig(**kwargs)


def summarize_video(llm, cfg: dict, v: dict) -> tuple:
    """Have Gemini watch one video. Returns ``(summary, model used, usage metadata)``.

    Runs in a worker thread, so the usage is handed back for the caller to record on the main thread.
    """
    resp, model = llm.generate(
        cfg["video_models"], label=f"video:{v['id']}",
        contents=types.Content(role="user", parts=[
            types.Part(file_data=types.FileData(file_uri=v["url"], mime_type="video/mp4"),
                       # Sample frames at a fixed rate. By default, recent models decide for themselves how to watch
                       # and ignore the frame rate and the end offset below.
                       media_processing="STATIC",
                       video_metadata=types.VideoMetadata(fps=cfg["video_fps"],
                                                          end_offset=f"{cfg.get('max_minutes', 50) * 60}s")),
            types.Part(text=prompt("video", channel=v["channel"], title=v["title"])),
        ]),
        config=reply_config(
            cfg.get("video_thinking"),
            response_mime_type="application/json",
            response_schema=localized(VideoSummary),
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
        ),
    )
    if resp.parsed is None:
        raise ValueError(t("errors.no_valid_result_text", text=(resp.text or "")[:200]))
    return resp.parsed, model, resp.usage_metadata


def x_channel_name(account: dict) -> str:
    """The commentator name under which an X account appears in the digest."""
    return t("digest.x_channel", name=account["name"])


def summarize_x(llm, cfg: dict, account: dict, posts: list[dict], today: str) -> tuple[dict, VideoSummary]:
    """Summarize an account's new posts as if they were one video. Returns ``(item, summary)``."""
    v = {"channel": x_channel_name(account), "title": t("digest.x_title", n=len(posts)),
         "url": f"https://x.com/{account['handle']}", "id": f"x:{account['handle']}:{today}",
         "published": posts[0]["time"], "note": account.get("note", "")}
    resp = llm.ask(cfg["synth_models"], label=f"x:{account['handle']}", contents=x_posts.prompt_for(account, posts),
                   config=reply_config(cfg.get("synth_thinking"), response_mime_type="application/json",
                                       response_schema=localized(VideoSummary)))
    if resp.parsed is None:
        raise ValueError(t("errors.no_valid_result"))
    return v, resp.parsed


def synthesize(llm, cfg: dict, results: list) -> str:
    """Write the consensus section. If the model fails, fall back to the stances counted by the program."""
    data = json.dumps([{t("digest.payload_channel"): v["channel"], t("digest.payload_title"): v["title"],
                        **summary.model_dump()} for v, summary in results], ensure_ascii=False)
    channels = {v["channel"] for v, _ in results}
    roster = _localized_roster(stance_roster(stock_mentions(results, symbol_aliases(cfg))))
    if len(channels) == 1:
        contents = prompt("single", channel=next(iter(channels)), data=data)
    else:
        contents = prompt("synthesis", n=len(results), roster=json.dumps(roster, ensure_ascii=False), data=data)
    try:
        text = llm.ask(cfg["synth_models"], label="synth", contents=contents,
                       config=reply_config(cfg.get("synth_thinking"))).text.strip()
    except Exception as e:
        print(t("pipeline.synthesis_failed", error=type(e).__name__), flush=True)
        return t("digest.single_fallback") if len(channels) == 1 else _roster_text(roster)
    # The model occasionally adds headings against instructions: drop a repeated section title, turn others into bold
    title = re.escape(t("digest.synthesis_heading"))
    text = re.sub(rf"^#+\s*{title}\s*\n?", "", text, flags=re.M | re.I)
    return re.sub(r"^#+\s*(.+)$", r"**\1**", text, flags=re.M)


def _localized_roster(roster: dict[str, dict]) -> dict[str, dict]:
    """The roster with its groups and stances named in the active language, as the prompt refers to them."""
    return {t(f"digest.{group}"): {symbol: {stance_label(code): names for code, names in views.items()}
                                   for symbol, views in stocks.items()}
            for group, stocks in roster.items()}


def _roster_text(roster: dict[str, dict]) -> str:
    out = [t("digest.roster_intro"), ""]
    for group, stocks in roster.items():
        lines = [t("digest.roster_stock", symbol=symbol, views=t("common.clause_separator").join(
                     t("digest.roster_view", names=join(names), stance=stance) for stance, names in views.items()))
                 for symbol, views in stocks.items()]
        out += [f"**{group}**", "", *(f"- {line}" for line in lines or [t("digest.roster_none")]), ""]
    return "\n".join(out)
