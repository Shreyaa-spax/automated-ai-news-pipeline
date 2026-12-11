import csv
import json

from ml import report_expansions


def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_audit_consolidates_only_unique_valid_new_rows_and_preserves_labels(tmp_path, monkeypatch):
    root = tmp_path / "data" / "ml"
    expansions = root / "expansions"
    expansions.mkdir(parents=True)
    (root.parent / "news.json").write_text("historical", encoding="utf-8")
    queue = root / "annotation_queue.csv"
    fields = ["article_id", "headline", "description", "article_text", "canonical_url", "publisher", "published_at", "event_id", "collected_at", "text_quality", "heuristic_ai_hint", "relevance_label", "annotation_notes"]
    write_csv(queue, [{"article_id": "old", "headline": "Old", "canonical_url": "https://old.test/a", "publisher": "Old pub", "relevance_label": "1"}], fields)
    batch_fields = fields + ["source_feed_url", "source_feed_category", "expansion_run_id"]
    batch_rows = [
        {"article_id": "new", "headline": "New story", "canonical_url": "https://new.test/a", "publisher": "Publisher", "published_at": "2026-01-02T00:00:00+00:00", "relevance_label": "1", "source_feed_url": "https://feed.test/rss"},
        {"article_id": "dupe", "headline": "Other", "canonical_url": "https://new.test/a/?utm_source=x", "publisher": "Publisher"},
        {"article_id": "bad", "headline": "", "canonical_url": "", "publisher": "Publisher"},
    ]
    write_csv(expansions / "expansion_20260101T000000Z.csv", batch_rows, batch_fields)
    monkeypatch.setattr(report_expansions, "ml_root", lambda: str(root))
    monkeypatch.setattr(report_expansions, "expansions_dir", lambda: str(expansions))
    monkeypatch.setattr(report_expansions, "annotation_queue_path", lambda: str(queue))

    result = report_expansions.audit_and_consolidate()

    assert result["collected_rows"] == 3
    assert result["duplicate_urls_within_batches"] == 2  # includes one missing-URL row
    assert result["newly_added_articles"] == 1
    assert result["malformed_records"] == 1
    assert result["protected_files_unchanged_during_operation"] is True
    with open(result["output_consolidated_csv"], encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["relevance_label"] == "1"  # copied source label is preserved
    assert rows[1]["relevance_label"] == ""
    assert rows[1]["annotation_notes"] == ""
    with open(result["output_report_json"], encoding="utf-8") as handle:
        saved_report = json.load(handle)
    assert saved_report["protected_files_unchanged_during_operation"] is True
