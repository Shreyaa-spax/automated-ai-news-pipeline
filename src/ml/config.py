"""Environment-based NewsLens ML settings. Secrets are never read here."""

from __future__ import annotations

import os

from ml import MODEL_NAMES
from ml.paths import models_dir

VALID_MODES = ("disabled", "shadow", "enforce")
DEFAULT_MODE = "disabled"
DEFAULT_MODEL = "logistic_regression"
DEFAULT_THRESHOLD = 0.5
RANDOM_SEED = 42
TEST_SIZE = 0.2


def ml_mode() -> str:
    raw = os.getenv("NEWSLENS_ML_MODE", DEFAULT_MODE).strip().lower()
    if raw not in VALID_MODES:
        raise ValueError(
            f"Invalid NEWSLENS_ML_MODE={raw!r}. Expected one of {VALID_MODES}."
        )
    return raw


def selected_model_name() -> str:
    raw = os.getenv("NEWSLENS_ML_MODEL", DEFAULT_MODEL).strip().lower()
    if raw not in MODEL_NAMES:
        raise ValueError(
            f"Invalid NEWSLENS_ML_MODEL={raw!r}. Expected one of {MODEL_NAMES}."
        )
    return raw


def decision_threshold() -> float:
    raw = os.getenv("NEWSLENS_ML_THRESHOLD", str(DEFAULT_THRESHOLD)).strip()
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(
            f"Invalid NEWSLENS_ML_THRESHOLD={raw!r}. Expected a number."
        ) from exc
    if not 0.0 <= value <= 1.0:
        raise ValueError("NEWSLENS_ML_THRESHOLD must be between 0 and 1.")
    return value


def models_directory() -> str:
    return models_dir()


def model_artifact_path(model_name: str | None = None) -> str:
    name = model_name or selected_model_name()
    return os.path.join(models_directory(), f"{name}.joblib")
