"""The structured output Gemini must return for one video or one batch of posts.

Field descriptions are part of the prompt, so they are localised too: ``localized(VideoSummary)`` is the same model
with its descriptions taken from the active language's catalog (``schema.<Model>.<field>``).
"""
from __future__ import annotations

from typing import get_args

from pydantic import BaseModel, Field, create_model

from .i18n import has, t


class StockView(BaseModel):
    symbol: str
    name: str
    stance: str
    reason: str


class VideoSummary(BaseModel):
    is_market_related: bool
    one_line: str
    main_points: list[str]
    stocks: list[StockView]
    key_facts: list[str]
    risks: list[str]


def localized(model: type[BaseModel]) -> type[BaseModel]:
    """A subclass of ``model`` whose field descriptions are in the active language, nested models included."""
    fields = {}
    for name, info in model.model_fields.items():
        annotation, args = info.annotation, get_args(info.annotation)
        if args and isinstance(args[0], type) and issubclass(args[0], BaseModel):
            annotation = list[localized(args[0])]
        key = f"schema.{model.__name__}.{name}"
        fields[name] = (annotation, Field(description=t(key)) if has(key) else ...)
    return create_model(model.__name__, __base__=model, **fields)
