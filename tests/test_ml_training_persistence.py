"""End-to-end ML training persistence smoke test (synthetic data only).

This test drives the *existing* NewsLens workflow rather than a parallel
implementation:

    candidates -> pilot selection -> human labels -> merge -> labelled CSV
    -> load/validate -> grouped split -> train (persist) -> evaluate
    -> artifacts on disk -> load + predict -> fingerprint reproducibility

Every generated dataset and artifact is confined to ``tmp_path``. The real
``data/ml`` tree is snapshotted before the workflow and asserted byte-for-byte
unchanged afterwards, proving no permanent dataset or model artifact is
written, overwritten, or deleted.

No crawlers, RSS, external APIs, or LLM calls are used. Only synthetic records
are labelled; provisional/AI-generated labels are never treated as ground
truth.
"""

from __future__ import annotations

import hashlib
import pathlib

import joblib

from ml import MODEL_NAMES
from ml.create_annotation_pilot import select_pilot
from ml.dataset_loader import (
    ANNOTATION_COLUMNS,
    dataset_fingerprint,
    load_labelled_rows,
    write_csv,
)
from ml.merge_annotations import merge_annotations
from ml.predict import load_pipeline, predict_article, predict_texts
from ml.split import grouped_train_test_split
from ml.train_classifier import MIN_PER_CLASS, train_from_labelled_csv

# Real, permanent ML directory (independent of any monkeypatching of ml.paths).
REAL_ML_DIR = pathlib.Path(__file__).resolve().parents[1] / "data" / "ml"


def _snapshot(root: pathlib.Path) -> dict[str, str]:
    """Map every file under ``root`` to its sha256, plus a marker for directories."""
    snapshot: dict[str, str] = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            snapshot[f"{path.relative_to(root)}/"] = "<dir>"
        else:
            snapshot[str(path.relative_to(root))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return snapshot


def _synthetic_candidates() -> list[dict[str, str]]:
    """20 Relevant + 20 Irrelevant candidate rows with blank labels.

    Every row has a unique event id, URL and headline so that the loader assigns
    20+20 distinct groups. Distinct groups let ``GroupShuffleSplit`` place both
    classes in train and test without leakage.
    """
    rows: list[dict[str, str]] = []
    for i in range(20):
        rows.append(
            {
                "article_id": f"nl-ai-{i}",
                "headline": f"OpenAI and Anthropic expand generative AI model lineup {i}",
                "description": (
                    "The companies detailed new large language model releases, "
                    "AI research benchmarks, and enterprise AI product pricing."
                ),
                "article_text": "",
                "canonical_url": f"https://news.example.com/ai/{i}",
                "publisher": "AI Daily",
                "published_at": f"2026-01-{i + 1:02d}T00:00:00Z",
                "event_id": f"ai-event-{i}",
                "collected_at": "2026-01-31T00:00:00Z",
                "text_quality": "ok",
                "heuristic_ai_hint": "ai",
                "relevance_label": "",
                "annotation_notes": "",
            }
        )
    for i in range(20):
        rows.append(
            {
                "article_id": f"nl-sport-{i}",
                "headline": f"Premier League football club match recap {i}",
                "description": (
                    "Goals, yellow cards and stadium attendance from the weekend "
                    "fixtures across the domestic league."
                ),
                "article_text": "",
                "canonical_url": f"https://news.example.com/sport/{i}",
                "publisher": "Sports Wire",
                "published_at": f"2026-02-{i + 1:02d}T00:00:00Z",
                "event_id": f"sport-event-{i}",
                "collected_at": "2026-01-31T00:00:00Z",
                "text_quality": "ok",
                "heuristic_ai_hint": "",
                "relevance_label": "",
                "annotation_notes": "",
            }
        )
    return rows


def _confine_ml_paths(monkeypatch, tmp_path) -> pathlib.Path:
    """Redirect every ml.paths location into tmp_path and clear env overrides.

    ``ml.paths.project_root`` is the single source all artifact directories
    derive from, so patching it keeps the whole workflow inside ``tmp_path``.
    The env overrides are removed so the redirect genuinely comes from the
    patched root (a stronger guarantee than overriding models/reports alone).
    """
    monkeypatch.delenv("NEWSLENS_ML_MODELS_DIR", raising=False)
    monkeypatch.delenv("NEWSLENS_ML_REPORTS_DIR", raising=False)
    monkeypatch.setenv("NEWSLENS_ML_MODE", "disabled")
    monkeypatch.setattr("ml.paths.project_root", lambda: str(tmp_path))
    return tmp_path / "data" / "ml"


def test_full_training_persistence_workflow(tmp_path, monkeypatch):
    real_before = _snapshot(REAL_ML_DIR)
    ml_dir = _confine_ml_paths(monkeypatch, tmp_path)

    # 1. Synthetic candidate records (blank labels).
    candidates = _synthetic_candidates()
    assert len(candidates) == 40

    # 2. Exercise the existing pilot + merge helpers.
    pilot = select_pilot(candidates, limit=len(candidates))
    assert len(pilot) == 40
    assert all(row["relevance_label"] == "" for row in pilot)  # pilot never carries labels

    # Simulate human annotation of the pilot (no AI/provisional labels used).
    for row in pilot:
        row["relevance_label"] = "1" if row["article_id"].startswith("nl-ai-") else "0"
        row["annotation_notes"] = "synthetic label for smoke test"

    merged, report = merge_annotations(candidates, pilot)
    assert report["conflicts"] == []
    assert report["updated"] == 40

    # 3. Persist the merged, human-labelled dataset inside tmp_path.
    labelled_path = tmp_path / "labelled_news.csv"
    write_csv(str(labelled_path), merged, ANNOTATION_COLUMNS)

    # 4. Load + validate.
    loaded = load_labelled_rows(str(labelled_path))
    assert loaded["invalid"] == []
    assert loaded["uncertain"] == []
    assert loaded["unlabelled"] == []
    assert len(loaded["trainable"]) == 40
    labels = [row["relevance_label_normalized"] for row in loaded["trainable"]]
    assert labels.count(1) == 20 and labels.count(0) == 20

    # 5. Grouped train/test split with no leakage and both classes on each side.
    rows = loaded["trainable"]
    texts = [row["text"] for row in rows]
    split_labels = [int(row["relevance_label_normalized"]) for row in rows]
    groups = [row["group_id"] for row in rows]
    assert len(set(groups)) == 40
    split = grouped_train_test_split(texts, split_labels, groups)
    assert split["strategy"] == "group_shuffle"
    assert split["leaked_groups"] == []
    assert set(split["train"]["labels"]) == {0, 1}
    assert set(split["test"]["labels"]) == {0, 1}

    # 6/7. Train the existing classifier and persist artifacts inside tmp_path.
    result = train_from_labelled_csv(path=str(labelled_path), persist=True)
    assert result["ok"] is True
    assert result["status"] == "trained"
    assert set(result["models"]) == set(MODEL_NAMES)
    assert result["best_model_by_relevant_f1"] in MODEL_NAMES

    # Every model bundle and per-model report was actually written.
    models_dir = ml_dir / "models"
    reports_dir = ml_dir / "reports"
    assert models_dir.is_dir() and reports_dir.is_dir()
    for name in MODEL_NAMES:
        bundle_path = models_dir / f"{name}.joblib"
        assert bundle_path.exists()
        metrics = result["models"][name]
        assert 0.0 <= metrics["relevant_f1"] <= 1.0
        assert (reports_dir / "classification_reports" / f"{name}.json").exists()
        assert (reports_dir / "confusion_matrices" / f"{name}.csv").exists()
    assert (reports_dir / "model_comparison.csv").exists()
    assert (reports_dir / "model_metrics.json").exists()

    # 8. Dataset fingerprint reproducibility (in-memory, and persisted metadata).
    fp_loaded = dataset_fingerprint(rows)
    assert dataset_fingerprint([dict(row) for row in rows]) == fp_loaded
    assert result["dataset_fingerprint"] == fp_loaded
    bundle = joblib.load(models_dir / "logistic_regression.joblib")
    assert bundle["metadata"]["dataset_fingerprint"] == fp_loaded
    assert bundle["metadata"]["random_seed"] == 42
    assert bundle["metadata"]["n_trainable"] == 40

    # Saved model loads and predicts.
    loaded_bundle = load_pipeline(
        model_name="logistic_regression",
        path=str(models_dir / "logistic_regression.joblib"),
    )
    prediction = predict_texts(
        loaded_bundle["pipeline"],
        ["OpenAI releases a new large language model for developers"],
    )[0]
    assert prediction["predicted_label"] in (0, 1)
    article = predict_article(
        "Football club wins the championship",
        "Match report from the stadium",
        path=str(models_dir / "logistic_regression.joblib"),
    )
    assert article["ok"] is True

    # No permanent dataset or model artifact was touched.
    assert _snapshot(REAL_ML_DIR) == real_before


def test_dataset_fingerprint_is_reproducible(tmp_path):
    """Fingerprint depends only on ordered (id, url, label) content."""
    path = tmp_path / "labelled.csv"
    rows = _synthetic_candidates()
    for row in rows:
        row["relevance_label"] = "1" if row["article_id"].startswith("nl-ai-") else "0"
    write_csv(str(path), rows, ANNOTATION_COLUMNS)

    first = load_labelled_rows(str(path))
    second = load_labelled_rows(str(path))
    assert dataset_fingerprint(first["trainable"]) == dataset_fingerprint(second["trainable"])

    # Reordering input rows must not change the fingerprint.
    shuffled_path = tmp_path / "labelled_shuffled.csv"
    write_csv(str(shuffled_path), list(reversed(rows)), ANNOTATION_COLUMNS)
    shuffled = load_labelled_rows(str(shuffled_path))
    assert dataset_fingerprint(shuffled["trainable"]) == dataset_fingerprint(first["trainable"])


def test_training_gates_require_both_classes(tmp_path, monkeypatch):
    """Below MIN_PER_CLASS the existing trainer refuses without writing artifacts."""
    real_before = _snapshot(REAL_ML_DIR)
    ml_dir = _confine_ml_paths(monkeypatch, tmp_path)

    rows = _synthetic_candidates()
    for row in rows:
        row["relevance_label"] = "1" if row["article_id"].startswith("nl-ai-") else "0"
    # Keep only MIN_PER_CLASS - 1 irrelevant rows to fall below the gate.
    rows = [r for r in rows if r["relevance_label"] == "1"] + [
        r for r in rows if r["relevance_label"] == "0"
    ][: MIN_PER_CLASS - 1]
    path = tmp_path / "labelled.csv"
    write_csv(str(path), rows, ANNOTATION_COLUMNS)

    result = train_from_labelled_csv(path=str(path), persist=True)
    assert result["ok"] is False
    assert result["status"] == "pending_human_annotation"
    assert not (ml_dir / "models").exists()
    assert _snapshot(REAL_ML_DIR) == real_before
