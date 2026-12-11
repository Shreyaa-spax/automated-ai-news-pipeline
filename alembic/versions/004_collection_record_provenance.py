"""Collection record provenance."""

from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "collection_run_records",
        sa.Column("run_record_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("run_source_id", sa.BigInteger(), sa.ForeignKey("collection_run_sources.run_source_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("news_article_id", sa.Text(), sa.ForeignKey("news_articles.article_id", ondelete="RESTRICT")),
        sa.Column("startup_id", sa.Text(), sa.ForeignKey("startups.startup_id", ondelete="RESTRICT")),
        sa.Column("product_id", sa.Text(), sa.ForeignKey("products.product_id", ondelete="RESTRICT")),
        sa.Column("paper_id", sa.Text(), sa.ForeignKey("research_papers.paper_id", ondelete="RESTRICT")),
        sa.Column("job_id", sa.Text(), sa.ForeignKey("jobs.job_id", ondelete="RESTRICT")),
        sa.CheckConstraint("num_nonnulls(news_article_id, startup_id, product_id, paper_id, job_id) = 1", name="ck_collection_run_records_one_domain"),
    )
    op.create_index("ix_collection_run_records_run_source_id", "collection_run_records", ["run_source_id"])
    op.create_index("ix_collection_run_records_news_article_id", "collection_run_records", ["news_article_id"])
    op.create_index("ix_collection_run_records_startup_id", "collection_run_records", ["startup_id"])
    op.create_index("ix_collection_run_records_product_id", "collection_run_records", ["product_id"])
    op.create_index("ix_collection_run_records_paper_id", "collection_run_records", ["paper_id"])
    op.create_index("ix_collection_run_records_job_id", "collection_run_records", ["job_id"])


def downgrade() -> None:
    op.drop_table("collection_run_records")
