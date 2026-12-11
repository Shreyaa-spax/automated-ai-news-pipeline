import os

from ml.integrate import apply_news_ml
from ml.models import build_pipeline
from sklearn.pipeline import Pipeline


def _news(title, text, url="https://example.com/a"):
    return {
        "schemaVersion": "1.0",
        "recordType": "NEWS",
        "source": {"name": "Test", "url": url},
        "content": {"title": title, "text": text, "published_date": "2026-10-01T00:00:00+00:00"},
        "collectedAt": "2026-10-01T00:00:00+00:00",
    }


def _tiny_bundle():
    texts = [
        "openai launches chatgpt and llm api",
        "google gemini model artificial intelligence",
        "neural network research paper machine learning",
        "football club wins soccer championship match",
        "basketball playoffs stadium attendance report",
        "weather forecast rain across the city",
    ]
    labels = [1, 1, 1, 0, 0, 0]
    pipeline: Pipeline = build_pipeline("logistic_regression")
    pipeline.fit(texts, labels)
    return {"pipeline": pipeline, "model_name": "logistic_regression", "metadata": {}}


def test_disabled_mode_does_not_change_records():
    records = [_news("OpenAI news", "LLM launch")]
    out, report = apply_news_ml(records, mode="disabled", pipeline_bundle=_tiny_bundle())
    assert out == records
    assert report["mode"] == "disabled"
    assert "ml" not in out[0]


def test_shadow_mode_keeps_all_articles():
    records = [
        _news("OpenAI model launch", "Artificial intelligence product"),
        _news("Football championship", "Match report from the league"),
    ]
    out, report = apply_news_ml(records, mode="shadow", pipeline_bundle=_tiny_bundle())
    assert len(out) == 2
    assert report["output_count"] == 2
    assert "ml" in out[0]
    assert out[0]["ml"]["mode"] == "shadow"


def test_enforce_mode_filters_irrelevant():
    records = [
        _news("OpenAI model launch", "Artificial intelligence product", url="https://e.com/1"),
        _news("Football championship", "Match report from the league", url="https://e.com/2"),
    ]
    out, report = apply_news_ml(records, mode="enforce", pipeline_bundle=_tiny_bundle())
    assert report["model_loaded"] is True
    assert len(out) <= len(records)
    assert all(item["ml"]["predicted_class"] == "relevant" for item in out)


def test_enforce_missing_model_keeps_articles(tmp_path, monkeypatch):
    monkeypatch.setenv("NEWSLENS_ML_MODELS_DIR", str(tmp_path))
    records = [_news("OpenAI news", "LLM launch")]
    out, report = apply_news_ml(records, mode="enforce", model_name="logistic_regression")
    assert report["model_loaded"] is False
    assert report["error"]
    assert len(out) == 1
    assert out[0]["recordType"] == "NEWS"


def test_invalid_mode_is_rejected():
    os.environ["NEWSLENS_ML_MODE"] = "bogus"
    try:
        from ml.config import ml_mode

        try:
            ml_mode()
            raise AssertionError("expected ValueError")
        except ValueError:
            pass
    finally:
        os.environ["NEWSLENS_ML_MODE"] = "disabled"
