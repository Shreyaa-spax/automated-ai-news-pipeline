"""Centralized logging configuration for the AI Intelligence Pipeline."""

from __future__ import annotations

import logging
import os
import sys

_NAMESPACE = "ai_pipeline"
_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"


def _resolve_level() -> int:
    raw = os.getenv("LOG_LEVEL", "INFO").strip().upper()
    level = getattr(logging, raw, None)
    return level if isinstance(level, int) else logging.INFO


def get_logger(name: str) -> logging.Logger:
    """Return an idempotently configured logger under the ``ai_pipeline`` namespace."""
    level = _resolve_level()

    parent = logging.getLogger(_NAMESPACE)
    if not parent.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter(_FORMAT))
        parent.addHandler(handler)
    parent.setLevel(level)

    qualified = name if name == _NAMESPACE or name.startswith(f"{_NAMESPACE}.") else f"{_NAMESPACE}.{name}"
    logger = logging.getLogger(qualified)
    logger.setLevel(level)
    return logger
