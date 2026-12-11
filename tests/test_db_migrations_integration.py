"""Opt-in PostgreSQL integration for the full schema with transaction rollback."""

import json
import os
from decimal import Decimal
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic import command

from test_db_migrations import COLLECTION_TABLES, DOMAIN_TABLES, migration_config


# PostgreSQL 18 distinguishes RESTRICT from missing-parent FK violations.
RESTRICT_VIOLATION = {"23001", "23503"}


def confirmed_test_url(raw, expected_host):
    try:
        url = sa.engine.make_url(raw)
    except (ValueError, sa.exc.ArgumentError):
        raise ValueError("Invalid isolated PostgreSQL URL.") from None
    if url.drivername != "postgresql+psycopg" or not url.database:
        raise ValueError("Tests require an explicit PostgreSQL Psycopg database.")
    if {"host", "hostaddr", "port", "dbname", "database", "service"} & url.query.keys():
        raise ValueError("Query parameters must not override the isolated database endpoint.")
    host = (url.host or "").lower().rstrip(".")
    expected_host = (expected_host or "").lower().rstrip(".")
    if "," in host:
        raise ValueError("Tests require a single database endpoint.")
    if host.endswith(".neon.tech"):
        if not expected_host or host != expected_host or "-pooler" in host.split(".")[0]:
            raise ValueError("Tests require the confirmed direct Neon test endpoint.")
        if any(os.getenv(key) for key in ("PGHOSTADDR", "PGSERVICE")) or any(
            "endpoint" in option.lower() for option in url.normalized_query.get("options", ())
        ):
            raise ValueError("Neon tests cannot use an endpoint-routing override.")
        if url.query.get("sslmode") not in {"require", "verify-ca", "verify-full"}:
            raise ValueError("Neon integration requires TLS.")
    elif expected_host and host != expected_host:
        raise ValueError("The configured host does not match the confirmed test endpoint.")
    return url


@pytest.fixture(scope="module")
def migrated_connection():
    raw = os.getenv("POSTGRES_TEST_DATABASE_URL")
    if not raw or os.getenv("POSTGRES_TEST_DATABASE_AUTHORIZED") != "1":
        pytest.skip("Requires an explicitly authorized isolated POSTGRES_TEST_DATABASE_URL")
    try:
        url = confirmed_test_url(raw, os.getenv("POSTGRES_TEST_EXPECTED_HOST"))
        normal_url = os.getenv("DATABASE_URL")
        if normal_url:
            try:
                normal = sa.engine.make_url(normal_url)
            except (ValueError, sa.exc.ArgumentError):
                raise ValueError("Invalid application database configuration.") from None
            normal_host = (normal.host or "").lower().rstrip(".").replace("-pooler.", ".")
            test_host = (url.host or "").lower().rstrip(".")
            if (normal_host, normal.database) == (test_host, url.database):
                raise ValueError("The integration target matches the application database.")
    except (ValueError, sa.exc.ArgumentError) as exc:
        pytest.fail(str(exc), pytrace=False)

    schema = f"schema_test_{uuid4().hex}"
    engine = sa.create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 15})
    try:
        try:
            connection = engine.connect()
        except sa.exc.SQLAlchemyError:
            pytest.fail("Unable to connect to the confirmed integration endpoint.", pytrace=False)
        with connection, connection.begin() as transaction:
            connection.exec_driver_sql(f"CREATE SCHEMA {schema}")
            connection.exec_driver_sql(f"SET LOCAL search_path TO {schema}")
            config = migration_config()
            config.attributes["connection"] = connection
            command.upgrade(config, "007")
            yield connection, schema
            transaction.rollback()
    finally:
        engine.dispose()


@pytest.fixture
def isolated_connection(migrated_connection):
    connection, _ = migrated_connection
    savepoint = connection.begin_nested()
    try:
        yield connection
    finally:
        savepoint.rollback()


def test_live_schema_has_all_tables_views_and_head(migrated_connection):
    connection, schema = migrated_connection
    assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "007"
    inspector = sa.inspect(connection)
    assert set(inspector.get_table_names(schema=schema)) == COLLECTION_TABLES | {
        table for table, _ in DOMAIN_TABLES.values()
    } | {
        "ai_suggestions", "human_annotations", "current_human_labels", "model_runs",
        "article_predictions", "alembic_version",
    }
    assert set(inspector.get_view_names(schema=schema)) == {
        "v_current_human_labels", "v_training_dataset", "v_human_verified_evaluation",
        "v_article_label_summary", "v_source_collection_performance",
    }


def test_database_enforces_collection_provenance(isolated_connection):
    connection = isolated_connection
    connection.exec_driver_sql("INSERT INTO publishers VALUES ('publisher', 'Publisher', 'example.invalid')")
    connection.exec_driver_sql("INSERT INTO source_feeds VALUES ('feed', 'publisher', 'https://example.invalid')")
    connection.exec_driver_sql("INSERT INTO collection_runs (run_id) VALUES ('run')")
    source_id = connection.exec_driver_sql(
        "INSERT INTO collection_run_sources (run_id, feed_id, status) "
        "VALUES ('run', 'feed', 'ok') RETURNING run_source_id"
    ).scalar_one()
    connection.exec_driver_sql(
        "INSERT INTO news_articles (article_id, headline, canonical_url, raw_record) "
        "VALUES ('article', 'Headline', 'https://example.invalid/article', '{}')"
    )
    connection.exec_driver_sql(
        "INSERT INTO collection_run_records (run_source_id, news_article_id) VALUES (%s, 'article')",
        (source_id,),
    )
    statements = [
        ("23514", "INSERT INTO collection_run_records (run_source_id) VALUES (%s)", (source_id,)),
        ("23514", "INSERT INTO collection_run_records (run_source_id, news_article_id, startup_id) "
         "VALUES (%s, 'article', 'startup')", (source_id,)),
        (RESTRICT_VIOLATION, "DELETE FROM news_articles WHERE article_id = 'article'", ()),
        (RESTRICT_VIOLATION, "DELETE FROM collection_run_sources WHERE run_source_id = %s", (source_id,)),
        (RESTRICT_VIOLATION, "DELETE FROM collection_runs WHERE run_id = 'run'", ()),
        (RESTRICT_VIOLATION, "DELETE FROM source_feeds WHERE feed_id = 'feed'", ()),
    ]
    for states, statement, parameters in statements:
        rejects(connection, states, statement, parameters)


def insert_article(connection, article_id, *, deleted=False):
    connection.exec_driver_sql(
        "INSERT INTO news_articles (article_id, headline, canonical_url, raw_record, is_deleted) "
        "VALUES (%s, %s, %s, '{}', %s)",
        (article_id, article_id, f"https://example.invalid/{article_id}", deleted),
    )


def insert_annotation(connection, article_id, label, role):
    return connection.exec_driver_sql(
        "INSERT INTO human_annotations (article_id, label, annotation_role, annotator_id) "
        "VALUES (%s, %s, %s, 'reviewer') RETURNING annotation_id",
        (article_id, label, role),
    ).scalar_one()


def rejects(connection, sqlstate, statement, parameters=()):
    with pytest.raises(sa.exc.DBAPIError) as caught, connection.begin_nested():
        connection.exec_driver_sql(statement, parameters)
    expected = {sqlstate} if isinstance(sqlstate, str) else sqlstate
    assert caught.value.orig.sqlstate in expected


def test_database_annotation_history_and_ownership(isolated_connection):
    connection = isolated_connection
    insert_article(connection, "a")
    insert_article(connection, "b")
    first = insert_annotation(connection, "a", "0", "HUMAN_TRAINING")
    second = insert_annotation(connection, "a", "1", "HUMAN_TRAINING")
    rejects(connection, "23503", "INSERT INTO current_human_labels VALUES ('b', %s)", (first,))
    connection.exec_driver_sql("INSERT INTO current_human_labels VALUES ('a', %s)", (first,))
    connection.exec_driver_sql("UPDATE current_human_labels SET annotation_id = %s WHERE article_id = 'a'", (second,))
    assert connection.exec_driver_sql("SELECT label FROM v_current_human_labels").scalar_one() == "1"
    assert connection.exec_driver_sql("SELECT count(*) FROM human_annotations").scalar_one() == 2
    for statement in (
        "UPDATE human_annotations SET label = '0' WHERE false",
        "DELETE FROM human_annotations WHERE false",
        "TRUNCATE human_annotations, current_human_labels",
    ):
        rejects(connection, "55000", statement)
    rejects(connection, RESTRICT_VIOLATION, "DELETE FROM news_articles WHERE article_id = 'a'")
    for label, role in [("yes", "HUMAN_TRAINING"), ("1", "AI")]:
        rejects(
            connection, "23514",
            "INSERT INTO human_annotations (article_id, label, annotation_role, annotator_id) "
            "VALUES ('a', %s, %s, 'reviewer')",
            (label, role),
        )


def test_database_models_and_label_views(isolated_connection):
    connection = isolated_connection
    for article, label, role, deleted in (
        ("train", "1", "HUMAN_TRAINING", False),
        ("held", "0", "HUMAN_VERIFIED_HELD_OUT", False),
        ("unsure-train", "uncertain", "HUMAN_TRAINING", False),
        ("unsure-held", "uncertain", "HUMAN_VERIFIED_HELD_OUT", False),
        ("deleted-train", "1", "HUMAN_TRAINING", True),
        ("deleted-held", "0", "HUMAN_VERIFIED_HELD_OUT", True),
    ):
        insert_article(connection, article, deleted=deleted)
        annotation = insert_annotation(connection, article, label, role)
        connection.exec_driver_sql("INSERT INTO current_human_labels VALUES (%s, %s)", (article, annotation))
    insert_article(connection, "ai-only")
    insert_annotation(connection, "train", "0", "HUMAN_TRAINING")
    connection.exec_driver_sql("""
        INSERT INTO ai_suggestions (article_id, suggested_label, confidence, provider, model_name, raw_response)
        VALUES ('train', '1', 0.5, 'provider', 'model', '{"label":"1","confidence":0.5}'),
               ('train', '0', NULL, 'provider', 'model', NULL),
               ('ai-only', '1', NULL, 'provider', 'model', NULL)
    """)
    rejects(connection, "23514", """
        INSERT INTO ai_suggestions (article_id, suggested_label, provider, model_name, raw_response)
        VALUES ('train', '1', 'provider', 'model', '{"api_key":"synthetic"}')
    """)
    rejects(connection, "23514", """
        INSERT INTO ai_suggestions (article_id, suggested_label, confidence, provider, model_name)
        VALUES ('train', '1', 1.001, 'provider', 'model')
    """)
    connection.exec_driver_sql("""
        INSERT INTO model_runs
            (model_run_id, model_name, model_version, dataset_fingerprint, training_sample_count,
             random_seed, hyperparameters)
        VALUES ('run-a', 'model', '1', 'same-data', 2, 42, '{}'),
               ('run-b', 'model', '1', 'same-data', 2, 43, '{"C":2}')
    """)
    rejects(connection, "23514", """
        INSERT INTO model_runs
            (model_run_id, model_name, model_version, dataset_fingerprint, training_sample_count, run_status)
        VALUES ('invalid', 'model', '1', 'same-data', 2, 'unknown')
    """)
    rejects(connection, "23514", """
        INSERT INTO model_runs
            (model_run_id, model_name, model_version, dataset_fingerprint, training_sample_count)
        VALUES ('invalid', 'model', '1', 'same-data', -1)
    """)
    prediction = "INSERT INTO article_predictions (article_id, model_run_id, predicted_label, confidence) "
    connection.exec_driver_sql(prediction + "VALUES ('train', 'run-a', 1, 0.7), ('train', 'run-b', 0, NULL)")
    rejects(connection, "23505", prediction + "VALUES ('train', 'run-a', 0, NULL)")
    rejects(connection, "23502", prediction + "VALUES ('train', NULL, 0, NULL)")
    rejects(connection, "23503", prediction + "VALUES ('ai-only', 'missing', 1, NULL)")
    rejects(connection, "23514", prediction + "VALUES ('ai-only', 'run-a', 2, NULL)")
    rejects(connection, "23514", prediction + "VALUES ('ai-only', 'run-a', 0, -0.001)")
    rejects(connection, RESTRICT_VIOLATION, "DELETE FROM model_runs WHERE model_run_id = 'run-a'")
    insert_article(connection, "prediction-only")
    connection.exec_driver_sql(prediction + "VALUES ('prediction-only', 'run-b', 1, NULL)")
    rejects(connection, RESTRICT_VIOLATION, "DELETE FROM news_articles WHERE article_id = 'prediction-only'")
    assert connection.exec_driver_sql("SELECT article_id, relevance_label FROM v_training_dataset").all() == [
        ("train", "1")
    ]
    assert connection.exec_driver_sql(
        "SELECT article_id, relevance_label FROM v_human_verified_evaluation"
    ).all() == [("held", "0")]
    assert connection.exec_driver_sql(
        "SELECT human_annotation_count, ai_suggestion_count, prediction_count, has_current_annotation "
        "FROM v_article_label_summary WHERE article_id = 'train'"
    ).one() == (2, 2, 2, True)
    assert connection.exec_driver_sql(
        "SELECT article_id FROM v_article_label_summary WHERE article_id IN ('deleted-train', 'deleted-held')"
    ).all() == []


def test_database_source_metrics_do_not_multiply_attempts(isolated_connection):
    connection = isolated_connection
    connection.exec_driver_sql("INSERT INTO publishers VALUES ('p', 'Publisher', 'example.invalid')")
    connection.exec_driver_sql(
        "INSERT INTO source_feeds VALUES ('feed', 'p', 'https://example.invalid/feed'), "
        "('empty', 'p', 'https://example.invalid/empty')"
    )
    connection.exec_driver_sql("INSERT INTO collection_runs (run_id) VALUES ('ok'), ('partial'), ('failed')")
    source_id = connection.exec_driver_sql(
        "INSERT INTO collection_run_sources (run_id, feed_id, status) VALUES ('ok', 'feed', 'ok') "
        "RETURNING run_source_id"
    ).scalar_one()
    connection.exec_driver_sql(
        "INSERT INTO collection_run_sources (run_id, feed_id, status) "
        "VALUES ('failed', 'feed', 'timeout'), ('partial', 'feed', 'partial_parse')"
    )
    for article in ("a", "b"):
        insert_article(connection, article)
        connection.exec_driver_sql(
            "INSERT INTO collection_run_records (run_source_id, news_article_id) VALUES (%s, %s)",
            (source_id, article),
        )
    assert connection.exec_driver_sql(
        "SELECT attempt_count, successful_attempts, partial_attempts, failed_attempts, records_collected, "
        "last_collection_at IS NOT NULL, round(success_rate, 2) "
        "FROM v_source_collection_performance WHERE feed_id = 'feed'"
    ).one() == (3, 1, 1, 1, 2, True, Decimal("0.33"))
    assert connection.exec_driver_sql(
        "SELECT attempt_count, records_collected, last_collection_at, success_rate "
        "FROM v_source_collection_performance WHERE feed_id = 'empty'"
    ).one() == (0, 0, None, None)




def test_repository_rerun_preserves_same_rows_and_links_provenance(isolated_connection):
    from sqlalchemy.orm import Session

    from db.dataset_records import Source, prepare_dataset
    from db.repository import CollectionRepository

    source = Source("Fixture", "https://example.invalid/feed", "example.invalid", "tech_media", "rss")
    news = {
        "recordType": "NEWS", "schemaVersion": "1.0",
        "source": {"name": source.name, "url": "https://example.invalid/story?token=fixture"},
        "content": {"title": "Offline fixture"}, "collectedAt": "2026-01-01T00:00:00Z",
    }
    prepared, stats = prepare_dataset([news], "NEWS", {source.name: source})
    assert stats["rejected"] == 0
    with Session(bind=isolated_connection) as session:
        repo = CollectionRepository(session)
        sources = repo.register_sources([source])
        [(item, article_id, inserted)] = repo.upsert_records("NEWS", prepared, sources, track_inserts=True)
        assert inserted is True
        assert repo.upsert_records("NEWS", prepared, sources, track_inserts=True) == [(item, article_id, False)]
        assert repo.record_counts()["news_articles"] == 1
        repo.record_run({"run_id": "fixture-run"})
        attempt = repo.record_attempt({"run_id": "fixture-run", "feed_id": sources[source][1], "status": "ok"})
        repo.record_provenance("NEWS", attempt, [article_id, article_id])
        assert session.execute(sa.text(
            "SELECT news_article_id FROM collection_run_records"
        )).scalar_one() == article_id
        raw = session.execute(sa.text("SELECT raw_record FROM news_articles")).scalar_one()
        assert raw["source"]["url"] == "https://example.invalid/story"


def test_test_writer_permissions(isolated_connection):
    role = os.getenv("POSTGRES_TEST_WRITER_ROLE")
    connection = isolated_connection
    if not role:
        role = f"schema_writer_{uuid4().hex}"
        try:
            with connection.begin_nested():
                connection.exec_driver_sql(f"CREATE ROLE {role} NOLOGIN")
                connection.exec_driver_sql(f"GRANT {role} TO CURRENT_USER")
        except sa.exc.DBAPIError as exc:
            if exc.orig.sqlstate == "42501":
                pytest.skip("Test account cannot provision a temporary role. Supply a dedicated test writer role.")
            raise
    quoted_role = connection.dialect.identifier_preparer.quote_identifier(role)
    schema = connection.exec_driver_sql("SELECT current_schema()").scalar_one()
    quoted_schema = connection.dialect.identifier_preparer.quote_identifier(schema)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {quoted_schema} TO {quoted_role}")
    connection.exec_driver_sql(f"GRANT SELECT, INSERT ON human_annotations TO {quoted_role}")
    connection.exec_driver_sql(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {quoted_schema} TO {quoted_role}")
    connection.exec_driver_sql(f"SET LOCAL ROLE {quoted_role}")
    assert connection.exec_driver_sql("""
        SELECT has_table_privilege(current_user, 'human_annotations', 'INSERT'),
               has_table_privilege(current_user, 'human_annotations', 'SELECT'),
               has_table_privilege(current_user, 'human_annotations', 'UPDATE'),
               has_table_privilege(current_user, 'human_annotations', 'DELETE'),
               has_table_privilege(current_user, 'human_annotations', 'TRUNCATE'),
               has_schema_privilege(current_user, current_schema(), 'CREATE')
    """).one() == (True, True, False, False, False, False)
    rejects(connection, "42501", "DELETE FROM human_annotations WHERE false")




def test_synthetic_import_batches_and_repository_rollback(isolated_connection, tmp_path, monkeypatch):
    from sqlalchemy.orm import Session

    from db import connection as db_connection
    from db.dataset_records import DATASETS
    from db.import_datasets import execute_import, plan_import
    from db.repository import RepositoryError, repository_scope

    monkeypatch.setattr(
        db_connection, "get_session_factory",
        lambda: lambda: Session(bind=isolated_connection, join_transaction_mode="create_savepoint"),
    )
    records = [
        {
            "recordType": "NEWS", "schemaVersion": "1.0",
            "source": {"name": "TechCrunch AI", "url": f"https://example.invalid/{number}"},
            "content": {"title": f"Synthetic article {number}"},
            "collectedAt": "2026-01-01T00:00:00Z",
        }
        for number in range(2)
    ]
    for kind, filename in DATASETS.items():
        (tmp_path / filename).write_text(json.dumps(records if kind == "NEWS" else []))
    plan, report = plan_import(tmp_path)
    assert report["news.json"]["ready"] == 2
    for _ in range(2):
        committed = dict.fromkeys(DATASETS.values(), 0)
        execute_import(plan, 1, committed)
        assert committed["news.json"] == 2
    assert isolated_connection.exec_driver_sql("SELECT count(*) FROM news_articles").scalar_one() == 2
    assert isolated_connection.exec_driver_sql("SELECT count(*) FROM collection_runs").scalar_one() == 0
    article_id = isolated_connection.exec_driver_sql("SELECT article_id FROM news_articles LIMIT 1").scalar_one()
    with pytest.raises(RepositoryError, match="SQLSTATE 23503"):
        with repository_scope() as repository:
            repository.record_run({"run_id": "rolled-back-run"})
            repository.record_provenance("NEWS", -1, [article_id])
    assert isolated_connection.exec_driver_sql("SELECT count(*) FROM collection_runs").scalar_one() == 0



def test_root_pipeline_provenance_and_file_exports(isolated_connection, tmp_path, monkeypatch):
    import asyncio
    import csv
    from unittest.mock import AsyncMock

    from sqlalchemy.orm import Session

    import main as pipeline
    from db import connection as db_connection

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PIPELINE_STORAGE_MODE", "postgresql")
    # Entry-point configuration validation uses a fixture URL. The checked-out
    # connection below is always the isolated integration-test connection.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost:1/fixture")
    monkeypatch.setattr(
        db_connection, "get_session_factory",
        lambda: lambda: Session(bind=isolated_connection, join_transaction_mode="create_savepoint"),
    )

    async def same_thread(func, *args):
        return func(*args)

    monkeypatch.setattr(pipeline.asyncio, "to_thread", same_thread)

    def record(kind, source, path, content):
        return {
            "recordType": kind,
            "schemaVersion": "1.0",
            "source": {"name": source, "url": f"https://example.invalid/{path}"},
            "content": content,
            "collectedAt": "2026-12-09T00:00:00Z",
        }

    startup = record("STARTUP", "Y Combinator", "startup", {"entityName": "Synthetic Startup"})
    product = record("PRODUCT", "AI Tools List", "product", {"productName": "Synthetic Tool"})
    paper = record(
        "RESEARCH_PAPER", "ArXiv", "paper",
        {"title": "Synthetic Paper", "authors": ["Example"], "paper_url": "https://example.invalid/paper"},
    )
    job = record(
        "JOB", "Arbeitnow", "job",
        {"company": "Example", "date": "2026-12-09T00:00:00Z", "role_family": "Engineering", "is_remote": True},
    )
    article = record("NEWS", "TechCrunch AI", "story", {"title": "Synthetic Headline"})
    report = {
        "news": {"sources": {"TechCrunch AI": {"status": "OK", "fresh": 1}}},
        "jobs": {"sources": {"Arbeitnow": {"status": "OK", "fresh": 1}}},
    }
    monkeypatch.setattr(pipeline, "scrape_startups", AsyncMock(return_value=([startup], "ok")))
    monkeypatch.setattr(pipeline, "scrape_products", AsyncMock(return_value=([product], "ok")))
    monkeypatch.setattr(pipeline, "run_paper_pipeline", AsyncMock(return_value=([paper], "ok")))
    monkeypatch.setattr(pipeline, "run_signal_pipeline", AsyncMock(return_value=([article], [job], report)))

    for _ in range(2):
        asyncio.run(pipeline.main())
    assert isolated_connection.exec_driver_sql(
        "SELECT count(*), sum(articles_new) FROM collection_runs"
    ).one() == (2, 1)
    assert isolated_connection.exec_driver_sql("SELECT count(*) FROM collection_run_sources").scalar_one() == 10
    assert isolated_connection.exec_driver_sql("SELECT count(*) FROM collection_run_records").scalar_one() == 10
    for filename, table in {
        "startups_resolved": "startups",
        "products": "products",
        "research_papers": "research_papers",
        "jobs": "jobs",
        "news": "news_articles",
    }.items():
        assert isolated_connection.exec_driver_sql(f"SELECT count(*) FROM {table}").scalar_one() == 1
        assert len(json.loads((tmp_path / "data" / f"{filename}.json").read_text(encoding="utf-8"))) == 1
        export = "startups" if filename == "startups_resolved" else filename
        with (tmp_path / "data" / f"export_{export}.csv").open(encoding="utf-8-sig", newline="") as file:
            rows = list(csv.DictReader(file))
        assert len(rows) == 1
        assert rows[0]["schemaVersion"] == "1.0"
        assert rows[0]["source.url"].startswith("https://example.invalid/")



def test_versioned_predictions_are_idempotent_and_keep_human_labels(isolated_connection):
    from types import SimpleNamespace

    from sqlalchemy.orm import Session

    from db.repository import CollectionRepository
    from ml.versioned_predictions import persist_predictions

    insert_article(isolated_connection,"prediction-fixture")
    insert_annotation(isolated_connection,"prediction-fixture","0","HUMAN_TRAINING")

    from ml.models import build_pipeline

    pipeline = build_pipeline("linear_svc").fit(["AI example test", "garden sports"], [1, 0])

    manifest={
        "selected_model":"linear_svc","version":"synthetic-v1","training_fingerprint":"synthetic",
        "training_rows":100,"held_out_rows":20,"random_seed":42,"snapshot_fingerprint":"fixture",
        "started_at":"2026-12-09T08:00:00+00:00","completed_at":"2026-12-09T08:01:00+00:00",
    }
    model={"model_run_id":"prediction-test","hyperparameters":{},"development":{},"held_out":{},
           "artifact":"linear_svc.joblib"}
    items=[(SimpleNamespace(row={"headline":"AI example","description":"test"}),"prediction-fixture")]
    with Session(bind=isolated_connection,join_transaction_mode="create_savepoint") as session:
        repo=CollectionRepository(session)
        bundle=(manifest,model,pipeline)
        assert persist_predictions(repo,bundle,items)==1
        assert persist_predictions(repo,bundle,items)==0
        # Force one more lookup after removing an existing ID from the pending set.
        from ml import versioned_predictions as vp
        from unittest.mock import patch
        from db.repository import batches
        with patch.object(vp, "batches", lambda values: batches(values, 1)):
            assert persist_predictions(repo,bundle,items)==0
        session.commit()
    assert isolated_connection.exec_driver_sql(
        "SELECT predicted_label,confidence,class_probabilities FROM article_predictions"
    ).one()==(1,None,None)
    assert isolated_connection.exec_driver_sql("SELECT label FROM human_annotations").scalar_one()=="0"



def test_initial_review_replay_and_conflict(isolated_connection):
    from db.repository import CollectionRepository
    from sqlalchemy.orm import Session

    insert_article(isolated_connection, "fixture-review")
    events = [dict(article_id="fixture-review", label=str(i), annotation_role="HUMAN_TRAINING",
                   annotator_id="fixture", annotation_notes="", annotation_guideline_version="v1",
                   created_at=f"2026-01-01T00:00:0{i}+00:00") for i in range(2)]
    with Session(bind=isolated_connection, join_transaction_mode="create_savepoint") as session:
        repo = CollectionRepository(session)
        assert repo.import_initial_reviews(events) == 2
        assert repo.import_initial_reviews(events) == 0
        with pytest.raises(ValueError, match="differs"):
            repo.import_initial_reviews(events[:1])
        assert session.scalar(sa.text("select label from v_current_human_labels")) == "1"
        assert session.scalar(sa.text("select count(*) from human_annotations")) == 2
