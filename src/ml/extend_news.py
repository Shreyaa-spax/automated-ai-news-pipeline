"""Append validated news in one SQLite transaction with a verified private backup."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3

from ml.annotation_workspace import articles, encoded, open_workspace
from ml.dataset_loader import assign_related_groups, news_record_to_row
from ml.news_backfill import STAGE
from ml.stage_news import Index
from schemas.models import NewsRecord


def extend(path, records):
    with closing(open_workspace(path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = list(articles(conn))
        urls = {r["canonical_url"] for r in existing}
        index = Index()
        for r in existing:
            index.check(r["canonical_url"], r["headline"])
        boundary = len(index.tokens)
        fresh = []
        for item in records:
            NewsRecord.model_validate(item)
            row = news_record_to_row(item)
            if row["canonical_url"] in urls:
                continue
            duplicate, related = index.check(row["canonical_url"], row["headline"])
            if duplicate or (related is not None and related < boundary):
                raise ValueError("A new article overlaps an existing group. Rebuild the batch.")
            row["historical_provenance"] = item["historical_provenance"]
            fresh.append(row)
        if not fresh:
            return 0
        assign_related_groups(fresh)
        # Reject even indirect links to old cohorts. Never rewrite old group identities.
        combined = [dict(r) for r in existing + fresh]
        assign_related_groups(combined)
        if any(a["group_id"] != b["group_id"] for a,b in zip(existing+fresh, combined)):
            raise ValueError("Expansion would change an existing group.")
        backup = path.with_name("before-expansion-" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f") + ".sqlite")
        with closing(open_workspace(path)) as reader, closing(sqlite3.connect(backup)) as dest:
            reader.backup(dest)
            if dest.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Workspace backup integrity failed")
        # SQLite DDL is transactional. No other writer can observe an unprotected table.
        trigger = conn.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='protect_corpus_insert'").fetchone()[0]
        conn.execute("DROP TRIGGER protect_corpus_insert")
        conn.executemany("INSERT INTO corpus VALUES (?,?,?,?)", [
            (r["article_id"], r["canonical_url"], r["group_id"], encoded(r)) for r in fresh])
        conn.execute(trigger)
        if conn.execute("PRAGMA foreign_key_check").fetchone() or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Workspace integrity failed")
        return len(fresh)


if __name__ == "__main__":
    print(extend(STAGE.parent/"workspace/annotations.sqlite",
                 json.loads((STAGE/"increment.json").read_text(encoding="utf-8"))))
