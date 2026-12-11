"""Shared text preparation. Labels and heuristic hints are never used as features."""

from __future__ import annotations

import re

_WHITESPACE = re.compile(r"\s+")


def normalize_whitespace(value: str | None) -> str:
    if value is None:
        return ""
    return _WHITESPACE.sub(" ", str(value)).strip()


def combine_title_description(
    title: str | None,
    description: str | None,
    article_text: str | None = None,
    include_article_text: bool = False,
) -> str:
    """Build the model input string from title + description.

    Full article text is omitted by default because the existing crawler
    stores RSS summaries, not consistently extracted article bodies.
    """
    parts = [normalize_whitespace(title), normalize_whitespace(description)]
    if include_article_text:
        parts.append(normalize_whitespace(article_text))
    combined = " ".join(part for part in parts if part)
    return combined


def text_quality(
    title: str | None,
    description: str | None,
    article_text: str | None = None,
) -> str:
    headline = normalize_whitespace(title)
    body = normalize_whitespace(description) or normalize_whitespace(article_text)
    if not headline and not body:
        return "missing_headline_and_text"
    if not headline:
        return "missing_headline"
    if not body:
        return "missing_text"
    return "ok"


def is_usable_text(text: str | None) -> bool:
    return bool(normalize_whitespace(text))
