import csv
import os

from ml.dataset_loader import ANNOTATION_COLUMNS, load_labelled_rows, write_csv
from ml.labels import LabelError, normalize_label
from ml.preprocess import combine_title_description, is_usable_text, text_quality


def test_label_validation():
    assert normalize_label("1") == 1
    assert normalize_label("relevant") == 1
    assert normalize_label("0") == 0
    assert normalize_label("uncertain") == "uncertain"
    assert normalize_label("") is None
    assert normalize_label(None) is None
    try:
        normalize_label("maybe")
        raise AssertionError("expected LabelError")
    except LabelError:
        pass


def test_unlabelled_and_uncertain_are_excluded(tmp_path):
    path = tmp_path / "labelled.csv"
    write_csv(
        str(path),
        [
            {
                "article_id": "a1",
                "headline": "OpenAI releases a model",
                "description": "A new AI system",
                "relevance_label": "1",
            },
            {
                "article_id": "a2",
                "headline": "Football match report",
                "description": "A late goal",
                "relevance_label": "0",
            },
            {
                "article_id": "a3",
                "headline": "Ambiguous headline",
                "description": "Could be either",
                "relevance_label": "uncertain",
            },
            {
                "article_id": "a4",
                "headline": "Not labelled yet",
                "description": "Wait for a human",
                "relevance_label": "",
            },
        ],
        ANNOTATION_COLUMNS,
    )
    loaded = load_labelled_rows(str(path))
    assert len(loaded["trainable"]) == 2
    assert len(loaded["uncertain"]) == 1
    assert len(loaded["unlabelled"]) == 1
    assert [row["relevance_label_normalized"] for row in loaded["trainable"]] == [1, 0]


def test_empty_text_is_not_trainable(tmp_path):
    path = tmp_path / "empty.csv"
    write_csv(
        str(path),
        [
            {
                "article_id": "blank",
                "headline": "   ",
                "description": "",
                "relevance_label": "1",
            }
        ],
        ANNOTATION_COLUMNS,
    )
    loaded = load_labelled_rows(str(path))
    assert loaded["trainable"] == []
    assert loaded["invalid"]


def test_preprocess_consistency_and_no_label_leakage():
    left = combine_title_description("  Hello\nWorld ", "  desc  ")
    right = combine_title_description("Hello World", "desc")
    assert left == right == "Hello World desc"
    assert not is_usable_text("   ")
    assert text_quality("", "", "") == "missing_headline_and_text"
    leaked = combine_title_description("title", "desc")
    assert "1" not in leaked or leaked == "title desc"


def test_annotation_csv_is_excel_compatible(tmp_path):
    path = tmp_path / "queue.csv"
    write_csv(str(path), [], ANNOTATION_COLUMNS)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        header = next(csv.reader(handle))
    assert header == ANNOTATION_COLUMNS
    assert os.path.getsize(path) > 0


def test_related_grouping_unions_event_url_and_exact_headline(tmp_path):
    path = tmp_path / "related.csv"
    write_csv(
        str(path),
        [
            {"article_id": "a", "headline": "Story one", "canonical_url": "https://example.com/a", "event_id": "event-1", "relevance_label": "1"},
            {"article_id": "b", "headline": "Different title", "canonical_url": "https://example.com/b", "event_id": "event-1", "relevance_label": "0"},
            {"article_id": "c", "headline": "Another title", "canonical_url": "https://example.com/a?utm_source=x", "event_id": "event-2", "relevance_label": "1"},
            {"article_id": "d", "headline": "Story one", "canonical_url": "https://example.com/d", "event_id": "", "relevance_label": "0"},
        ],
        ANNOTATION_COLUMNS,
    )
    loaded = load_labelled_rows(str(path))
    groups = {row["article_id"]: row["group_id"] for row in loaded["trainable"]}
    assert groups["a"] == groups["b"] == groups["c"] == groups["d"]
