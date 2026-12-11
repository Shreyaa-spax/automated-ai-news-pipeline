import os

import joblib

from ml import MODEL_NAMES
from ml.dataset_loader import ANNOTATION_COLUMNS, write_csv
from ml.models import build_all_pipelines
from ml.predict import ModelLoadError, load_pipeline, predict_article, predict_texts
from ml.train_classifier import train_from_labelled_csv


def _labelled_rows():
    rows = []
    for i in range(18):
        rows.append(
            {
                "article_id": f"ai-{i}",
                "headline": f"OpenAI and Google expand generative AI tools {i}",
                "description": "Machine learning models, neural networks, and LLM products.",
                "canonical_url": f"https://example.com/ai/{i}",
                "publisher": "TechCrunch AI",
                "event_id": f"ai-{i}",
                "relevance_label": "1",
            }
        )
    for i in range(18):
        rows.append(
            {
                "article_id": f"sport-{i}",
                "headline": f"Premier League football club match recap {i}",
                "description": "Goals, yellow cards, and stadium attendance.",
                "canonical_url": f"https://example.com/sport/{i}",
                "publisher": "BBC World",
                "event_id": f"sport-{i}",
                "relevance_label": "1" if False else "0",
            }
        )
    return rows


def test_all_five_pipelines_fit_and_roundtrip(tmp_path, monkeypatch):
    labelled = tmp_path / "labelled_news.csv"
    write_csv(str(labelled), _labelled_rows(), ANNOTATION_COLUMNS)
    models_dir = tmp_path / "models"
    models_dir.mkdir()
    reports_dir = tmp_path / "reports"
    monkeypatch.setenv("NEWSLENS_ML_MODELS_DIR", str(models_dir))
    monkeypatch.setenv("NEWSLENS_ML_REPORTS_DIR", str(reports_dir))

    result = train_from_labelled_csv(path=str(labelled), persist=True)
    assert result["ok"] is True
    assert set(result["models"]) == set(MODEL_NAMES)
    assert result["best_model_by_relevant_f1"] in MODEL_NAMES

    for name in MODEL_NAMES:
        path = models_dir / f"{name}.joblib"
        assert path.exists()
        bundle = joblib.load(path)
        pipeline = bundle["pipeline"]
        assert "tfidf" in pipeline.named_steps
        assert "clf" in pipeline.named_steps
        prediction = predict_texts(
            pipeline,
            ["OpenAI releases a new large language model for developers"],
        )[0]
        assert prediction["predicted_label"] in (0, 1)

    loaded = load_pipeline(model_name="logistic_regression", path=str(models_dir / "logistic_regression.joblib"))
    article = predict_article(
        "Football club wins the championship",
        "Match report from the stadium",
        path=str(models_dir / "logistic_regression.joblib"),
    )
    assert article["ok"] is True
    assert loaded["pipeline"] is not None


def test_five_unfitted_pipelines_exist():
    pipelines = build_all_pipelines()
    assert list(pipelines) == list(MODEL_NAMES)


def test_missing_model_error(tmp_path):
    try:
        load_pipeline(path=str(tmp_path / "missing.joblib"))
        raise AssertionError("expected ModelLoadError")
    except ModelLoadError as exc:
        assert "not found" in str(exc).lower()


def test_training_blocked_without_labels(tmp_path):
    labelled = tmp_path / "empty.csv"
    write_csv(str(labelled), [], ANNOTATION_COLUMNS)
    result = train_from_labelled_csv(path=str(labelled), persist=False)
    assert result["ok"] is False
    assert result["status"] == "pending_human_annotation"
