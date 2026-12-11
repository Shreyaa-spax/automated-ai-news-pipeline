"""Filesystem locations for NewsLens ML artifacts."""

from __future__ import annotations

import os

from ml.bootstrap import project_root

ML_DIRNAME = "ml"


def ml_root() -> str:
    return os.path.join(project_root(), "data", ML_DIRNAME)


def _override(env_var: str) -> str:
    """Return the non-empty value of an environment override, else ""."""
    return os.getenv(env_var, "").strip()


def raw_dir() -> str:
    return _override("NEWSLENS_ML_RAW_DIR") or os.path.join(ml_root(), "raw")


def processed_dir() -> str:
    return _override("NEWSLENS_ML_PROCESSED_DIR") or os.path.join(ml_root(), "processed")


def expansions_dir() -> str:
    return os.path.join(ml_root(), "expansions")


def reports_dir() -> str:
    return _override("NEWSLENS_ML_REPORTS_DIR") or os.path.join(ml_root(), "reports")


def models_dir() -> str:
    return _override("NEWSLENS_ML_MODELS_DIR") or os.path.join(ml_root(), "models")


def classification_reports_dir() -> str:
    return os.path.join(reports_dir(), "classification_reports")


def confusion_matrices_dir() -> str:
    return os.path.join(reports_dir(), "confusion_matrices")


def annotation_queue_path() -> str:
    return os.path.join(ml_root(), "annotation_queue.csv")


def labelled_news_path() -> str:
    return os.path.join(ml_root(), "labelled_news.csv")


def suggestion_queue_path() -> str:
    return os.path.join(ml_root(), "annotation_queue_with_suggestions.csv")


def label_quality_audit_path() -> str:
    return os.path.join(ml_root(), "label_quality_audit.csv")


def human_verified_evaluation_path() -> str:
    return os.path.join(ml_root(), "human_verified_evaluation.csv")


def human_annotation_ledger_path() -> str:
    return os.path.join(ml_root(), "human_annotation_ledger.csv")


def provisional_training_path() -> str:
    return os.path.join(ml_root(), "provisional_training.csv")


def candidates_json_path() -> str:
    return os.path.join(raw_dir(), "candidates.json")


def ensure_ml_dirs() -> None:
    for path in (
        raw_dir(),
        processed_dir(),
        reports_dir(),
        models_dir(),
        classification_reports_dir(),
        confusion_matrices_dir(),
    ):
        os.makedirs(path, exist_ok=True)
