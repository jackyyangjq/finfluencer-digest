"""Localisation: prompts, messages, labels and schema descriptions live in data files, not in code.

Only the command-line help is written in cli.py, in English.

``locales/<language>/*.yaml``  messages, labels and schema descriptions, addressed by dotted key
``prompts/<language>/*.md``    the prompts sent to Gemini

One digest is written in one language, so the active language is process-wide: ``use("zh")`` once at start-up,
then ``t("digest.title")`` anywhere, including worker threads.
"""
from __future__ import annotations

from functools import cache
from importlib.resources import files

import yaml

LANGUAGES = ("en", "zh")
DEFAULT_LANGUAGE = "en"
_ROOT = files(__package__)
_active = DEFAULT_LANGUAGE


def use(language: str | None) -> None:
    """Set the active language; ``None`` means the default."""
    global _active
    language = language or DEFAULT_LANGUAGE
    if language not in LANGUAGES:
        raise ValueError(f"language must be one of {', '.join(LANGUAGES)}, not {language!r}")
    _active = language


def language() -> str:
    return _active


def _flatten(node: dict, prefix: str = "") -> dict[str, str | dict]:
    flat = {}
    for key, value in node.items():
        if isinstance(value, dict) and "other" not in value:
            flat.update(_flatten(value, f"{prefix}{key}."))
        else:
            flat[f"{prefix}{key}"] = value
    return flat


@cache
def catalog(language: str) -> dict[str, str | dict]:
    """All messages of one language, keyed by dotted path. A ``{one, other}`` mapping is a plural and stays whole."""
    merged = {}
    for path in sorted((_ROOT / "locales" / language).iterdir(), key=lambda p: p.name):
        if path.name.endswith(".yaml"):
            merged.update(_flatten(yaml.safe_load(path.read_text(encoding="utf-8")) or {}))
    return merged


def has(key: str) -> bool:
    return key in catalog(_active)


def t(key: str, **values) -> str:
    """The message for ``key`` in the active language, with ``{placeholders}`` filled in. Plurals pick by ``n``."""
    message = catalog(_active)[key]
    if isinstance(message, dict):
        message = message["one"] if values["n"] == 1 and "one" in message else message["other"]
    return message.format(**values) if values else message


@cache
def _prompt_template(language: str, name: str) -> str:
    return (_ROOT / "prompts" / language / f"{name}.md").read_text(encoding="utf-8").removesuffix("\n")


def prompt(name: str, **values) -> str:
    """The prompt ``prompts/<language>/<name>.md`` with its ``{placeholders}`` filled in."""
    return _prompt_template(_active, name).format(**values)


def join(names) -> str:
    """A list of names with the separator of the active language: "A, B" in English."""
    return t("common.list_separator").join(names)
