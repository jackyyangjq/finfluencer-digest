"""``--check``: verify the Gemini key and models, the Gmail login, and that every channel and account can be read."""
from __future__ import annotations

import datetime as dt
import smtplib

from . import x_posts
from .i18n import t
from .llm import Gemini, short_error
from .youtube import videos_from_rss


def check(cfg: dict, *, api_key: str | None, sender: str | None, password: str | None, email_to: str | None) -> bool:
    """Prints one line per item. Unreadable channels and accounts are reported but do not fail the check:
    a daily run copes without them."""
    ok = True
    if api_key:
        ok &= _check_models(cfg, api_key)
    else:
        print(t("check.no_api_key"))
        ok = False
    if sender and password:
        ok &= _check_mail(sender, password, email_to or sender)
    else:
        print(t("check.no_mail_credentials"))
        ok = False
    _check_sources(cfg)
    print("\n" + t("check.passed" if ok else "check.problems"))
    return ok


def _check_models(cfg: dict, api_key: str) -> bool:
    llm, working = Gemini(api_key), set()
    for model in dict.fromkeys(cfg["video_models"] + cfg["synth_models"]):
        try:
            llm._call(model, contents=t("check.ping"))  # one attempt per model, without the usual retries
            working.add(model)
            print(t("check.model_ok", model=model))
        except Exception as e:
            hint = t("check.pro_model_hint") if "pro" in model else ""
            print(t("check.model_failed", model=model, error=short_error(e)) + hint)
    ok = True
    for setting in ("video_models", "synth_models"):
        if not working & set(cfg[setting]):
            ok = False
            print(t("check.no_model_works", setting=setting))
    return ok


def _check_mail(sender: str, password: str, to: str) -> bool:
    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
            s.login(sender, password.replace(" ", ""))
    except Exception as e:
        print(t("check.mail_failed", error=short_error(e)))
        return False
    print(t("check.mail_ok", sender=sender, to=to))
    return True


def _check_sources(cfg: dict) -> None:
    for ch in cfg["channels"]:
        try:
            print(t("check.channel_ok", channel=ch["name"], n=len(videos_from_rss(ch["id"]))))
        except Exception as e:
            print(t("check.channel_failed", channel=ch["name"], error=short_error(e)))
    since = dt.datetime.now(dt.UTC) - dt.timedelta(days=3)
    for acc in cfg.get("x_accounts") or []:
        try:
            print(t("check.x_ok", handle=acc["handle"], n=len(x_posts.recent_posts(acc["handle"], since, {}))))
        except Exception as e:
            print(t("check.x_failed", handle=acc["handle"], error=short_error(e)))
