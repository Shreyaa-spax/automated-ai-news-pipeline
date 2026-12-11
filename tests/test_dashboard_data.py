from __future__ import annotations

import json

import pandas as pd

import dashboard_data
from dashboard_data import (
    evaluation_metric_frame,
    filter_article_frame,
    get_model_states,
    label_provenance_frame,
    load_evaluation_comparison,
    load_latest_collection_report,
    load_dashboard_data,
    load_valid_evaluation_report,
    missing_field_frame,
    paginate_frame,
    publication_trend_frame,
    publisher_count_frame,
    safe_predict,
    sort_article_frame,
)


def test_dashboard_loads_real_style_data_and_keeps_provenance_separate(tmp_path):
    ml = tmp_path / "data" / "ml"
    ml.mkdir(parents=True)
    pd.DataFrame([
        {"article_id": "a1", "headline": "AI headline", "description": "story", "canonical_url": "https://x/1", "publisher": "Publisher", "relevance_label": ""},
        {"article_id": "a2", "headline": "Other", "description": "text", "canonical_url": "https://x/2", "publisher": "Publisher 2", "relevance_label": "1"},
    ]).to_csv(ml / "annotation_queue.csv", index=False)
    pd.DataFrame([
        {"article_id": "a1", "suggested_relevance_label": "1", "suggestion_confidence": "High"},
        {"article_id": "a2", "suggested_relevance_label": "0", "suggestion_confidence": "Medium"},
    ]).to_csv(ml / "annotation_queue_with_suggestions.csv", index=False)
    pd.DataFrame([{"article_id": "a1", "provisional_training_label": "1"}]).to_csv(ml / "provisional_training.csv", index=False)
    pd.DataFrame([{"article_id": "a2", "relevance_label": "1"}]).to_csv(ml / "labelled_news.csv", index=False)

    result = load_dashboard_data(tmp_path)

    assert result["stats"]["queue_rows"] == 2
    assert result["stats"]["suggestions"]["relevant"] == 1
    assert result["stats"]["suggestions"]["irrelevant"] == 1
    assert result["stats"]["provisional"]["relevant"] == 1
    assert result["stats"]["labelled_rows"] == 1
    assert result["stats"]["audit_completed"] == 0
    assert result["articles"].loc[0, "label_source"] == "AI suggestion (unverified)"
    assert result["articles"].loc[1, "label_source"] == "Human label"
    assert result["stats"]["human_verified_rows"] == 0


def test_dashboard_includes_only_new_unique_rows_from_consolidated_dataset(tmp_path):
    ml = tmp_path / "data" / "ml"
    ml.mkdir(parents=True)
    queue = pd.DataFrame([
        {"article_id": "a1", "headline": "Original", "canonical_url": "https://x/1", "publisher": "Publisher", "relevance_label": ""},
    ])
    queue.to_csv(ml / "annotation_queue.csv", index=False)
    pd.DataFrame([
        {"article_id": "a1", "headline": "Original", "canonical_url": "https://x/1", "publisher": "Publisher", "relevance_label": ""},
        {"article_id": "a2", "headline": "Expansion", "canonical_url": "https://x/2", "publisher": "New publisher", "relevance_label": "", "source_feed_url": "https://feed.test/rss"},
        {"article_id": "dup", "headline": "Duplicate", "canonical_url": "https://x/2/?utm_source=rss", "publisher": "New publisher", "relevance_label": ""},
    ]).to_csv(ml / "expansion_consolidated_20261020T000000Z.csv", index=False)

    result = load_dashboard_data(tmp_path)

    assert result["stats"]["queue_rows"] == 2
    assert set(result["review_population"]["article_id"]) == {"a1", "a2"}
    assert result["review_population"].loc[result["review_population"]["article_id"] == "a2", "relevance_label"].iloc[0] == ""
    assert len(result["review_corpus"]) == 2


def test_missing_model_is_safe_and_does_not_fabricate_prediction(tmp_path):
    result = safe_predict("logistic_regression", "A headline", "A description", tmp_path)
    assert result["ok"] is False
    assert "No valid trained model" in result["message"]


def test_model_availability_and_verified_report_provenance(tmp_path, monkeypatch):
    states = get_model_states(tmp_path)
    assert len(states) == 5
    assert all(state["implemented"] and not state["trained"] and not state["saved"] for state in states)
    reports = tmp_path / "data" / "ml" / "reports"
    reports.mkdir(parents=True)
    report = reports / "human_verified_provisional_model_report.json"
    report.write_text(json.dumps({"evaluation_label_source": "AI_GENERATED_PROVISIONAL"}), encoding="utf-8")
    assert load_valid_evaluation_report(tmp_path) is None
    report.write_text(json.dumps({"evaluation_label_source": "HUMAN_VERIFIED", "training_label_source": "AI_GENERATED_PROVISIONAL"}), encoding="utf-8")
    assert load_valid_evaluation_report(tmp_path) is None
    model_names = ["logistic_regression", "multinomial_nb", "linear_svc", "decision_tree", "random_forest"]
    monkeypatch_states = [{"name": name, "trained": True} for name in model_names]
    monkeypatch.setattr(dashboard_data, "get_model_states", lambda root: monkeypatch_states)
    report.write_text(json.dumps({
        "evaluation_label_source": "HUMAN_VERIFIED",
        "training_label_source": "AI_GENERATED_PROVISIONAL",
        "comparison": [{"model": name} for name in model_names],
    }), encoding="utf-8")
    assert load_valid_evaluation_report(tmp_path)["evaluation_label_source"] == "HUMAN_VERIFIED"


def test_explorer_filters_searches_sorts_and_paginates_without_mutation():
    source = pd.DataFrame([
        {"article_id": "b", "headline": "Beta story", "publisher": "P2", "label_source": "Human label"},
        {"article_id": "a", "headline": "Alpha AI", "publisher": "P1", "label_source": "AI suggestion (unverified)"},
        {"article_id": "c", "headline": "Gamma", "publisher": "P1", "label_source": "Human label"},
    ])
    filtered = filter_article_frame(source, query="ai", publishers=["P1"], label_sources=["AI suggestion (unverified)"])
    assert filtered["article_id"].tolist() == ["a"]
    ordered = sort_article_frame(source, "headline", ascending=True)
    assert ordered["article_id"].tolist() == ["a", "b", "c"]
    page, last_page = paginate_frame(ordered, page=99, page_size=2)
    assert last_page == 1
    assert page["article_id"].tolist() == ["c"]
    assert source["article_id"].tolist() == ["b", "a", "c"]


def test_chart_data_uses_only_actual_rows_and_keeps_provenance_populations_distinct(tmp_path):
    frame = pd.DataFrame([
        {"publisher": "P1", "published_at": "2026-01-15", "headline": "One", "description": "", "canonical_url": "https://x/1"},
        {"publisher": "P1", "published_at": "2026-02-15", "headline": "Two", "description": "Text", "canonical_url": ""},
        {"publisher": "P2", "published_at": "bad-date", "headline": "", "description": "Text", "canonical_url": "https://x/3"},
    ])
    assert publisher_count_frame(frame).set_index("publisher")["articles"].to_dict() == {"P1": 2, "P2": 1}
    assert publication_trend_frame(frame)["articles"].tolist() == [1, 1]
    assert missing_field_frame(frame).set_index("field")["missing"].to_dict()["Headline"] == 1
    provenance = label_provenance_frame({"suggestion_rows": 3, "provisional_rows": 2, "training_annotation_counts": {"reviewed": 1}, "human_verified_rows": 20})
    assert provenance["articles"].tolist() == [3, 2, 1, 20]
    assert load_latest_collection_report(tmp_path) is None
    assert load_evaluation_comparison(tmp_path).empty


def test_comparison_chart_preparation_reads_real_metric_columns():
    comparison = pd.DataFrame([{
        "model": "logistic_regression", "display_name": "Logistic Regression", "accuracy": "0.85",
        "relevant_precision": "0.9", "relevant_recall": "0.8", "relevant_f1": "0.84",
    }])
    chart_data = evaluation_metric_frame(comparison)
    assert set(chart_data["metric"]) == {"Accuracy", "Precision", "Recall", "F1"}
    assert chart_data["score"].tolist() == [0.85, 0.9, 0.8, 0.84]
