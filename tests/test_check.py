"""``--check``: what fails the check, and what is only reported."""
import smtplib
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from google.genai import errors as genai_errors

import finfluencer_digest.check as check_module

CFG = {"video_models": ["flash", "lite"], "synth_models": ["pro", "lite"], "channels": [{"name": "Alpha", "id": "A"}],
       "x_accounts": [{"name": "Trader", "handle": "h"}]}
KEYS = {"api_key": "k", "sender": "me@example.com", "password": "abcd efgh", "email_to": None}


@pytest.fixture
def run(monkeypatch, capsys):
    """Runs the check with the given models down, and returns the verdict and the printed lines."""
    logins = []

    def _run(*, down=(), model_error=None, login_error=None, sources_error=None, **keys):
        def call(model, contents):
            if model in down:
                raise model_error or RuntimeError("no quota")

        def login(user, password):
            logins.append((user, password))
            if login_error:
                raise login_error

        def read(*args):
            if sources_error:
                raise sources_error
            return [{}]

        monkeypatch.setattr(check_module, "Gemini", lambda api_key: SimpleNamespace(_call=call))
        monkeypatch.setattr(check_module.smtplib, "SMTP_SSL", lambda *a, **k: nullcontext(SimpleNamespace(login=login)))
        monkeypatch.setattr(check_module, "videos_from_rss", read)
        monkeypatch.setattr(check_module.x_posts, "recent_posts", read)
        ok = check_module.check(CFG, **{**KEYS, **keys})
        return ok, capsys.readouterr().out, logins
    return _run


def test_everything_works(run):
    ok, out, logins = run()
    assert ok and "✗" not in out and out.endswith("All checks passed ✓\n")
    assert logins == [("me@example.com", "abcdefgh")], "the spaces in an app password are only for display"
    assert "the digest goes to: me@example.com" in out and "Channel Alpha: 1 recent video\n" in out


def test_one_working_model_per_task_is_enough(run):
    ok, out, _ = run(down=("flash", "pro"))
    assert ok and "✗ Gemini model pro is unavailable: RuntimeError: no quota (Pro models need a paid plan" in out


def test_a_task_without_a_working_model_fails_the_check(run):
    ok, out, _ = run(down=("pro", "lite"))
    assert not ok and "None of the models under synth_models" in out and "under video_models" not in out


def test_a_model_the_key_may_not_use_is_not_reported_as_a_private_video(run):
    reason = "You do not have permission to access this model"
    error = genai_errors.ClientError(403, {"error": {"code": 403, "message": reason}})
    _, out, _ = run(down=("flash",), model_error=error)
    assert f"✗ Gemini model flash is unavailable: Gemini rejected the request (403): {reason}\n" in out


def test_missing_keys_and_a_rejected_password_fail_the_check(run):
    ok, out, logins = run(api_key=None, password=None)
    assert not ok and logins == []
    assert "✗ GEMINI_API_KEY is not set" in out and "✗ GMAIL_ADDRESS or GMAIL_APP_PASSWORD is not set" in out
    ok, out, _ = run(login_error=smtplib.SMTPAuthenticationError(535, b"bad"))
    assert not ok and "✗ Gmail login failed" in out


def test_unreadable_sources_are_reported_but_do_not_fail_the_check(run):
    ok, out, _ = run(sources_error=OSError("down"))
    assert ok and "✗ Channel Alpha could not be read" in out and "✗ X account @h could not be read" in out
