import asyncio
import csv

import pytest

from ml import expand_dataset
from ml import collect_candidates


def row(url, headline, publisher="Example"):
    return {"canonical_url": url, "headline": headline, "description": "desc", "publisher": publisher,
            "published_at": "", "relevance_label": "", "annotation_notes": ""}


def test_deduplicates_normalized_url_and_near_duplicate_title():
    baseline = [row("https://example.com/story/?utm_source=x", "A major new AI discovery announced")]
    candidates = [row("https://example.com/story#section", "Different story"),
                  row("https://example.org/other", "A major new AI discovery announced today")]
    kept, counts = expand_dataset.deduplicate_rows(candidates, baseline)
    assert kept == []
    assert counts["duplicate_url"] == 1
    assert counts["near_duplicate_headline"] == 1
    assert counts["by_source"]["Example"]["duplicate_url"] == 1


def test_missing_fields_are_kept_and_reported(monkeypatch, tmp_path):
    record = {"source": {"name": "Feed", "url": "https://example.org/a", "feed_url": "https://feed.test/rss"},
              "content": {"title": "Headline", "text": "", "published_date": ""}, "collectedAt": "now"}
    async def fake_fetch(*args, **kwargs):
        return [record], [{"source": "Feed", "url": "https://feed.test/rss", "status": "ok", "raw_entries": 1, "rejected_by_parser": 0}]
    monkeypatch.setattr(expand_dataset, "fetch_feeds", fake_fetch)
    monkeypatch.setattr(expand_dataset, "existing_rows", lambda: [])
    result = asyncio.run(expand_dataset.run_expansion(2, 2, [{"name": "Feed", "url": "https://feed.test/rss"}], 1, None, True))
    assert result["unique_added"] == 1
    assert result["missing_description"] == 1
    assert result["missing_publication_date"] == 1


def test_source_failure_is_reported_without_abort(monkeypatch):
    async def fake_fetch(*args, **kwargs):
        return [], [{"source": "broken", "status": "request_error", "raw_entries": 0, "error": "timeout"}]
    monkeypatch.setattr(expand_dataset, "fetch_feeds", fake_fetch)
    monkeypatch.setattr(expand_dataset, "existing_rows", lambda: [])
    report = asyncio.run(expand_dataset.run_expansion(2, 1, [{"name": "broken", "url": "https://x"}], 1, None, True))
    assert report["unique_added"] == 0
    assert report["source_status"][0]["status"] == "request_error"


def test_safe_output_never_overwrites_and_keeps_labels_blank(tmp_path, monkeypatch):
    expdir = tmp_path / "data" / "ml" / "expansions"
    expdir.mkdir(parents=True)
    monkeypatch.setattr(expand_dataset, "expansions_dir", lambda: str(expdir))
    monkeypatch.setattr(expand_dataset, "ml_root", lambda: str(expdir.parent))
    outfile = expdir / "expansion_test.csv"
    expand_dataset.safe_write_csv(str(outfile), [row("https://example.org", "Headline")])
    with outfile.open(encoding="utf-8-sig", newline="") as f:
        saved = next(csv.DictReader(f))
    assert saved["relevance_label"] == ""
    assert saved["annotation_notes"] == ""
    with pytest.raises(FileExistsError):
        expand_dataset.safe_write_csv(str(outfile), [])
    protected = tmp_path / "data" / "ml" / "annotation_queue.csv"
    with pytest.raises(ValueError):
        expand_dataset.safe_write_csv(str(protected), [])


def test_configured_feed_requires_permission_and_unique_url(tmp_path):
    config = tmp_path / "feeds.json"
    config.write_text('{"sources":[{"name":"F","url":"https://feed.test/rss"}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="permitted"):
        expand_dataset.load_config(str(config))
    config.write_text('{"sources":[{"name":"F","url":"https://feed.test/rss","permitted":true}]}', encoding="utf-8")
    assert len(expand_dataset.load_config(str(config))["sources"]) == 1


def test_guardian_feed_needs_documented_written_permission(tmp_path):
    config = tmp_path / "feeds.json"
    config.write_text('{"sources":[{"name":"Guardian AI","url":"https://www.theguardian.com/technology/rss","permitted":true}]}', encoding="utf-8")
    with pytest.raises(ValueError, match="written permission"):
        expand_dataset.load_config(str(config))


def test_configured_sources_exclude_restricted_and_reject_existing_feed_duplicates():
    sources = expand_dataset.configured_sources(expand_dataset.load_config("config/ml_expansion_sources.json"))
    names = {source["name"] for source in sources}
    urls = [source["url"].rstrip("/").casefold() for source in sources]
    assert "The Guardian World" not in names
    assert "MIT News Artificial Intelligence" in names
    assert len(urls) == len(set(urls))
    duplicate = {"sources": [{"name": "Duplicate TechCrunch", "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "permitted": True}]}
    with pytest.raises(ValueError, match="Duplicate expansion feed"):
        expand_dataset.configured_sources(duplicate)


def test_fetch_feed_timeout_is_reported_per_source(monkeypatch):
    async def timeout(*args, **kwargs):
        raise asyncio.TimeoutError("feed timed out")
    monkeypatch.setattr(collect_candidates, "fetch", timeout)
    records, statuses = asyncio.run(collect_candidates.fetch_feeds(
        [{"name": "slow", "url": "https://slow.test/rss"}],
        require_fresh=False, lookback_days=None, timeout_seconds=.01, require_article_url=True,
    ))
    assert records == []
    assert statuses[0]["status"] == "request_error"
    assert "TimeoutError" in statuses[0]["error"]
