"""Train and compare the five NewsLens ML pipelines on human-labelled data only."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version

import joblib

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.bootstrap import ensure_import_paths

ensure_import_paths()

from ml import MODEL_NAMES
from ml.config import RANDOM_SEED, TEST_SIZE, model_artifact_path
from ml.dataset_loader import dataset_fingerprint, load_labelled_rows
from ml.evaluate_classifier import evaluate_predictions, save_evaluation_artifacts, timed_fit_predict
from ml.models import MODEL_CONFIGS, build_pipeline
from ml.paths import ensure_ml_dirs, labelled_news_path, reports_dir
from ml.split import SplitError, grouped_train_test_split

MIN_TRAINABLE = 20
MIN_PER_CLASS = 5


def _pkg_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "unknown"


def training_blocked_message(loaded: dict) -> str | None:
    trainable = loaded["trainable"]
    if loaded["invalid"]:
        preview = loaded["invalid"][0]["error"]
        return (
            f"Labelled file has {len(loaded['invalid'])} invalid row(s). "
            f"First error: {preview}"
        )
    if not trainable:
        return (
            "No human-labelled Relevant/Irrelevant rows are available yet. "
            "Fill data/ml/labelled_news.csv with 1 or 0. Blank and uncertain "
            "labels are excluded from training."
        )
    labels = [row["relevance_label_normalized"] for row in trainable]
    n_pos = sum(1 for label in labels if label == 1)
    n_neg = sum(1 for label in labels if label == 0)
    if n_pos < MIN_PER_CLASS or n_neg < MIN_PER_CLASS:
        return (
            f"Need at least {MIN_PER_CLASS} Relevant and {MIN_PER_CLASS} Irrelevant "
            f"human labels before training. Current trainable counts: "
            f"relevant={n_pos}, irrelevant={n_neg}, total={len(trainable)}."
        )
    if len(trainable) < MIN_TRAINABLE:
        return (
            f"Only {len(trainable)} trainable rows. A pilot of about 100 labelled "
            "articles is recommended before quoting evaluation numbers."
        )
    return None


def train_from_labelled_csv(path: str | None = None, persist: bool = True) -> dict:
    labelled_path = path or labelled_news_path()
    if not os.path.exists(labelled_path):
        raise FileNotFoundError(
            f"Missing labelled dataset: {labelled_path}. "
            "Export an annotation queue and complete human labels first."
        )
    loaded = load_labelled_rows(labelled_path)
    blocked = training_blocked_message(loaded)
    if blocked:
        return {
            "ok": False,
            "status": "pending_human_annotation",
            "message": blocked,
            "trainable": len(loaded["trainable"]),
            "unlabelled": len(loaded["unlabelled"]),
            "uncertain": len(loaded["uncertain"]),
            "invalid": len(loaded["invalid"]),
            "metrics": None,
        }

    rows = loaded["trainable"]
    texts = [row["text"] for row in rows]
    labels = [int(row["relevance_label_normalized"]) for row in rows]
    groups = [row["group_id"] for row in rows]
    try:
        split = grouped_train_test_split(texts, labels, groups)
    except SplitError as exc:
        return {
            "ok": False,
            "status": "split_failed",
            "message": str(exc),
            "metrics": None,
        }

    ensure_ml_dirs()
    comparison_rows = []
    model_metrics = {}
    for name in MODEL_NAMES:
        pipeline = build_pipeline(name)
        fitted, y_pred, train_seconds, predict_seconds = timed_fit_predict(
            pipeline,
            split["train"]["texts"],
            split["train"]["labels"],
            split["test"]["texts"],
        )
        metrics = evaluate_predictions(
            split["test"]["labels"],
            y_pred,
            train_seconds=train_seconds,
            predict_seconds=predict_seconds,
        )
        artifacts = save_evaluation_artifacts(name, metrics)
        metrics["artifacts"] = artifacts
        metrics["model_config"] = MODEL_CONFIGS[name]
        model_metrics[name] = metrics
        comparison_rows.append(
            {
                "model": name,
                "display_name": MODEL_CONFIGS[name]["display_name"],
                "accuracy": metrics["accuracy"],
                "relevant_precision": metrics["relevant_precision"],
                "relevant_recall": metrics["relevant_recall"],
                "relevant_f1": metrics["relevant_f1"],
                "macro_f1": metrics["macro_f1"],
                "weighted_f1": metrics["weighted_f1"],
                "train_seconds": train_seconds,
                "predict_seconds": predict_seconds,
            }
        )
        if persist:
            bundle = {
                "pipeline": fitted,
                "model_name": name,
                "metadata": {
                    "trained_at": datetime.now(timezone.utc).isoformat(),
                    "labelled_path": labelled_path,
                    "dataset_fingerprint": dataset_fingerprint(rows),
                    "n_trainable": len(rows),
                    "split_strategy": split["strategy"],
                    "random_seed": RANDOM_SEED,
                },
            }
            joblib.dump(bundle, model_artifact_path(name))

    ranking = sorted(comparison_rows, key=lambda row: row["relevant_f1"], reverse=True)
    summary = {
        "ok": True,
        "status": "trained",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "labelled_path": labelled_path,
        "dataset_fingerprint": dataset_fingerprint(rows),
        "n_labelled_file_rows": len(loaded["all_rows"]),
        "n_trainable": len(rows),
        "n_unlabelled": len(loaded["unlabelled"]),
        "n_uncertain": len(loaded["uncertain"]),
        "class_distribution": {
            "relevant": sum(1 for label in labels if label == 1),
            "irrelevant": sum(1 for label in labels if label == 0),
        },
        "split": {
            "strategy": split["strategy"],
            "test_size": split["test_size"],
            "random_seed": split["random_state"],
            "unique_groups": split["unique_groups"],
            "leaked_groups": split["leaked_groups"],
            "warning": split["warning"],
            "train_class_counts": split["train_class_counts"],
            "test_class_counts": split["test_class_counts"],
            "n_train": len(split["train"]["labels"]),
            "n_test": len(split["test"]["labels"]),
        },
        "dependency_versions": {
            "python": sys.version.split()[0],
            "scikit-learn": _pkg_version("scikit-learn"),
            "pandas": _pkg_version("pandas"),
            "joblib": _pkg_version("joblib"),
        },
        "comparison": comparison_rows,
        "best_model_by_relevant_f1": ranking[0]["model"] if ranking else None,
        "models": model_metrics,
        "accuracy_caveat": (
            "Accuracy alone is misleading when Relevant and Irrelevant counts differ. "
            "A classifier that always predicts the majority class can look accurate "
            "while missing the minority class. Precision, recall, and F1 for Relevant "
            "are the primary comparison metrics."
        ),
    }

    comparison_csv = os.path.join(reports_dir(), "model_comparison.csv")
    metrics_json = os.path.join(reports_dir(), "model_metrics.json")
    with open(comparison_csv, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(comparison_rows[0].keys()))
        writer.writeheader()
        writer.writerows(comparison_rows)
    with open(metrics_json, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2)
    summary["report_paths"] = {
        "comparison_csv": comparison_csv,
        "metrics_json": metrics_json,
    }
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Train five TF-IDF classifier pipelines on labelled_news.csv."
    )
    parser.add_argument("--labelled-csv", default=None)
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Evaluate without writing .joblib files.",
    )
    args = parser.parse_args()
    result = train_from_labelled_csv(path=args.labelled_csv, persist=not args.no_save)
    print(json.dumps({k: v for k, v in result.items() if k != "models"}, indent=2, default=str))
    if result.get("ok"):
        print("\nPer-model relevant F1:")
        for row in result["comparison"]:
            print(f"  {row['model']}: {row['relevant_f1']:.4f}")
        print(f"\nBest by relevant F1: {result['best_model_by_relevant_f1']}")
        return 0
    print(f"\nTraining not completed: {result.get('message')}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
