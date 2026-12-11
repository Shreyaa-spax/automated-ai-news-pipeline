"""Attach ML predictions to existing NEWS records without replacing crawler logic."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from ml.config import decision_threshold, ml_mode, selected_model_name
from ml.predict import ModelLoadError, load_pipeline, predict_texts
from ml.preprocess import combine_title_description, is_usable_text


def _attach(record: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    updated = deepcopy(record)
    updated["ml"] = payload
    return updated


def apply_news_ml(
    news_records: list[dict[str, Any]],
    mode: str | None = None,
    model_name: str | None = None,
    threshold: float | None = None,
    pipeline_bundle: dict | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (possibly filtered) news records plus a diagnostic report.

    disabled: original records unchanged.
    shadow: predictions attached; selection unchanged.
    enforce: drop predicted-irrelevant articles only when the model loads.
    """
    resolved_mode = mode or ml_mode()
    resolved_model = model_name or selected_model_name()
    resolved_threshold = threshold if threshold is not None else decision_threshold()
    report: dict[str, Any] = {
        "mode": resolved_mode,
        "model_name": resolved_model,
        "threshold": resolved_threshold,
        "input_count": len(news_records),
        "output_count": len(news_records),
        "predicted_relevant": 0,
        "predicted_irrelevant": 0,
        "skipped_empty_text": 0,
        "model_loaded": False,
        "error": None,
    }

    if resolved_mode == "disabled":
        report["note"] = "ML inference skipped; existing pipeline behaviour preserved."
        return news_records, report

    try:
        bundle = pipeline_bundle or load_pipeline(model_name=resolved_model)
        pipeline = bundle["pipeline"]
        report["model_loaded"] = True
    except (ModelLoadError, ValueError) as exc:
        report["error"] = str(exc)
        report["note"] = (
            "Model could not be loaded. Articles were kept (nothing was discarded)."
        )
        annotated = [
            _attach(
                record,
                {
                    "mode": resolved_mode,
                    "model_name": resolved_model,
                    "status": "model_unavailable",
                    "error": str(exc),
                },
            )
            for record in news_records
        ]
        if resolved_mode == "enforce":
            # Safe fallback: do not wipe the news set.
            return annotated, report
        return annotated, report

    kept: list[dict[str, Any]] = []
    for record in news_records:
        content = record.get("content") or {}
        text = combine_title_description(content.get("title"), content.get("text"))
        if not is_usable_text(text):
            report["skipped_empty_text"] += 1
            payload = {
                "mode": resolved_mode,
                "model_name": resolved_model,
                "status": "skipped_empty_text",
            }
            kept.append(_attach(record, payload))
            continue

        prediction = predict_texts(pipeline, [text])[0]
        predicted_label = int(prediction["predicted_label"])
        # Probability-based threshold only when a real probability exists.
        if "relevant_probability" in prediction:
            predicted_relevant = prediction["relevant_probability"] >= resolved_threshold
            predicted_label = 1 if predicted_relevant else 0
        else:
            predicted_relevant = predicted_label == 1

        if predicted_relevant:
            report["predicted_relevant"] += 1
        else:
            report["predicted_irrelevant"] += 1

        payload = {
            "mode": resolved_mode,
            "model_name": resolved_model,
            "status": "ok",
            "predicted_label": predicted_label,
            "predicted_class": "relevant" if predicted_relevant else "irrelevant",
            **{
                key: prediction[key]
                for key in (
                    "relevant_probability",
                    "decision_score",
                    "score_is_calibrated_probability",
                )
                if key in prediction
            },
        }
        annotated = _attach(record, payload)
        if resolved_mode == "enforce" and not predicted_relevant:
            continue
        kept.append(annotated)

    report["output_count"] = len(kept)
    if resolved_mode == "shadow":
        report["note"] = (
            "Shadow mode records predictions only. Ranking/export still uses all articles."
        )
    return kept, report
