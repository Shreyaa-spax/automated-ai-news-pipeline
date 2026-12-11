"""Human relevance labels. Heuristic pipeline filters are not ground truth."""

from __future__ import annotations

from ml import NEGATIVE_CLASS, POSITIVE_CLASS, UNCERTAIN_LABEL

LABEL_DEFINITIONS = {
    "1": (
        "Relevant — the article materially concerns AI, AI products, "
        "AI companies/startups, AI research, AI industry developments, "
        "AI investment, or AI-related policy."
    ),
    "0": (
        "Irrelevant — the article does not materially concern the defined "
        "AI/business news scope."
    ),
    "uncertain": (
        "A human reviewer cannot confidently decide from the available information."
    ),
}

_POSITIVE = {"1", "relevant", "yes", "true"}
_NEGATIVE = {"0", "irrelevant", "no", "false"}
_UNCERTAIN = {"uncertain", "unsure", "unknown", "?"}


class LabelError(ValueError):
    pass


def normalize_label(raw) -> int | str | None:
    """Return 1, 0, 'uncertain', or None (blank / unlabelled)."""
    if raw is None:
        return None
    text = str(raw).strip().lower()
    if text == "" or text in {"nan", "none", "null"}:
        return None
    if text in _POSITIVE:
        return POSITIVE_CLASS
    if text in _NEGATIVE:
        return NEGATIVE_CLASS
    if text in _UNCERTAIN:
        return UNCERTAIN_LABEL
    raise LabelError(
        f"Invalid relevance_label={raw!r}. Use 1, 0, or uncertain."
    )


def is_trainable_label(raw) -> bool:
    try:
        return normalize_label(raw) in (POSITIVE_CLASS, NEGATIVE_CLASS)
    except LabelError:
        return False
