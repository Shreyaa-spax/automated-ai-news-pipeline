"""Prepare provisional training data and evaluate only against human holdout labels."""

from __future__ import annotations

import csv
import json
import os
import time
from collections import Counter
from datetime import datetime, timezone
from typing import Any

import joblib

from ml import MODEL_NAMES
from ml.dataset_loader import assign_related_groups, canonical_url, read_csv, write_csv
from ml.evaluate_classifier import evaluate_predictions
from ml.labels import LabelError, normalize_label
from ml.models import MODEL_CONFIGS, build_pipeline
from ml.paths import human_verified_evaluation_path, models_dir, reports_dir

PROVISIONAL_SOURCE = "AI_GENERATED_PROVISIONAL"
EVALUATION_SOURCE = "HUMAN_VERIFIED"
MIN_TRAIN_PER_CLASS = 5
MIN_EVALUATION_PER_CLASS = 10
ALLOWED_CONFIDENCE = {"high", "medium"}


def prepare_provisional_training(
    suggestion_rows: list[dict], audit_rows: list[dict]
) -> tuple[list[dict], dict]:
    """Keep only explicit, non-low suggestions outside every audited group."""
    if not suggestion_rows:
        return [], {"excluded_uncertain": 0, "excluded_low_confidence": 0, "excluded_audit_groups": 0}
    if len({row.get("article_id", "") for row in suggestion_rows}) != len(suggestion_rows):
        raise ValueError("Suggestion dataset has duplicate or blank article IDs.")

    all_suggestions = [dict(row) for row in suggestion_rows]
    assign_related_groups(all_suggestions)
    by_id = {row["article_id"]: row for row in all_suggestions}
    audit_groups: set[str] = set()
    for audit in audit_rows:
        article_id = (audit.get("article_id") or "").strip()
        source = by_id.get(article_id)
        if source is None:
            raise ValueError(f"Audit article_id {article_id!r} is not in the suggestion file.")
        if canonical_url(audit.get("canonical_url")) != canonical_url(source.get("canonical_url")):
            raise ValueError(f"Audit URL does not match suggestion record {article_id}.")
        audit_groups.add(source["group_id"])

    prepared = []
    counts = Counter()
    for row in all_suggestions:
        suggestion = (row.get("suggested_relevance_label") or "").strip()
        confidence = (row.get("suggestion_confidence") or "").strip().lower()
        if row.get("suggestion_status") != "AI-generated-unverified":
            counts["excluded_unverified_status"] += 1
            continue
        if suggestion == "uncertain":
            counts["excluded_uncertain"] += 1
            continue
        if suggestion not in {"0", "1"}:
            counts["excluded_invalid_label"] += 1
            continue
        if confidence not in ALLOWED_CONFIDENCE:
            counts["excluded_low_confidence"] += 1
            continue
        if row["group_id"] in audit_groups:
            counts["excluded_audit_groups"] += 1
            continue
        candidate = dict(row)
        candidate["provisional_training_label"] = suggestion
        candidate["human_verified_label"] = ""
        candidate["label_provenance"] = PROVISIONAL_SOURCE
        candidate["training_role"] = "PROVISIONAL_TRAINING_ONLY"
        prepared.append(candidate)
    return prepared, dict(counts)


def _class_counts(rows: list[dict], label_field: str) -> dict[str, int]:
    counts = Counter(str(row.get(label_field, "")) for row in rows)
    return {"irrelevant": counts.get("0", 0), "relevant": counts.get("1", 0)}


def _validated_eval_rows(rows: list[dict]) -> tuple[list[dict], list[dict], dict]:
    usable, excluded = [], []
    for row in rows:
        if row.get("evaluation_role") != "HUMAN_VERIFIED_HELD_OUT" or row.get("label_provenance") != EVALUATION_SOURCE:
            raise ValueError("Evaluation input contains a row not marked HUMAN_VERIFIED_HELD_OUT.")
        try:
            label = normalize_label(row.get("human_verified_label"))
        except LabelError as exc:
            raise ValueError(str(exc)) from exc
        if label in (0, 1):
            prepared = dict(row)
            prepared["_label"] = int(label)
            usable.append(prepared)
        else:
            excluded.append(row)
    return usable, excluded, _class_counts(usable, "_label")


def evaluation_block_reason(
    training_rows: list[dict], evaluation_rows: list[dict], min_per_class: int = MIN_EVALUATION_PER_CLASS
) -> str | None:
    if not evaluation_rows:
        return "No human-verified evaluation labels are available. Complete and merge the audit first."
    try:
        usable, _, eval_counts = _validated_eval_rows(evaluation_rows)
    except ValueError as exc:
        return f"Evaluation labels are not valid human reference labels: {exc}"
    if not usable:
        return "No binary human-verified labels are available; blank and uncertain labels are excluded."
    missing = [name for name, count in eval_counts.items() if count < min_per_class]
    if missing:
        return (
            f"Need at least {min_per_class} human-verified examples per class for comparison; "
            f"current counts are irrelevant={eval_counts['irrelevant']}, relevant={eval_counts['relevant']}."
        )
    train_counts = _class_counts(training_rows, "provisional_training_label")
    if not training_rows or any(train_counts[name] < MIN_TRAIN_PER_CLASS for name in train_counts):
        return (
            f"Provisional training data needs at least {MIN_TRAIN_PER_CLASS} examples per class; "
            f"current counts are irrelevant={train_counts['irrelevant']}, relevant={train_counts['relevant']}."
        )
    combined = [dict(row) for row in training_rows] + [dict(row) for row in usable]
    assign_related_groups(combined)
    train_groups = {row["group_id"] for row in combined[:len(training_rows)]}
    eval_groups = {row["group_id"] for row in combined[len(training_rows):]}
    overlap = train_groups & eval_groups
    if overlap:
        return f"Training/evaluation group leakage detected ({len(overlap)} shared group(s)); no models were fit."
    return None


def train_and_evaluate_provisional(
    training_rows: list[dict],
    evaluation_rows: list[dict],
    persist: bool = False,
    min_eval_per_class: int = MIN_EVALUATION_PER_CLASS,
) -> dict[str, Any]:
    """Fit five models on provisional labels; report only versus human labels."""
    blocked = evaluation_block_reason(training_rows, evaluation_rows, min_eval_per_class)
    if blocked:
        return {"ok": False, "status": "pending_human_verified_evaluation", "message": blocked, "comparison": []}
    invalid_training = [
        row for row in training_rows
        if row.get("label_provenance") != PROVISIONAL_SOURCE
        or row.get("training_role") != "PROVISIONAL_TRAINING_ONLY"
        or row.get("suggestion_status") != "AI-generated-unverified"
        or (row.get("suggestion_confidence") or "").strip().lower() not in ALLOWED_CONFIDENCE
        or (row.get("suggested_relevance_label") or "").strip() not in {"0", "1"}
        or row.get("provisional_training_label") != row.get("suggested_relevance_label")
        or (row.get("human_verified_label") or "").strip()
    ]
    if invalid_training:
        return {
            "ok": False,
            "status": "invalid_training_provenance",
            "message": (
                "Training rows must be eligible High/Medium AI suggestions marked "
                "AI_GENERATED_PROVISIONAL, binary, and not human-verified."
            ),
            "comparison": [],
        }
    eval_rows, excluded, eval_counts = _validated_eval_rows(evaluation_rows)
    train_x = [row.get("headline", "") + " " + row.get("description", "") for row in training_rows]
    train_y = [int(row["provisional_training_label"]) for row in training_rows]
    test_x = [row.get("headline", "") + " " + row.get("description", "") for row in eval_rows]
    test_y = [int(row["_label"]) for row in eval_rows]

    comparisons, model_details = [], {}
    confusion_dir = os.path.join(reports_dir(), "human_verified_confusion_matrices")
    if persist:
        os.makedirs(confusion_dir, exist_ok=True)
    for name in MODEL_NAMES:
        pipeline = build_pipeline(name)
        start = time.perf_counter()
        pipeline.fit(train_x, train_y)
        train_seconds = time.perf_counter() - start
        start = time.perf_counter()
        predictions = list(pipeline.predict(test_x))
        prediction_seconds = time.perf_counter() - start
        metrics = evaluate_predictions(test_y, predictions, train_seconds, prediction_seconds)
        row = {
            "model": name,
            "display_name": MODEL_CONFIGS[name]["display_name"],
            "accuracy": metrics["accuracy"],
            "relevant_precision": metrics["relevant_precision"],
            "relevant_recall": metrics["relevant_recall"],
            "relevant_f1": metrics["relevant_f1"],
            "macro_f1": metrics["macro_f1"],
            "weighted_f1": metrics["weighted_f1"],
            "train_seconds": train_seconds,
            "predict_seconds": prediction_seconds,
            "evaluation_label_source": EVALUATION_SOURCE,
            "training_label_source": PROVISIONAL_SOURCE,
        }
        comparisons.append(row)
        model_details[name] = {
            "metrics": metrics,
            "confusion_matrix": metrics["confusion_matrix"],
            "training_config": MODEL_CONFIGS[name],
        }
        if persist:
            confusion_path = os.path.join(confusion_dir, f"{name}.csv")
            matrix = metrics["confusion_matrix"]["matrix"]
            with open(confusion_path, "w", encoding="utf-8", newline="") as handle:
                handle.write("true\\pred,irrelevant,relevant\n")
                handle.write(f"irrelevant,{matrix[0][0]},{matrix[0][1]}\n")
                handle.write(f"relevant,{matrix[1][0]},{matrix[1][1]}\n")
            model_details[name]["confusion_matrix_csv"] = confusion_path
        if persist:
            os.makedirs(models_dir(), exist_ok=True)
            path = os.path.join(models_dir(), f"provisional_{name}.joblib")
            joblib.dump({
                "pipeline": pipeline,
                "model_name": name,
                "metadata": {
                    "training_label_source": PROVISIONAL_SOURCE,
                    "evaluation_label_source": EVALUATION_SOURCE,
                    "n_training_rows": len(training_rows),
                    "n_human_evaluation_rows": len(eval_rows),
                    "trained_at": datetime.now(timezone.utc).isoformat(),
                },
            }, path)

    summary = {
        "status": "provisional_training_evaluated_on_human_holdout",
        "training_label_source": PROVISIONAL_SOURCE,
        "evaluation_label_source": EVALUATION_SOURCE,
        "training_rows": len(training_rows),
        "training_class_distribution": _class_counts(training_rows, "provisional_training_label"),
        "human_evaluation_rows": len(eval_rows),
        "excluded_blank_or_uncertain_human_labels": len(excluded),
        "human_evaluation_class_distribution": eval_counts,
        "human_evaluation_sample_note": (
            "The review set was stratified by AI-generated suggestion class. Metrics describe this "
            "human-reviewed audit sample and should not be read as population-weighted performance."
        ),
        "model_selection_performed": False,
        "generalization_claim": "Not established; audit sample size and suggestion-stratified sampling limit conclusions.",
        "comparison": comparisons,
        "models": model_details,
    }
    if persist:
        os.makedirs(reports_dir(), exist_ok=True)
        comparison_path = os.path.join(reports_dir(), "human_verified_provisional_model_comparison.csv")
        report_path = os.path.join(reports_dir(), "human_verified_provisional_model_report.json")
        with open(comparison_path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(comparisons[0]))
            writer.writeheader()
            writer.writerows(comparisons)
        with open(report_path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
        summary["report_paths"] = {"comparison_csv": comparison_path, "report_json": report_path}
    return {"ok": True, **summary}


def build_provisional_from_files(
    suggestion_path: str,
    audit_path: str,
    output_path: str,
) -> dict:
    suggestions, audit = read_csv(suggestion_path), read_csv(audit_path)
    prepared, counts = prepare_provisional_training(suggestions, audit)
    if not prepared:
        raise ValueError("No eligible provisional training rows remain outside the audit groups.")
    write_csv(output_path, prepared, list(prepared[0]))
    return {"rows": len(prepared), "class_distribution": _class_counts(prepared, "provisional_training_label"), "excluded": counts}


def load_provisional_rows(path: str) -> list[dict]:
    return read_csv(path)


def load_human_evaluation_rows(path: str | None = None) -> list[dict]:
    target = path or human_verified_evaluation_path()
    return read_csv(target) if os.path.exists(target) else []
