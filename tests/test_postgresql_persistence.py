"""Offline repository, importer, and root pipeline contracts."""

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import traceback
from unittest.mock import AsyncMock, Mock

import pytest
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import SQLAlchemyError

from db import import_datasets, pipeline_storage, repository
from db.dataset_records import DATASETS, Source, prepare_dataset


SOURCE = Source("Fixture Feed", "https://example.invalid/rss", "example.invalid", "tech_media", "rss")


def news(url="https://example.invalid/story", title="Headline"):
    return {
        "recordType": "NEWS", "schemaVersion": "1.0",
        "source": {"name": SOURCE.name, "url": url},
        "content": {"title": title, "text": "Summary"},
        "collectedAt": "2026-12-09T10:00:00Z",
    }


def test_validation_deduplication_and_sanitization(monkeypatch):
    monkeypatch.setenv("FIXTURE_API_KEY", "fixture-credential")
    first = news("https://user:password@example.invalid/story?token=hidden", "fixture-credential")
    first["content"]["access_token"] = "hidden"
    first["content"]["detail"] = "Bearer some-token"
    duplicate = news("https://example.invalid/story#fragment")
    records, report = prepare_dataset([first, duplicate, news(title=""), {"invalid": True}], "NEWS", {
        SOURCE.name: SOURCE,
    })
    assert (report["ready"], report["duplicates"], report["rejected"]) == (1, 1, 2)
    assert [issue["row"] for issue in report["issues"]] == [2, 3, 4]
    assert records[0].row["canonical_url"] == "https://example.invalid/story"
    assert records[0].row["collected_at"].tzinfo is timezone.utc
    rendered = repr(records[0].row)
    for secret in ("password", "fixture-credential", "hidden", "some-token", "access_token"):
        assert secret not in rendered


def test_dry_run_does_not_open_a_session(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(import_datasets, "source_catalog", lambda: {SOURCE.name: SOURCE})
    fail = Mock(side_effect=AssertionError("Unexpected database access"))
    monkeypatch.setattr(import_datasets, "repository_scope", fail)
    for kind, name in DATASETS.items():
        (tmp_path / name).write_text(json.dumps([news()] if kind == "NEWS" else []))
    assert import_datasets.main(["--data-dir", str(tmp_path)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry-run"
    assert report["datasets"]["news.json"]["ready"] == 1
    fail.assert_not_called()


def test_import_reruns_use_same_identities_and_no_historical_attempts(monkeypatch):
    records, _ = prepare_dataset([news()], "NEWS", {})
    repo = Mock()

    @contextmanager
    def scope():
        yield repo

    monkeypatch.setattr(import_datasets, "repository_scope", scope)
    plan = {"NEWS": records}
    for _ in range(2):
        counts = {"news.json": 0}
        import_datasets.execute_import(plan, 5, counts)
        assert counts == {"news.json": 1}
    assert repo.upsert_records.call_args_list[0] == repo.upsert_records.call_args_list[1]
    repo.record_run.assert_not_called()
    repo.record_provenance.assert_not_called()


def test_repository_uses_bound_values_and_database_identity():
    records, _ = prepare_dataset([news(title="A ' quoted story")], "NEWS", {})
    session = Mock()
    key = records[0].row["canonical_url"]
    session.execute.return_value.mappings.return_value.all.return_value = [
        {"article_id": "existing-db-id", "canonical_url": key}
    ]
    repo = repository.CollectionRepository(session)
    assert repo.upsert_records("NEWS", records, {}) == [(records[0], "existing-db-id", False)]
    stmt = session.execute.call_args.args[0].compile(dialect=postgresql.dialect())
    assert "ON CONFLICT (canonical_url) DO UPDATE" in str(stmt)
    assert "A ' quoted story" not in str(stmt)
    assert "A ' quoted story" in stmt.params.values()
    assert "CASE WHEN" in str(stmt)


def test_repository_scope_rolls_back_and_redacts_failure(monkeypatch):
    from db import connection

    session = Mock()
    monkeypatch.setattr(connection, "get_session_factory", lambda: lambda: session)
    with pytest.raises(repository.RepositoryError, match="PostgreSQL transaction failed") as caught:
        with repository.repository_scope():
            raise SQLAlchemyError("postgresql://user:fixture@localhost/db")
    session.rollback.assert_called_once()
    session.close.assert_called_once()
    session.commit.assert_not_called()
    assert "user:fixture" not in "".join(traceback.format_exception(caught.value))


def test_collection_links_only_observed_source_attempts(monkeypatch):
    repo = Mock()
    repo.record_attempt.return_value = 50
    repo.register_sources.return_value = {SOURCE: (SOURCE.publisher_id, SOURCE.feed_id)}
    repo.upsert_records.side_effect = lambda kind, records, sources, **kwargs: [
        (record, record.row["article_id"], True) for record in records
    ]

    @contextmanager
    def scope():
        yield repo

    monkeypatch.setattr(pipeline_storage, "repository_scope", scope)
    monkeypatch.setattr(pipeline_storage, "source_catalog", lambda: {SOURCE.name: SOURCE})
    _, stats = pipeline_storage.persist_collection(
        {"NEWS": [news()]}, [("NEWS", SOURCE.name, {"status": "ok", "seen": 2})],
        datetime.now(timezone.utc),
    )
    assert stats["NEWS"]["ready"] == 1
    row = repo.record_attempt.call_args.args[0]
    assert (row["articles_seen"], row["articles_accepted"], row["new_articles"]) == (2, 1, 1)
    kind, attempt_id, records = repo.record_provenance.call_args.args
    assert (kind, attempt_id) == ("NEWS", 50)
    assert len(list(records)) == 1


@pytest.mark.parametrize("value,expected", [(None, "files"), (" FILES ", "files"), ("postgresql", "postgresql")])
def test_storage_modes(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("PIPELINE_STORAGE_MODE", raising=False)
    else:
        monkeypatch.setenv("PIPELINE_STORAGE_MODE", value)
    assert pipeline_storage.storage_mode() == expected


def test_unknown_storage_mode_is_rejected(monkeypatch):
    monkeypatch.setenv("PIPELINE_STORAGE_MODE", "sqlite")
    with pytest.raises(ValueError, match="PIPELINE_STORAGE_MODE"):
        pipeline_storage.storage_mode()


@pytest.mark.parametrize("mode,fail", [("files", False), ("postgresql", False), ("postgresql", True)])
def test_root_pipeline_storage_order(monkeypatch, mode, fail):
    import main as pipeline

    events = []
    monkeypatch.setenv("PIPELINE_STORAGE_MODE", mode)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/app")
    monkeypatch.setattr(pipeline, "scrape_startups", AsyncMock(return_value=([], "empty_feed")))
    monkeypatch.setattr(pipeline, "scrape_products", AsyncMock(return_value=([], "empty_feed")))
    monkeypatch.setattr(pipeline, "run_paper_pipeline", AsyncMock(return_value=([], None)))
    monkeypatch.setattr(
        pipeline, "run_signal_pipeline", AsyncMock(return_value=([], [], {"news": {"sources": {}}, "jobs": {"sources": {}}}))
    )
    monkeypatch.setattr(pipeline, "save_records", lambda *args: events.append("json"))
    monkeypatch.setattr(pipeline, "save_resolution", lambda *args: events.append("resolver"))
    monkeypatch.setattr(pipeline, "save_signal_outputs", lambda *args: events.append("signals"))
    monkeypatch.setattr(pipeline, "run_csv_export", lambda: events.append("csv"))

    def persist(datasets, attempts, started_at):
        events.append("database")
        assert set(datasets) == {"STARTUP", "PRODUCT", "RESEARCH_PAPER", "NEWS", "JOB"}
        if fail:
            raise repository.RepositoryError("Database failed.")
        return "run-id", {}

    monkeypatch.setattr(pipeline, "persist_collection", persist)
    if fail:
        with pytest.raises(repository.RepositoryError):
            asyncio.run(pipeline.main())
        assert events == ["database"]
    else:
        asyncio.run(pipeline.main())
        if mode == "postgresql":
            assert events.pop(0) == "database"
        assert events == ["json", "json", "signals", "resolver", "csv"]



def test_local_storage_config_uses_only_named_keys_and_respects_process(tmp_path, monkeypatch):
    import os
    from main import load_local_storage_config

    path = tmp_path / ".env"
    path.write_text(
        "PIPELINE_STORAGE_MODE=postgresql\n"
        "DATABASE_URL=postgresql+psycopg://fixture@localhost/fixture\n"
        "UNRELATED_LOCAL_SETTING=ignored\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://override@localhost/override")
    monkeypatch.delenv("PIPELINE_STORAGE_MODE", raising=False)
    monkeypatch.delenv("UNRELATED_LOCAL_SETTING", raising=False)
    load_local_storage_config(path)
    assert os.environ["PIPELINE_STORAGE_MODE"] == "postgresql"
    assert os.environ["DATABASE_URL"] == "postgresql+psycopg://override@localhost/override"
    assert "UNRELATED_LOCAL_SETTING" not in os.environ
