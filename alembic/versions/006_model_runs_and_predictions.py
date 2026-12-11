"""Model executions and article prediction history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql as pg

revision = "006"
down_revision = "005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_runs",
        sa.Column("model_run_id", sa.Text(), primary_key=True),
        sa.Column("model_name", sa.Text(), nullable=False),
        sa.Column("model_version", sa.Text(), nullable=False),
        sa.Column("dataset_fingerprint", sa.Text(), nullable=False),
        sa.Column("training_sample_count", sa.Integer(), nullable=False),
        sa.Column("evaluation_sample_count", sa.Integer()),
        sa.Column("random_seed", sa.Integer(), nullable=False, server_default="42"),
        sa.Column("hyperparameters", pg.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("metrics", pg.JSONB()),
        sa.Column("artifact_path", sa.Text()),
        sa.Column("run_status", sa.Text(), nullable=False, server_default="running"),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("training_sample_count >= 0", name="ck_model_runs_training_count"),
        sa.CheckConstraint("evaluation_sample_count >= 0", name="ck_model_runs_evaluation_count"),
        sa.CheckConstraint("run_status IN ('running', 'success', 'failed')", name="ck_model_runs_status"),
        sa.CheckConstraint("completed_at >= started_at", name="ck_model_runs_completion"),
        sa.CheckConstraint("jsonb_typeof(hyperparameters) = 'object'", name="ck_model_runs_hyperparameters"),
        sa.CheckConstraint("jsonb_typeof(metrics) = 'object'", name="ck_model_runs_metrics"),
    )
    op.create_index("ix_model_runs_name_started_at", "model_runs", ["model_name", "started_at"])

    op.create_table(
        "article_predictions",
        sa.Column("prediction_id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column("article_id", sa.Text(), sa.ForeignKey("news_articles.article_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("model_run_id", sa.Text(), sa.ForeignKey("model_runs.model_run_id", ondelete="RESTRICT"), nullable=False),
        sa.Column("predicted_label", sa.SmallInteger(), nullable=False),
        sa.Column("confidence", sa.Numeric()),
        sa.Column("class_probabilities", pg.JSONB()),
        sa.Column("predicted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("article_id", "model_run_id", name="uq_article_predictions_article_run"),
        sa.CheckConstraint("predicted_label IN (0, 1)", name="ck_article_predictions_label"),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_article_predictions_confidence"),
        sa.CheckConstraint(
            "jsonb_typeof(class_probabilities) = 'object'", name="ck_article_predictions_probability_object"
        ),
    )
    op.create_index("ix_article_predictions_model_run_id", "article_predictions", ["model_run_id"])


def downgrade() -> None:
    op.drop_table("article_predictions")
    op.drop_table("model_runs")
