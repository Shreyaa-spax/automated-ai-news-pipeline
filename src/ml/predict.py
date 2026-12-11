"""Load a saved pipeline and predict relevance for new articles."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import joblib

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.bootstrap import ensure_import_paths
from ml.config import model_artifact_path, selected_model_name
from ml.models import has_predict_proba
from ml.preprocess import combine_title_description, is_usable_text

ensure_import_paths()


class ModelLoadError(RuntimeError):
    pass


def load_pipeline(model_name: str | None = None, path: str | None = None):
    artifact = path or model_artifact_path(model_name)
    if not os.path.exists(artifact):
        raise ModelLoadError(
            f"Trained model not found at {artifact}. "
            "Train models after human labelling, then retry."
        )
    try:
        payload = joblib.load(artifact)
    except Exception as exc:
        raise ModelLoadError(f"Could not load model at {artifact}: {exc}") from exc
    if isinstance(payload, dict) and "pipeline" in payload:
        return payload
    return {
        "pipeline": payload,
        "model_name": model_name or selected_model_name(),
        "metadata": {},
    }


def predict_texts(pipeline, texts: list[str]) -> list[dict[str, Any]]:
    preds = list(pipeline.predict(texts))
    proba = None
    decision = None
    if has_predict_proba(pipeline):
        proba = pipeline.predict_proba(texts)
        classes = list(pipeline.classes_)
        relevant_index = classes.index(1) if 1 in classes else None
    else:
        relevant_index = None
        if hasattr(pipeline, "decision_function"):
            decision = pipeline.decision_function(texts)

    rows = []
    for i, text in enumerate(texts):
        label = int(preds[i])
        row: dict[str, Any] = {
            "predicted_label": label,
            "predicted_class": "relevant" if label == 1 else "irrelevant",
            "input_text_empty": not is_usable_text(text),
        }
        if proba is not None and relevant_index is not None:
            row["relevant_probability"] = float(proba[i][relevant_index])
        if decision is not None:
            score = decision[i]
            row["decision_score"] = float(score.item() if hasattr(score, "item") else score)
            row["score_is_calibrated_probability"] = False
        rows.append(row)
    return rows


def predict_article(
    title: str,
    description: str = "",
    model_name: str | None = None,
    path: str | None = None,
) -> dict[str, Any]:
    bundle = load_pipeline(model_name=model_name, path=path)
    pipeline = bundle["pipeline"]
    text = combine_title_description(title, description)
    if not is_usable_text(text):
        return {
            "ok": False,
            "error": "Title and description are empty; cannot predict.",
            "model_name": bundle.get("model_name"),
        }
    result = predict_texts(pipeline, [text])[0]
    result.update(
        {
            "ok": True,
            "model_name": bundle.get("model_name") or model_name,
            "headline": title,
            "description": description,
        }
    )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Predict relevance for one article.")
    parser.add_argument("--title", required=True)
    parser.add_argument("--description", default="")
    parser.add_argument("--model", default=None, help="One of the five trained model names.")
    parser.add_argument("--model-path", default=None)
    args = parser.parse_args()
    try:
        result = predict_article(
            args.title,
            args.description,
            model_name=args.model,
            path=args.model_path,
        )
    except ModelLoadError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result.get("ok") else 2


if __name__ == "__main__":
    raise SystemExit(main())
