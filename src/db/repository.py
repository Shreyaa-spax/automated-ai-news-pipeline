"""Bound SQLAlchemy statements for the collection schema."""

from contextlib import contextmanager
from itertools import islice

from sqlalchemy import case, column, func, select, table
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.exc import SQLAlchemyError

from db.connection import session_scope
from db.dataset_records import TABLES


class RepositoryError(RuntimeError):
    """A database failure with no connection URL or data values attached."""


JSON_FIELDS = {"raw_record", "errors", "hyperparameters", "metrics", "class_probabilities"}
PROVENANCE_KEYS = {
    "NEWS": "news_article_id", "STARTUP": "startup_id", "PRODUCT": "product_id",
    "RESEARCH_PAPER": "paper_id", "JOB": "job_id",
}


def batches(items, size=200):
    if size < 1:
        raise ValueError("Batch size must be positive.")
    iterator = iter(items)
    while chunk := list(islice(iterator, size)):
        yield chunk


def columns_for(name, fields):
    return table(name, *(column(key, JSONB(none_as_null=True) if key in JSON_FIELDS else None) for key in fields))


@contextmanager
def repository_scope():
    try:
        with session_scope() as session:
            yield CollectionRepository(session)
    except SQLAlchemyError as exc:
        code = getattr(getattr(exc, "orig", None), "sqlstate", None)
        detail = f" (SQLSTATE {code})" if isinstance(code, str) and len(code) == 5 and code.isalnum() else ""
    else:
        return
    raise RepositoryError(f"PostgreSQL transaction failed{detail}.") from None


class CollectionRepository:
    def __init__(self, session):
        self.session = session

    def _upsert(self, name, rows, identity, primary_key):
        fields = list(rows[0])
        target = columns_for(name, dict.fromkeys([*fields, *identity, primary_key]))
        statement = insert(target).values(rows)
        changes = {}
        for key in fields:
            if key in (*identity, primary_key):
                continue
            incoming = statement.excluded[key]
            if key in {"feed_id", "source_publisher_id"}:
                incoming = func.coalesce(incoming, target.c[key])
            if key == "raw_record" and name == "news_articles":
                history = target.c.raw_record["historical_provenance"]
                incoming = case(
                    (target.c.raw_record.has_key("historical_provenance"),
                     func.jsonb_build_object("historical_provenance", history).op("||")(incoming)),
                    else_=incoming,
                )
            if "collected_at" in fields:
                incoming = case((statement.excluded.collected_at >= target.c.collected_at, incoming),
                                else_=target.c[key])
            changes[key] = incoming
        statement = statement.on_conflict_do_update(
            index_elements=[target.c[key] for key in identity], set_=changes
        ).returning(target.c[primary_key], *(target.c[key] for key in identity if key != primary_key))
        return self.session.execute(statement).mappings().all()

    def register_sources(self, sources):
        publishers = {}
        feeds = {}
        for source in sources:
            publishers.setdefault(source.publisher_domain, {
                "publisher_id": source.publisher_id, "domain": source.publisher_domain,
                "name": source.name, "category": source.category,
            })
        if not publishers:
            return {}
        result = self._upsert("publishers", list(publishers.values()), ("domain",), "publisher_id")
        publisher_ids = {row["domain"]: row["publisher_id"] for row in result}
        for source in sources:
            feeds[source.url] = {
                "feed_id": source.feed_id, "feed_url": source.url,
                "publisher_id": publisher_ids[source.publisher_domain], "feed_type": source.feed_type,
            }
        result = self._upsert("source_feeds", list(feeds.values()), ("feed_url",), "feed_id")
        feed_ids = {row["feed_url"]: row["feed_id"] for row in result}
        return {source: (publisher_ids[source.publisher_domain], feed_ids[source.url]) for source in sources}

    def _insert_new(self, name, rows, identity, primary_key):
        target = columns_for(name, rows[0])
        statement = insert(target).values(rows).on_conflict_do_nothing(
            index_elements=[target.c[identity]]
        ).returning(*(target.c[key] for key in dict.fromkeys((primary_key, identity))))
        return self.session.execute(statement).mappings().all()

    def upsert_records(self, kind, records, sources, *, track_inserts=False):
        name, primary = TABLES[kind]
        grouped = {}
        for record in records:
            row = dict(record.row)
            if record.source:
                publisher, feed = sources[record.source]
                row["feed_id" if kind == "NEWS" else "source_publisher_id"] = feed if kind == "NEWS" else publisher
            grouped.setdefault(record.conflict_key, []).append((record, row))
        persisted = []
        for key, group in grouped.items():
            for chunk in batches(group):
                pending = [row for _, row in chunk]
                inserted = {}
                if track_inserts:
                    inserted = {row[key]: row[primary] for row in self._insert_new(name, pending, key, primary)}
                    pending = [row for row in pending if row[key] not in inserted]
                updated = self._upsert(name, pending, (key,), primary) if pending else []
                ids = inserted | {row[key]: row[primary] for row in updated}
                persisted.extend((record, ids[row[key]], row[key] in inserted) for record, row in chunk)
        return persisted

    def import_initial_reviews(self, events):
        """Initial approved ledger only. Never replace an existing pointer or event."""
        from datetime import datetime
        from sqlalchemy import text

        if not events:
            return 0
        fields = ("article_id", "label", "annotation_role", "annotator_id",
                  "annotation_notes", "annotation_guideline_version", "created_at")
        rows = [{**{k: entry[k] for k in fields},
                 "created_at": datetime.fromisoformat(entry["created_at"])} for entry in events]
        if any(row["created_at"].tzinfo is None or not row["annotator_id"].strip() for row in rows):
            raise ValueError("Review events require an annotator and timezone.")
        self.session.execute(text("SELECT pg_advisory_xact_lock(hashtext('newslens-initial-reviews'))"))
        history = columns_for("human_annotations", ("annotation_id", *fields))
        pointers = columns_for("current_human_labels", ("article_id", "annotation_id"))
        ids = sorted({row["article_id"] for row in rows})
        previous, current = [], {}
        for block in batches(ids):
            previous.extend(self.session.execute(
                select(history).where(history.c.article_id.in_(block))).mappings())
            current.update(dict(self.session.execute(
                select(pointers).where(pointers.c.article_id.in_(block))).all()))
        if previous or current:
            previous.sort(key=lambda row: row["annotation_id"])
            if ([{k: r[k] for k in fields} for r in previous] == rows
                    and {r["article_id"]: r["annotation_id"] for r in previous} == current):
                return 0
            raise ValueError("Existing review history differs. Reconcile manually before synchronization.")
        latest = {}
        for block in batches(rows):
            statement = insert(history).values(block).returning(history.c.article_id, history.c.annotation_id)
            for article_id, annotation_id in self.session.execute(statement):
                latest[article_id] = max(annotation_id, latest.get(article_id, 0))
        if set(latest) != set(ids):
            raise ValueError("Incomplete initial review insertion")
        for block in batches(latest.items()):
            self.session.execute(insert(pointers).values([
                {"article_id": key, "annotation_id": value} for key, value in block]))
        return len(rows)

    def verify_database(self, expected):
        actual = self.session.execute(select(func.current_database())).scalar_one()
        if actual != expected:
            raise RepositoryError("Connected database does not match the approved import target.")

    def record_counts(self):
        statement = select(*(
            select(func.count()).select_from(table(name)).scalar_subquery().label(name)
            for name, _ in TABLES.values()
        ))
        return dict(self.session.execute(statement).mappings().one())

    def record_run(self, row):
        target = columns_for("collection_runs", row)
        self.session.execute(insert(target).values(row))

    def update_new_article_count(self, run_id, count):
        target = columns_for("collection_runs", ("run_id", "articles_new"))
        self.session.execute(target.update().where(target.c.run_id == run_id).values(articles_new=count))

    def record_attempt(self, row):
        target = columns_for("collection_run_sources", [*row, "run_source_id"])
        return self.session.execute(insert(target).values(row).returning(target.c.run_source_id)).scalar_one()

    def record_provenance(self, kind, run_source_id, record_ids):
        key = PROVENANCE_KEYS[kind]
        target = columns_for("collection_run_records", ("run_source_id", key))
        for chunk in batches(dict.fromkeys(record_ids)):
            self.session.execute(insert(target).values([
                {"run_source_id": run_source_id, key: record_id} for record_id in chunk
            ]))
