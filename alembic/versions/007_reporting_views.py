"""Verified-label datasets and collection reporting views."""

from alembic import op

revision = "007"
down_revision = "006"
branch_labels = None
depends_on = None

# Both populations have exactly the same ML-facing columns.
_DATASET_QUERY = """
    SELECT a.article_id, a.headline, a.description, a.article_text, a.canonical_url,
           p.name AS publisher, a.published_at, a.event_id, a.collected_at,
           a.text_quality, a.heuristic_ai_hint, l.label AS relevance_label,
           l.annotation_notes, f.publisher_id, a.group_id, l.annotation_id
    FROM news_articles a
    JOIN v_current_human_labels l ON l.article_id = a.article_id
    LEFT JOIN source_feeds f ON f.feed_id = a.feed_id
    LEFT JOIN publishers p ON p.publisher_id = f.publisher_id
    WHERE NOT a.is_deleted
      AND l.label IN ('1', '0')
      AND l.annotation_role = '{role}'
"""


def upgrade() -> None:
    op.execute("""
        CREATE VIEW v_current_human_labels AS
        SELECT c.article_id, h.annotation_id, h.label, h.annotation_role,
               h.annotator_id, h.annotation_notes, h.annotation_guideline_version,
               h.created_at, c.updated_at
        FROM current_human_labels c
        JOIN human_annotations h
          ON h.article_id = c.article_id AND h.annotation_id = c.annotation_id
    """)
    op.execute("CREATE VIEW v_training_dataset AS " + _DATASET_QUERY.format(role="HUMAN_TRAINING"))
    op.execute(
        "CREATE VIEW v_human_verified_evaluation AS "
        + _DATASET_QUERY.format(role="HUMAN_VERIFIED_HELD_OUT")
    )
    op.execute("""
        COMMENT ON VIEW v_human_verified_evaluation IS
        'Live convenience view. Reproducible benchmarks require a separate frozen snapshot.'
    """)
    op.execute("""
        CREATE VIEW v_article_label_summary AS
        SELECT a.article_id, l.label AS current_human_label, l.annotation_role,
               COALESCE(h.annotation_count, 0) AS human_annotation_count,
               COALESCE(s.suggestion_count, 0) AS ai_suggestion_count,
               COALESCE(p.prediction_count, 0) AS prediction_count,
               l.annotation_id IS NOT NULL AS has_current_annotation
        FROM news_articles a
        LEFT JOIN v_current_human_labels l ON l.article_id = a.article_id
        LEFT JOIN (
            SELECT article_id, count(*) AS annotation_count FROM human_annotations GROUP BY article_id
        ) h ON h.article_id = a.article_id
        LEFT JOIN (
            SELECT article_id, count(*) AS suggestion_count FROM ai_suggestions GROUP BY article_id
        ) s ON s.article_id = a.article_id
        LEFT JOIN (
            SELECT article_id, count(*) AS prediction_count FROM article_predictions GROUP BY article_id
        ) p ON p.article_id = a.article_id
        WHERE NOT a.is_deleted
    """)
    op.execute("""
        CREATE VIEW v_source_collection_performance AS
        WITH records_by_attempt AS (
            SELECT run_source_id, count(*) AS record_count
            FROM collection_run_records
            GROUP BY run_source_id
        ), performance AS (
            SELECT s.feed_id, count(*) AS attempt_count,
                   count(*) FILTER (WHERE s.status IN ('ok', 'empty_feed')) AS successful_attempts,
                   count(*) FILTER (WHERE s.status = 'partial_parse') AS partial_attempts,
                   count(*) FILTER (
                       WHERE s.status IN ('parse_error', 'request_error', 'no_payload', 'timeout')
                   ) AS failed_attempts,
                   sum(COALESCE(r.record_count, 0))::bigint AS records_collected,
                   max(COALESCE(c.finished_at, c.started_at)) AS last_collection_at
            FROM collection_run_sources s
            JOIN collection_runs c ON c.run_id = s.run_id
            LEFT JOIN records_by_attempt r ON r.run_source_id = s.run_source_id
            GROUP BY s.feed_id
        )
        SELECT f.feed_id, f.feed_url, f.publisher_id,
               COALESCE(p.attempt_count, 0) AS attempt_count,
               COALESCE(p.successful_attempts, 0) AS successful_attempts,
               COALESCE(p.partial_attempts, 0) AS partial_attempts,
               COALESCE(p.failed_attempts, 0) AS failed_attempts,
               COALESCE(p.records_collected, 0) AS records_collected,
               p.last_collection_at,
               p.successful_attempts::numeric / NULLIF(p.attempt_count, 0) AS success_rate
        FROM source_feeds f
        LEFT JOIN performance p ON p.feed_id = f.feed_id
    """)


def downgrade() -> None:
    op.execute("DROP VIEW v_source_collection_performance")
    op.execute("DROP VIEW v_article_label_summary")
    op.execute("DROP VIEW v_human_verified_evaluation")
    op.execute("DROP VIEW v_training_dataset")
    op.execute("DROP VIEW v_current_human_labels")
