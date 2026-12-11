"""Collection runs and sources."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "002"
down_revision = "001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collection_runs",
        sa.Column("run_id", sa.Text(), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.Text(), nullable=False, server_default="running"),
        sa.Column("trigger", sa.Text(), server_default="manual"),
        sa.Column("feeds_configured", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("feeds_successful", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("feeds_failed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("articles_discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("articles_new", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicates_removed", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("errors", pg.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('running', 'success', 'partial', 'failed')", name="ck_collection_runs_status"),
        sa.CheckConstraint("\"trigger\" IN ('manual', 'scheduled')", name="ck_collection_runs_trigger"),
        sa.CheckConstraint("feeds_configured >= 0", name="ck_collection_runs_feeds_configured"),
        sa.CheckConstraint("feeds_successful >= 0", name="ck_collection_runs_feeds_successful"),
        sa.CheckConstraint("feeds_failed >= 0", name="ck_collection_runs_feeds_failed"),
        sa.CheckConstraint("articles_discovered >= 0", name="ck_collection_runs_articles_discovered"),
        sa.CheckConstraint("articles_new >= 0", name="ck_collection_runs_articles_new"),
        sa.CheckConstraint("duplicates_removed >= 0", name="ck_collection_runs_duplicates_removed"),
        sa.CheckConstraint("finished_at IS NULL OR finished_at >= started_at", name="ck_collection_runs_finished_at"),
    )
    op.create_index("ix_collection_runs_started_at", "collection_runs", [sa.text("started_at DESC")])
    op.create_index("ix_collection_runs_status", "collection_runs", ["status"])

    op.create_table(
        "collection_run_sources",
        sa.Column("run_source_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("run_id", sa.Text(), sa.ForeignKey("collection_runs.run_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("feed_id", sa.Text(), sa.ForeignKey("source_feeds.feed_id", ondelete="RESTRICT")),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("http_status", sa.SmallInteger()),
        sa.Column("articles_seen", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("articles_accepted", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("new_articles", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
        sa.Column("duration_ms", sa.Integer()),
        sa.UniqueConstraint("run_id", "feed_id"),
        sa.CheckConstraint("status IN ('ok', 'empty_feed', 'partial_parse', 'parse_error', 'request_error', 'no_payload', 'timeout')", name="ck_collection_run_sources_status"),
        sa.CheckConstraint("articles_seen >= 0", name="ck_collection_run_sources_articles_seen"),
        sa.CheckConstraint("articles_accepted >= 0", name="ck_collection_run_sources_articles_accepted"),
        sa.CheckConstraint("new_articles >= 0", name="ck_collection_run_sources_new_articles"),
        sa.CheckConstraint("duration_ms >= 0", name="ck_collection_run_sources_duration_ms"),
        sa.CheckConstraint("articles_accepted <= articles_seen", name="ck_collection_run_sources_articles_accepted_le_seen"),
    )
    op.create_index("ix_collection_run_sources_run_id", "collection_run_sources", ["run_id"])
    op.create_index("ix_collection_run_sources_feed_id", "collection_run_sources", ["feed_id"])
    op.create_index("ix_collection_run_sources_status", "collection_run_sources", ["status"])


def downgrade() -> None:
    op.drop_table("collection_run_sources")
    op.drop_table("collection_runs")
