"""AI suggestions and append-only human annotation events."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "005"
down_revision = "004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_suggestions",
        sa.Column("suggestion_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("article_id", sa.Text(), sa.ForeignKey("news_articles.article_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("suggested_label", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric()),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text()),
        sa.Column("rationale", sa.Text()),
        sa.Column("raw_response", pg.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("suggested_label IN ('1', '0', 'uncertain')", name="ck_ai_suggestions_label"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_ai_suggestions_confidence"),
        sa.CheckConstraint(
            "jsonb_typeof(raw_response) = 'object' AND "
            "raw_response <@ jsonb_build_object('label', suggested_label, 'confidence', confidence)",
            name="ck_ai_suggestions_sanitized_response",
        ),
    )
    op.create_index("ix_ai_suggestions_article_created_at", "ai_suggestions", ["article_id", "created_at"])

    op.create_table(
        "human_annotations",
        sa.Column("annotation_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("article_id", sa.Text(), sa.ForeignKey("news_articles.article_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("annotation_role", sa.Text(), nullable=False),
        sa.Column("annotator_id", sa.Text(), nullable=False),
        sa.Column("annotation_notes", sa.Text()),
        sa.Column("annotation_guideline_version", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("article_id", "annotation_id", name="uq_human_annotations_article_annotation"),
        sa.CheckConstraint("label IN ('1', '0', 'uncertain')", name="ck_human_annotations_label"),
        sa.CheckConstraint(
            "annotation_role IN ('HUMAN_TRAINING', 'HUMAN_VERIFIED_HELD_OUT')",
            name="ck_human_annotations_role",
        ),
    )
    op.create_index("ix_human_annotations_annotator_created_at", "human_annotations", ["annotator_id", "created_at"])

    op.create_table(
        "current_human_labels",
        sa.Column("article_id", sa.Text(), sa.ForeignKey("news_articles.article_id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("annotation_id", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(
            ["article_id", "annotation_id"],
            ["human_annotations.article_id", "human_annotations.annotation_id"],
            name="fk_current_human_labels_annotation",
            ondelete="RESTRICT",
            deferrable=False,
        ),
    )
    # sa.DDL keeps the procedural body opaque to SQLAlchemy's text bind parser.
    op.execute(sa.DDL("""
        CREATE FUNCTION reject_human_annotation_mutation()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'human_annotations is append-only';
        END;
        $$
    """))
    op.execute("""
        CREATE TRIGGER trg_human_annotations_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON human_annotations
        FOR EACH STATEMENT EXECUTE FUNCTION reject_human_annotation_mutation()
    """)


def downgrade() -> None:
    op.drop_table("current_human_labels")
    op.execute("DROP TRIGGER trg_human_annotations_immutable ON human_annotations")
    op.execute("DROP FUNCTION reject_human_annotation_mutation()")
    op.drop_table("human_annotations")
    op.drop_table("ai_suggestions")
