"""Core collected records."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "003"
down_revision = "002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "news_articles",
        sa.Column("article_id", sa.Text(), primary_key=True),
        sa.Column("feed_id", sa.Text(), sa.ForeignKey("source_feeds.feed_id", ondelete="RESTRICT")),
        sa.Column("headline", sa.Text(), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("article_text", sa.Text()),
        sa.Column("canonical_url", sa.Text(), nullable=False),
        sa.Column("raw_url", sa.Text()),
        sa.Column("publisher", sa.Text()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("text_quality", sa.Text(), server_default="ok"),
        sa.Column("heuristic_ai_hint", sa.Text()),
        sa.Column("event_id", sa.Text()),
        sa.Column("group_id", sa.Text()),
        sa.Column("content_hash", sa.Text()),
        sa.Column("is_deleted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("record_version", sa.Text(), nullable=False, server_default="1.0"),
        sa.Column("raw_record", pg.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("canonical_url"),
        sa.CheckConstraint("length(btrim(headline)) > 0", name="ck_news_articles_headline"),
        sa.CheckConstraint("text_quality IN ('ok', 'weak', 'empty')", name="ck_news_articles_text_quality"),
    )
    op.create_index("ix_news_articles_published_at", "news_articles", [sa.text("published_at DESC")])
    op.create_index("ix_news_articles_feed_id", "news_articles", ["feed_id"])
    op.create_index("ix_news_articles_group_id", "news_articles", ["group_id"])
    op.create_index("ix_news_articles_event_id", "news_articles", ["event_id"])
    op.create_index("ix_news_articles_content_hash", "news_articles", ["content_hash"])

    op.create_table(
        "startups",
        sa.Column("startup_id", sa.Text(), primary_key=True),
        sa.Column("canonical_name", sa.Text(), nullable=False),
        sa.Column("domain", sa.Text()),
        sa.Column("source_publisher_id", sa.Text(), sa.ForeignKey("publishers.publisher_id", ondelete="RESTRICT")),
        sa.Column("source_url", sa.Text()),
        sa.Column("employee_count", sa.Integer()),
        sa.Column("record_version", sa.Text(), nullable=False, server_default="1.0"),
        sa.Column("raw_record", pg.JSONB(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("domain"),
        sa.CheckConstraint("employee_count >= 0", name="ck_startups_employee_count"),
    )
    op.create_index("ix_startups_lower_canonical_name", "startups", [sa.text("lower(canonical_name)")])
    op.create_index("ix_startups_source_publisher_id", "startups", ["source_publisher_id"])

    op.create_table(
        "products",
        sa.Column("product_id", sa.Text(), primary_key=True),
        sa.Column("product_name", sa.Text(), nullable=False),
        sa.Column("startup_id", sa.Text(), sa.ForeignKey("startups.startup_id", ondelete="SET NULL")),
        sa.Column("startup_name", sa.Text()),
        sa.Column("pricing_model", sa.Text(), server_default="UNKNOWN"),
        sa.Column("source_publisher_id", sa.Text(), sa.ForeignKey("publishers.publisher_id", ondelete="RESTRICT")),
        sa.Column("product_url", sa.Text()),
        sa.Column("record_version", sa.Text(), nullable=False, server_default="1.0"),
        sa.Column("raw_record", pg.JSONB(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("pricing_model IN ('FREE', 'FREEMIUM', 'PAID', 'TRIAL', 'ENTERPRISE', 'UNKNOWN')", name="ck_products_pricing_model"),
    )
    op.create_index("ix_products_startup_id", "products", ["startup_id"])
    op.create_index("ix_products_lower_product_name", "products", [sa.text("lower(product_name)")])
    op.create_index("ix_products_startup_product_name", "products", ["startup_id", "product_name"], unique=True, postgresql_where=sa.text("startup_id IS NOT NULL"))

    op.create_table(
        "research_papers",
        sa.Column("paper_id", sa.Text(), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("authors", pg.ARRAY(sa.Text()), nullable=False, server_default=sa.text("'{}'::text[]")),
        sa.Column("paper_url", sa.Text(), nullable=False),
        sa.Column("github_url", sa.Text()),
        sa.Column("github_stars", sa.Integer()),
        sa.Column("summary", sa.Text()),
        sa.Column("published_date", sa.DateTime(timezone=True)),
        sa.Column("source_publisher_id", sa.Text(), sa.ForeignKey("publishers.publisher_id", ondelete="RESTRICT")),
        sa.Column("record_version", sa.Text(), nullable=False, server_default="1.0"),
        sa.Column("raw_record", pg.JSONB(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("paper_url"),
        sa.CheckConstraint("github_stars >= 0", name="ck_research_papers_github_stars"),
    )
    op.create_index("ix_research_papers_published_date", "research_papers", [sa.text("published_date DESC")])
    op.create_index("ix_research_papers_authors", "research_papers", ["authors"], postgresql_using="gin")

    op.create_table(
        "jobs",
        sa.Column("job_id", sa.Text(), primary_key=True),
        sa.Column("company", sa.Text(), nullable=False),
        sa.Column("posted_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_remote", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("role_family", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text()),
        sa.Column("source_publisher_id", sa.Text(), sa.ForeignKey("publishers.publisher_id", ondelete="RESTRICT")),
        sa.Column("record_version", sa.Text(), nullable=False, server_default="1.0"),
        sa.Column("raw_record", pg.JSONB(), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("source_url"),
    )
    op.create_index("ix_jobs_role_family", "jobs", ["role_family"])
    op.create_index("ix_jobs_is_remote", "jobs", ["is_remote"])
    op.create_index("ix_jobs_posted_date", "jobs", [sa.text("posted_date DESC")])


def downgrade() -> None:
    op.drop_table("jobs")
    op.drop_table("research_papers")
    op.drop_table("products")
    op.drop_table("startups")
    op.drop_table("news_articles")
