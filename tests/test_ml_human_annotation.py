from __future__ import annotations

import csv
from pathlib import Path

import pytest

from ml.human_annotation import (
    annotation_counts,
    build_training_review_corpus,
    save_human_annotation,
)
from ml.paths import annotation_queue_path, suggestion_queue_path


def _article(article_id: str, *, event_id: str = "", title: str | None = None) -> dict[str, str]:
    return {
        "article_id": article_id,
        "headline": title or f"Headline {article_id}",
        "description": f"Description {article_id}",
        "canonical_url": f"https://news.test/{article_id}",
        "publisher": "Publisher A",
        "published_at": "2026-10-01",
        "event_id": event_id,
        "relevance_label": "",
        "annotation_notes": "",
    }


def test_save_persists_only_explicit_human_value_and_upserts_without_duplicates(tmp_path):
    queue = [_article("one")]
    candidate = dict(queue[0], suggested_relevance_label="0", suggestion_confidence="High")
    path = tmp_path / "human_annotation_ledger.csv"

    first = save_human_annotation(path, candidate, "1", "Reviewed from article text", queue, reviewed_at="2026-10-20T10:00:00+00:00")
    second = save_human_annotation(path, candidate, "1", "Reviewed from article text", queue, reviewed_at="2026-10-20T10:01:00+00:00")

    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert first["action"] == "added"
    assert second["action"] == "updated"
    assert len(rows) == 1
    assert rows[0]["human_verified_label"] == "1"
    assert rows[0]["relevance_label"] == ""
    assert rows[0]["label_provenance"] == "HUMAN_VERIFIED"
    assert rows[0]["source_reference"] == "Publisher A"
    assert "suggested_relevance_label" not in rows[0]
    assert queue[0]["relevance_label"] == ""


def test_label_validation_and_held_out_group_exclusion(tmp_path):
    queue = [_article("train"), _article("eval-neighbor", event_id="event-shared")]
    audit = [_article("eval", event_id="event-shared")]
    eligible, held = build_training_review_corpus(queue, audit)
    assert [row["article_id"] for row in eligible] == ["train"]
    assert [row["article_id"] for row in held] == ["eval-neighbor"]
    assert annotation_counts(eligible, [], {})["pending"] == 1

    with pytest.raises(ValueError, match="Choose Relevant"):
        save_human_annotation(tmp_path / "ledger.csv", eligible[0], "maybe", queue_rows=queue, evaluation_rows=audit)
    with pytest.raises(ValueError, match="held-out evaluation"):
        save_human_annotation(tmp_path / "ledger.csv", queue[1], "1", queue_rows=queue, evaluation_rows=audit)
    assert not (tmp_path / "ledger.csv").exists()


def test_uncertain_is_reviewed_but_not_binary_and_conflicts_are_rejected(tmp_path):
    queue = [_article("one")]
    path = tmp_path / "ledger.csv"
    save_human_annotation(path, queue[0], "uncertain", "Not enough context", queue_rows=queue)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    counts = annotation_counts(queue, rows)
    assert counts["reviewed"] == 1
    assert counts["uncertain"] == 1
    assert counts["relevant"] == counts["irrelevant"] == 0
    corrected = save_human_annotation(path, queue[0], "1", "Corrected after reading the full article", queue_rows=queue)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        corrected_rows = list(csv.DictReader(handle))
    assert corrected["action"] == "updated"
    assert len(corrected_rows) == 1
    assert corrected_rows[0]["human_verified_label"] == "1"
    assert corrected_rows[0]["human_review_notes"] == "Corrected after reading the full article"


def test_malformed_existing_ledger_is_preserved(tmp_path):
    queue = [_article("one")]
    path = tmp_path / "ledger.csv"
    path.write_text('article_id,canonical_url,human_verified_label\n"truncated', encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="malformed"):
        save_human_annotation(path, queue[0], "1", queue_rows=queue)
    assert path.read_bytes() == before


def test_correction_keeps_other_article_annotations(tmp_path):
    queue = [_article("one"), _article("two")]
    path = tmp_path / "ledger.csv"
    save_human_annotation(path, queue[0], "0", queue_rows=queue)
    save_human_annotation(path, queue[1], "uncertain", queue_rows=queue)
    save_human_annotation(path, queue[0], "1", "Corrected", queue_rows=queue)
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = {row["article_id"]: row for row in csv.DictReader(handle)}
    assert len(rows) == 2
    assert rows["one"]["human_verified_label"] == "1"
    assert rows["two"]["human_verified_label"] == "uncertain"


def test_update_preserves_unrecognized_ledger_metadata(tmp_path):
    queue = [_article("one")]
    path = tmp_path / "ledger.csv"
    save_human_annotation(path, queue[0], "0", queue_rows=queue)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    rows[0]["project_review_batch"] = "batch-7"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    save_human_annotation(path, queue[0], "1", queue_rows=queue)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        saved = next(csv.DictReader(handle))
    assert saved["human_verified_label"] == "1"
    assert saved["project_review_batch"] == "batch-7"


def test_duplicate_article_and_url_identities_are_refused(tmp_path):
    duplicate_id = [_article("same"), _article("same")]
    with pytest.raises(ValueError, match="unique article_id"):
        build_training_review_corpus(duplicate_id, [])
    duplicate_url = [_article("one"), dict(_article("two"), canonical_url="https://news.test/one/")]
    with pytest.raises(ValueError, match="duplicate canonical URL"):
        build_training_review_corpus(duplicate_url, [])


def test_annotation_writer_refuses_original_queue_and_suggestions(tmp_path, monkeypatch):
    import ml.human_annotation as human_annotation

    article = _article("one")
    real_queue = Path(annotation_queue_path())
    real_suggestions = Path(suggestion_queue_path())
    real_queue_before = real_queue.read_bytes() if real_queue.exists() else None
    real_suggestions_before = real_suggestions.read_bytes() if real_suggestions.exists() else None

    for protected_path in (str(real_queue), str(real_suggestions)):
        with pytest.raises(ValueError, match="Refusing to overwrite"):
            save_human_annotation(protected_path, article, "1", queue_rows=[article])

    if real_queue_before is not None:
        assert real_queue.read_bytes() == real_queue_before
    else:
        assert not real_queue.exists()
    if real_suggestions_before is not None:
        assert real_suggestions.read_bytes() == real_suggestions_before
    else:
        assert not real_suggestions.exists()

    temp_queue = tmp_path / "annotation_queue.csv"
    temp_suggestions = tmp_path / "annotation_queue_with_suggestions.csv"
    temp_queue.write_text("original queue\n", encoding="utf-8")
    temp_suggestions.write_text("original suggestions\n", encoding="utf-8")
    monkeypatch.setattr(human_annotation, "annotation_queue_path", lambda: str(temp_queue))
    monkeypatch.setattr(human_annotation, "suggestion_queue_path", lambda: str(temp_suggestions))

    for protected_path in (str(temp_queue), str(temp_suggestions)):
        with pytest.raises(ValueError, match="Refusing to overwrite"):
            save_human_annotation(protected_path, article, "1", queue_rows=[article])

    assert temp_queue.read_text(encoding="utf-8") == "original queue\n"
    assert temp_suggestions.read_text(encoding="utf-8") == "original suggestions\n"
