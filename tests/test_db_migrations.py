"""Offline PostgreSQL DDL checks for the complete schema."""

import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

from db.connection import DatabaseConfigurationError


ROOT = Path(__file__).resolve().parents[1]
DOMAIN_TABLES = {
    "news_article_id": ("news_articles", "article_id"),
    "startup_id": ("startups", "startup_id"),
    "product_id": ("products", "product_id"),
    "paper_id": ("research_papers", "paper_id"),
    "job_id": ("jobs", "job_id"),
}
COLLECTION_TABLES = {
    "publishers",
    "source_feeds",
    "collection_runs",
    "collection_run_sources",
    "collection_run_records",
}


def migration_config(output=None):
    return Config(str(ROOT / "alembic.ini"), output_buffer=output)


def test_schema_revisions_form_a_linear_chain():
    script = ScriptDirectory.from_config(migration_config())
    revisions = list(script.iterate_revisions("007", "base"))
    assert [revision.revision for revision in revisions] == ["007", "006", "005", "004", "003", "002", "001"]
    assert [revision.down_revision for revision in revisions] == ["006", "005", "004", "003", "002", "001", None]
    assert script.get_heads() == ["007"]


@pytest.fixture
def offline_sql(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://offline_user:offline%40secret@localhost:1/offline")

    def forbid_connection(*args, **kwargs):
        pytest.fail("Offline SQL generation attempted a PostgreSQL connection")

    monkeypatch.setattr("db.connection.get_engine", forbid_connection)
    output = io.StringIO()
    command.upgrade(migration_config(output), "head", sql=True)
    return output.getvalue()


def test_core_and_collection_tables(offline_sql):
    ml_tables = {"ai_suggestions", "human_annotations", "current_human_labels", "model_runs", "article_predictions"}
    assert offline_sql.count("CREATE TABLE ") == 16  # Includes Alembic version table.
    for table in COLLECTION_TABLES | ml_tables:
        assert f"CREATE TABLE {table} (" in offline_sql
    for table, _ in DOMAIN_TABLES.values():
        definition = offline_sql.split(f"CREATE TABLE {table} (", 1)[1].split("\n);", 1)[0]
        assert "raw_record JSONB NOT NULL" in definition
    assert "is_deleted BOOLEAN DEFAULT false NOT NULL" in offline_sql
    assert "CREATE INDEX ix_research_papers_authors ON research_papers USING gin (authors)" in offline_sql
    assert "CREATE UNIQUE INDEX ix_products_startup_product_name" in offline_sql
    assert "WHERE startup_id IS NOT NULL" in offline_sql


def test_provenance_has_restrictive_foreign_keys_and_exactly_one_domain(offline_sql):
    for column, (table, target) in DOMAIN_TABLES.items():
        assert f"FOREIGN KEY({column}) REFERENCES {table} ({target}) ON DELETE RESTRICT" in offline_sql
        assert f"ix_collection_run_records_{column}" in offline_sql
    assert "FOREIGN KEY(run_id) REFERENCES collection_runs (run_id) ON DELETE RESTRICT" in offline_sql
    assert "FOREIGN KEY(run_source_id) REFERENCES collection_run_sources (run_source_id) ON DELETE RESTRICT" in offline_sql
    columns = ", ".join(DOMAIN_TABLES)
    assert f"CHECK (num_nonnulls({columns}) = 1)" in offline_sql


def test_offline_output_omits_credentials(offline_sql, capsys):
    captured = capsys.readouterr()
    output = offline_sql + captured.out + captured.err
    assert "offline_user" not in output
    assert "offline%40secret" not in output
    assert "offline@secret" not in output
    assert "postgresql+psycopg://" not in output


def test_bad_url_error_omits_credentials(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://offline_user:offline_secret@localhost:bad")
    with pytest.raises(DatabaseConfigurationError, match="DATABASE_URL") as caught:
        command.upgrade(migration_config(io.StringIO()), "head", sql=True)
    assert "offline_secret" not in str(caught.value)
    assert caught.value.__context__ is None



def test_annotation_ddl(offline_sql):
    assert "UNIQUE (article_id, annotation_id)" in offline_sql
    assert (
        "FOREIGN KEY(article_id, annotation_id) REFERENCES human_annotations "
        "(article_id, annotation_id) ON DELETE RESTRICT NOT DEFERRABLE"
    ) in offline_sql
    assert "BEFORE UPDATE OR DELETE OR TRUNCATE ON human_annotations" in offline_sql
    assert "FOR EACH STATEMENT EXECUTE FUNCTION reject_human_annotation_mutation()" in offline_sql
    assert "label IN ('1', '0', 'uncertain')" in offline_sql
    assert "annotation_role IN ('HUMAN_TRAINING', 'HUMAN_VERIFIED_HELD_OUT')" in offline_sql
    assert "raw_response <@ jsonb_build_object(" in offline_sql


def test_model_execution_and_prediction_ddl(offline_sql):
    model_run = offline_sql.split("CREATE TABLE model_runs (", 1)[1].split("\n);", 1)[0]
    prediction = offline_sql.split("CREATE TABLE article_predictions (", 1)[1].split("\n);", 1)[0]
    assert "UNIQUE" not in model_run
    assert "training_sample_count >= 0" in model_run
    assert "evaluation_sample_count >= 0" in model_run
    assert "model_run_id TEXT NOT NULL" in prediction
    assert "REFERENCES model_runs (model_run_id) ON DELETE RESTRICT" in prediction
    assert "REFERENCES news_articles (article_id) ON DELETE RESTRICT" in prediction
    assert "UNIQUE (article_id, model_run_id)" in prediction
    assert "predicted_label IN (0, 1)" in prediction
    assert offline_sql.count("confidence BETWEEN 0 AND 1") == 2


def test_views_use_current_human_labels_and_aggregate_at_correct_grain(offline_sql):
    assert offline_sql.count("CREATE VIEW ") == 5
    assert "h.article_id = c.article_id AND h.annotation_id = c.annotation_id" in offline_sql
    for view, role in (
        ("v_training_dataset", "HUMAN_TRAINING"),
        ("v_human_verified_evaluation", "HUMAN_VERIFIED_HELD_OUT"),
    ):
        query = offline_sql.split(f"CREATE VIEW {view} AS", 1)[1].split(";", 1)[0]
        assert "JOIN v_current_human_labels" in query
        assert "ai_suggestions" not in query
        assert "WHERE NOT a.is_deleted" in query
        assert "l.label IN ('1', '0')" in query
        assert f"l.annotation_role = '{role}'" in query
    summary = offline_sql.split("CREATE VIEW v_article_label_summary AS", 1)[1].split(";", 1)[0]
    assert "WHERE NOT a.is_deleted" in summary
    assert summary.count("GROUP BY article_id") == 3
    performance = offline_sql.split("CREATE VIEW v_source_collection_performance AS", 1)[1].split(";", 1)[0]
    assert "GROUP BY run_source_id" in performance
    assert "GROUP BY s.feed_id" in performance
    assert "NULLIF(p.attempt_count, 0)" in performance


def test_offline_downgrade_removes_views_before_tables(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://localhost/offline")
    output = io.StringIO()
    command.downgrade(migration_config(output), "007:base", sql=True)
    sql = output.getvalue()
    assert sql.count("DROP VIEW ") == 5
    assert sql.count("DROP TABLE ") == 15
    assert "DELETE FROM alembic_version" in sql
    ordered = [
        "DROP VIEW v_training_dataset",
        "DROP VIEW v_current_human_labels",
        "DROP TABLE article_predictions",
        "DROP TABLE model_runs",
        "DROP TABLE current_human_labels",
        "DROP TRIGGER trg_human_annotations_immutable",
        "DROP FUNCTION reject_human_annotation_mutation",
        "DROP TABLE human_annotations",
        "DROP TABLE news_articles",
        "DROP TABLE source_feeds",
    ]
    positions = [sql.index(statement) for statement in ordered]
    assert positions == sorted(positions)




@pytest.mark.parametrize("variant", ["pooled", "different", "ssl_disabled", "host_override"])
def test_neon_target_guards(variant):
    from test_db_migrations_integration import confirmed_test_url

    host = "ep-fixture.region.aws.neon.tech"
    candidate = "postgresql+psycopg://test@" + host + "/neondb?sslmode=require&channel_binding=require"
    if variant == "pooled":
        candidate = candidate.replace("ep-fixture.", "ep-fixture-pooler.")
    elif variant == "different":
        candidate = candidate.replace("ep-fixture.", "ep-other.")
    elif variant == "ssl_disabled":
        candidate = candidate.replace("sslmode=require", "sslmode=disable")
    else:
        candidate += "&host=unexpected.invalid"
    with pytest.raises(ValueError):
        confirmed_test_url(candidate, host)
