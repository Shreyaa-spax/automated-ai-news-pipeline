"""Metrics for the Relevant class plus confusion-matrix artifacts."""

from __future__ import annotations

import json
import os
import time
from typing import Any

from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
)

from ml import POSITIVE_CLASS
from ml.paths import classification_reports_dir, confusion_matrices_dir, ensure_ml_dirs


def evaluate_predictions(
    y_true: list[int],
    y_pred: list[int],
    train_seconds: float | None = None,
    predict_seconds: float | None = None,
) -> dict[str, Any]:
    labels = [0, 1]
    report = classification_report(
        y_true,
        y_pred,
        labels=labels,
        target_names=["irrelevant", "relevant"],
        output_dict=True,
        zero_division=0,
    )
    matrix = confusion_matrix(y_true, y_pred, labels=labels)
    return {
        "positive_class": "relevant",
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "relevant_precision": float(
            precision_score(y_true, y_pred, pos_label=POSITIVE_CLASS, zero_division=0)
        ),
        "relevant_recall": float(
            recall_score(y_true, y_pred, pos_label=POSITIVE_CLASS, zero_division=0)
        ),
        "relevant_f1": float(
            f1_score(y_true, y_pred, pos_label=POSITIVE_CLASS, zero_division=0)
        ),
        "macro_f1": float(f1_score(y_true, y_pred, average="macro", zero_division=0)),
        "weighted_f1": float(
            f1_score(y_true, y_pred, average="weighted", zero_division=0)
        ),
        "confusion_matrix": {
            "labels": ["irrelevant", "relevant"],
            "matrix": matrix.tolist(),
            "true_irrelevant_pred_irrelevant": int(matrix[0][0]),
            "true_irrelevant_pred_relevant": int(matrix[0][1]),
            "true_relevant_pred_irrelevant": int(matrix[1][0]),
            "true_relevant_pred_relevant": int(matrix[1][1]),
        },
        "classification_report": report,
        "train_seconds": train_seconds,
        "predict_seconds": predict_seconds,
        "n_test": len(y_true),
    }


def timed_fit_predict(pipeline, x_train, y_train, x_test):
    start = time.perf_counter()
    pipeline.fit(x_train, y_train)
    train_seconds = time.perf_counter() - start
    start = time.perf_counter()
    y_pred = pipeline.predict(x_test)
    predict_seconds = time.perf_counter() - start
    return pipeline, list(y_pred), train_seconds, predict_seconds


def save_evaluation_artifacts(model_name: str, metrics: dict[str, Any]) -> dict[str, str]:
    ensure_ml_dirs()
    report_path = os.path.join(classification_reports_dir(), f"{model_name}.json")
    with open(report_path, "w", encoding="utf-8") as handle:
        json.dump(metrics, handle, indent=2)

    image_path = os.path.join(confusion_matrices_dir(), f"{model_name}.png")
    csv_path = os.path.join(confusion_matrices_dir(), f"{model_name}.csv")
    matrix = metrics["confusion_matrix"]["matrix"]
    with open(csv_path, "w", encoding="utf-8") as handle:
        handle.write("true\\pred,irrelevant,relevant\n")
        handle.write(f"irrelevant,{matrix[0][0]},{matrix[0][1]}\n")
        handle.write(f"relevant,{matrix[1][0]},{matrix[1][1]}\n")

    plot_error = None
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from sklearn.metrics import ConfusionMatrixDisplay
        import numpy as np

        display = ConfusionMatrixDisplay(
            confusion_matrix=np.array(matrix),
            display_labels=["irrelevant", "relevant"],
        )
        display.plot(cmap="Blues", colorbar=False)
        plt.title(f"{model_name} confusion matrix")
        plt.tight_layout()
        plt.savefig(image_path, dpi=140)
        plt.close()
    except Exception as exc:
        plot_error = str(exc)
        image_path = ""

    return {
        "classification_report": report_path,
        "confusion_matrix_csv": csv_path,
        "confusion_matrix_png": image_path,
        "plot_error": plot_error or "",
    }
