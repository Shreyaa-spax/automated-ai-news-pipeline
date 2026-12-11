"""Publishers and source feeds."""

from alembic import op
import sqlalchemy as sa

revision = "001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "publishers",
        sa.Column("publisher_id", sa.Text(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text(), nullable=False),
        sa.Column("base_url", sa.Text()),
        sa.Column("category", sa.Text(), server_default="tech_media"),
        sa.Column("credibility_score", sa.SmallInteger()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("domain"),
        sa.CheckConstraint("category IN ('tech_media', 'business_media', 'research_org', 'company_newsroom', 'job_board')", name="ck_publishers_category"),
        sa.CheckConstraint("credibility_score BETWEEN 0 AND 100", name="ck_publishers_credibility_score"),
    )
    op.create_index("ix_publishers_lower_name", "publishers", [sa.text("lower(name)")])
    op.create_index("ix_publishers_category", "publishers", ["category"])

    op.create_table(
        "source_feeds",
        sa.Column("feed_id", sa.Text(), primary_key=True),
        sa.Column("publisher_id", sa.Text(), sa.ForeignKey("publishers.publisher_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("feed_url", sa.Text(), nullable=False),
        sa.Column("feed_type", sa.Text(), server_default="rss"),
        sa.Column("topic", sa.Text()),
        sa.Column("ai_focus", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("feed_url"),
        sa.CheckConstraint("feed_type IN ('rss', 'atom', 'api')", name="ck_source_feeds_type"),
    )
    op.create_index("ix_source_feeds_publisher_id", "source_feeds", ["publisher_id"])
    op.create_index("ix_source_feeds_enabled", "source_feeds", ["enabled"], postgresql_where=sa.text("enabled"))


def downgrade() -> None:
    op.drop_table("source_feeds")
    op.drop_table("publishers")
