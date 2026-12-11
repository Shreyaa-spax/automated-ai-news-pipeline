from contextlib import closing
import json
import sqlite3
from types import SimpleNamespace

import pytest

from db.dataset_records import prepare_dataset, source_catalog
from db.import_historical_news import plan
from ml import news_backfill as collector
from ml.annotation_workspace import HOLDOUT, annotate, articles, initialize, open_workspace
from ml.extend_news import extend
from ml.review_queue import uncertainty_order
from ml.stage_news import build, normalize, Index

HOST = "the-decoder.com"


def post(i, title="Researchers release a language model for biology"):
    return {"id": i, "link": f"https://{HOST}/article-{i}/?utm_source=test",
            "title": {"rendered": title}, "excerpt": {"rendered": "<p>The study describes new methods.</p>"},
            "date_gmt": "2026-01-01T12:00:00"}


def page(posts):
    return {"host": HOST, "params": {"after":"2025-12-01T00:00:00Z", "before":"2026-02-01T00:00:00Z"},
            "fetched":"2026-02-02T00:00:00+00:00", "posts":posts}


def test_resume_does_not_refetch_completed_pages(tmp_path, monkeypatch):
    seen = []
    def fetch(session, url, params=None, delay=3):
        if params is None:
            return SimpleNamespace(text="User-agent: *\nAllow: /")
        seen.append(params["page"])
        if seen == [1, 2]:
            raise ValueError("interrupted")
        return SimpleNamespace(headers={"X-WP-TotalPages":"2"}, json=lambda:[post(params["page"])])
    monkeypatch.setattr(collector, "fetch", fetch)
    with pytest.raises(ValueError):
        collector.collect(tmp_path, HOST, "2025-12-01", "2026-02-01")
    collector.collect(tmp_path, HOST, "2025-12-01", "2026-02-01")
    assert seen == [1,2,2]


def test_stage_schema_overlap_provenance_and_dry_run(tmp_path):
    (tmp_path/"pages").mkdir()
    collector.save(tmp_path/"inventory.json", [[f"https://{HOST}/article-1", "Prior article"]])
    collector.save(tmp_path/"pages"/"page.json", page([
        post(1, "Previously published results"), post(2), post(3),
        {**post(4), "link":"https://other.invalid/news"},
        {**post(5), "date_gmt":"2027-01-01T12:00:00"}]))
    report = build(tmp_path)
    assert report["new"] == 1
    assert report["issues"] == {"production_url":1,"headline":1,"publisher_or_url":1,"date_range":1}
    repo = SimpleNamespace(session=SimpleNamespace(execute=lambda stmt: SimpleNamespace(scalars=lambda:[])))
    items, stats = plan(tmp_path/"increment.json", repo)
    assert stats["new"] == 1 and stats["mapped_sources"] == 0
    assert items[0].row["raw_record"]["historical_provenance"][0]["post_id"] == 2
    assert items[0].row["feed_id"] is None


def test_expansion_preserves_reserved_rows_and_immutable_history(tmp_path):
    db = tmp_path/"workspace.sqlite"
    original = normalize(post(1), page([]))
    initialize(db, [original])
    with closing(open_workspace(db)) as conn:
        row = next(articles(conn))
        annotate(conn, row["article_id"], "1", HOLDOUT, "fixture", verified=True)
        before = next(articles(conn))
    with pytest.raises(ValueError, match="overlaps"):
        extend(db,[normalize(post(2),page([]))])
    extra = normalize(post(3,"Business spending on cloud infrastructure grows"), page([]))
    assert extend(db, [extra]) == 1
    assert extend(db, [extra]) == 0
    with closing(open_workspace(db)) as conn:
        assert before in list(articles(conn))
        assert conn.execute("SELECT count(*) FROM annotation_events").fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO corpus VALUES ('x','x','x','{}')")


def test_near_duplicate_and_uncertainty_ranking():
    idx = Index()
    title = "Independent research team publishes funding figures across seven regional markets"
    idx.check("https://example.org/a",title)
    assert idx.check("https://example.org/b",title+" today")[0] == "near"
    assert idx.check("https://example.org/a?ref=1","Other")[0] == "url"
    rows = [{"article_id":"a"},{"article_id":"b"}]
    assert uncertainty_order(rows,[{"article_id":"b","relevant_probability":.51}]) == rows[::-1]


def test_archive_identity_survives_false_secret_matches():
    from db.dataset_records import sanitize
    from ml.dataset_loader import news_record_to_row
    item = normalize({**post(9, "Team demonstrates basic tools for visual learning"),
                      "link": "https://the-decoder.com/sk-hynix-reports-chip-demand/"}, page([]))
    prepared, _ = prepare_dataset([item], "NEWS", {})
    assert prepared[0].row["article_id"] == news_record_to_row(item)["article_id"]
    assert prepared[0].row["raw_record"]["source"] == item["source"]
    assert sanitize("Authorization: Basic access", ()) == "[redacted]"
    item["content"]["text"] = "Authorization: Basic YTpi and Bearer exampletoken"
    row = prepare_dataset([item], "NEWS", {})[0][0].row
    assert row["description"] == "[redacted] and [redacted]"
