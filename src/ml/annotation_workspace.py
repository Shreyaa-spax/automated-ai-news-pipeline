"""Local annotation ledger and immutable evaluation snapshots."""

import argparse
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

from ml.dataset_loader import ANNOTATION_COLUMNS, assign_related_groups, news_record_to_row, write_csv
from ml.historical_news import extract, read_source, write_new_json
from ml.provisional_workflow import MIN_EVALUATION_PER_CLASS

TRAIN = "HUMAN_TRAINING"
HOLDOUT = "HUMAN_VERIFIED_HELD_OUT"
ROLES = (TRAIN, HOLDOUT)
LABELS = ("0", "1", "uncertain")
VERSION = 1

SCHEMA = """
CREATE TABLE corpus (
    article_id TEXT PRIMARY KEY NOT NULL, canonical_url TEXT UNIQUE NOT NULL,
    group_id TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE group_roles (
    group_id TEXT PRIMARY KEY NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('HUMAN_TRAINING', 'HUMAN_VERIFIED_HELD_OUT'))
);
CREATE TABLE annotation_events (
    annotation_id INTEGER PRIMARY KEY,
    article_id TEXT NOT NULL REFERENCES corpus(article_id),
    label TEXT NOT NULL CHECK (label IN ('0', '1', 'uncertain')),
    annotator_id TEXT NOT NULL CHECK (length(trim(annotator_id)) > 0),
    notes TEXT NOT NULL,
    guideline_version TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX annotation_events_article ON annotation_events(article_id, annotation_id DESC);
CREATE TABLE evaluation_snapshots (
    version INTEGER PRIMARY KEY CHECK (version > 0),
    created_at TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE VIEW current_annotations AS
SELECT e.* FROM annotation_events e
JOIN (SELECT article_id, max(annotation_id) AS annotation_id
      FROM annotation_events GROUP BY article_id) current USING (article_id, annotation_id);
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(value):
    return sha256(encoded(value).encode("utf-8")).hexdigest()


def open_workspace(path):
    uri = Path(path).resolve().as_uri() + "?mode=rw"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA recursive_triggers = ON")
    return conn


def initialize(path, records, reserve=()):
    by_url = {}
    for record in records:
        if record.get("is_deleted") is True:
            continue
        row = news_record_to_row(record)
        if not row["canonical_url"] or not row["headline"]:
            raise ValueError("Use validated news records to initialize the workspace.")
        if row["canonical_url"] in by_url:
            raise ValueError("Duplicate canonical URL in workspace corpus.")
        row["historical_provenance"] = record.get("historical_provenance", [])
        by_url[row["canonical_url"]] = row
    rows = list(by_url.values())
    if not rows:
        raise ValueError("The workspace needs at least one article.")
    assign_related_groups(rows)
    holds = set()
    for item in reserve:
        if item.get("evaluation_role") != HOLDOUT or item.get("label_provenance") != "HUMAN_VERIFIED":
            raise ValueError("Held-out reservations require a verified held-out source.")
        enriched = news_record_to_row(extract(item))
        match = by_url.get(enriched["canonical_url"])
        if match is None:
            raise ValueError("A held-out article is absent from the corpus.")
        holds.add(match["group_id"])

    with Path(path).open("xb"):
        pass
    with closing(open_workspace(path)) as conn, conn:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO corpus VALUES (?, ?, ?, ?)",
            [(row["article_id"], row["canonical_url"], row["group_id"], encoded(row)) for row in rows],
        )
        conn.executemany("INSERT INTO group_roles VALUES (?, ?)", [(group, HOLDOUT) for group in sorted(holds)])
        # Protect against mutation through alternate clients as well as the CLI.
        for table in ("corpus", "group_roles", "annotation_events", "evaluation_snapshots"):
            actions = ("UPDATE", "DELETE", "INSERT") if table == "corpus" else ("UPDATE","DELETE")
            for action in actions:
                conn.execute(
                    f"CREATE TRIGGER protect_{table}_{action.lower()} BEFORE {action} ON {table} "
                    "BEGIN SELECT RAISE(ABORT, 'immutable workspace history'); END"
                )
        for table, key in (
            ("group_roles","group_id"), ("annotation_events","annotation_id"),
            ("evaluation_snapshots","version"),
        ):
            conn.execute(
                f"CREATE TRIGGER protect_{table}_replace BEFORE INSERT ON {table} "
                f"WHEN EXISTS (SELECT 1 FROM {table} WHERE {key}=NEW.{key}) "
                "BEGIN SELECT RAISE(ABORT, 'immutable workspace history'); END"
            )


def annotate(conn, article_id, label, role, annotator, *, verified, notes="", guideline_version=""):
    if not verified or label not in LABELS or role not in ROLES or not annotator.strip():
        raise ValueError("An explicit human decision, valid role, and annotator are required.")
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        article = conn.execute("SELECT group_id FROM corpus WHERE article_id=?", (article_id,)).fetchone()
        if not article:
            raise ValueError("Unknown article.")
        group = article["group_id"]
        assigned = conn.execute("SELECT role FROM group_roles WHERE group_id=?", (group,)).fetchone()
        if assigned is None:
            conn.execute("INSERT INTO group_roles VALUES (?, ?)", (group, role))
        elif assigned["role"] != role:
            raise ValueError("This related-article group is permanently assigned to another cohort.")
        clash = conn.execute(
            """SELECT 1 FROM current_annotations e JOIN corpus a USING (article_id)
               WHERE a.group_id=? AND a.article_id<>? AND e.label IN ('0','1') AND e.label<>? LIMIT 1""",
            (group, article_id, label),
        ).fetchone()
        if label in {"0","1"} and clash:
            raise ValueError("Resolve the conflicting binary decision in this duplicate group first.")
        return conn.execute(
            """INSERT INTO annotation_events(article_id,label,annotator_id,notes,guideline_version,created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (article_id,label,annotator.strip(),notes,guideline_version,utc_now()),
        ).lastrowid


def articles(conn):
    for row in conn.execute("""
        SELECT a.payload, g.role, e.annotation_id, e.label, e.annotator_id, e.notes,
               e.guideline_version, e.created_at
        FROM corpus a LEFT JOIN group_roles g USING (group_id)
        LEFT JOIN current_annotations e USING (article_id) ORDER BY a.article_id
    """):
        yield {
            **json.loads(row["payload"]),
            "annotation_role": row["role"],
            "annotation_id": row["annotation_id"],
            "relevance_label": row["label"] or "",
            "label_provenance": "HUMAN_VERIFIED" if row["annotation_id"] is not None else "",
            "annotator_id":row["annotator_id"],
            "annotation_notes":row["notes"] or "",
            "annotation_guideline_version":row["guideline_version"],
            "reviewed_at":row["created_at"],
        }


def progress(conn):
    rows = list(articles(conn))
    return {
        "total":len(rows), "unlabeled":sum(not r["relevance_label"] for r in rows),
        "uncertain":sum(r["relevance_label"]=="uncertain" for r in rows),
        "reserved_held_out":sum(r["annotation_role"]==HOLDOUT for r in rows),
        "training":dict(Counter(r["relevance_label"] for r in rows
                                if r["annotation_role"]==TRAIN and r["relevance_label"] in {"0","1"})),
        "held_out":dict(Counter(r["relevance_label"] for r in rows
                                if r["annotation_role"]==HOLDOUT and r["relevance_label"] in {"0","1"})),
    }


def export_training(conn, path):
    fields = [*ANNOTATION_COLUMNS, "group_id", "annotation_role", "label_provenance"]
    rows = [
        {key:r.get(key) for key in fields}
        for r in articles(conn) if r["annotation_role"]==TRAIN and r["relevance_label"] in {"0","1"}
    ]
    # Check exclusivity before calling the existing CSV writer.
    with Path(path).open("x"):
        pass
    write_csv(str(path), rows, fields)
    return len(rows)


def freeze(conn, *, expected_digest=None):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        payload = [r for r in articles(conn) if r["annotation_role"]==HOLDOUT and r["relevance_label"] in {"0","1"}]
        cohorts = {label:{r["group_id"] for r in payload if r["relevance_label"]==label} for label in ("0","1")}
        if min(map(len,cohorts.values())) < MIN_EVALUATION_PER_CLASS:
            raise ValueError(f"Need at least {MIN_EVALUATION_PER_CLASS} held-out groups per binary class.")
        date = utc_now()
        digest = fingerprint(payload)
        if expected_digest is not None:
            if digest != expected_digest:
                raise ValueError("Held-out decisions changed during readiness checks. Please retry.")
            existing = conn.execute("SELECT version FROM evaluation_snapshots WHERE fingerprint=?",
                                    (digest,)).fetchone()
            if existing:
                return existing["version"]
        version = conn.execute("SELECT coalesce(max(version), 0)+1 FROM evaluation_snapshots").fetchone()[0]
        conn.execute("INSERT INTO evaluation_snapshots VALUES (?, ?, ?, ?)",(version,date,digest,encoded(payload)))
    return version


def snapshot(conn, version):
    row = conn.execute("SELECT * FROM evaluation_snapshots WHERE version=?", (version,)).fetchone()
    if not row:
        raise ValueError("Unknown snapshot version.")
    records = json.loads(row["payload"])
    if fingerprint(records)!=row["fingerprint"]:
        raise ValueError("Snapshot fingerprint verification failed.")
    return {"schema_version":VERSION,"version":version,"created_at":row["created_at"],
            "fingerprint":row["fingerprint"],"records":records}


def queue(conn, path, suggestions=()):
    hints = {s["article_id"]:s.get("suggested_relevance_label") for s in suggestions
             if s.get("article_id") and s.get("suggested_relevance_label") in LABELS}
    rows = list(articles(conn))
    for row in rows:
        if row["article_id"] in hints:
            row["unverified_suggestion"] = hints[row["article_id"]]
    write_new_json(path, rows)


def export_events(conn, path):
    """Export PostgreSQL-shaped events chronologically. Replay is a separate reviewed step."""
    rows = conn.execute("""
        SELECT e.article_id, e.label, g.role AS annotation_role, e.annotator_id,
               e.notes AS annotation_notes, e.guideline_version AS annotation_guideline_version,
               e.created_at
        FROM annotation_events e JOIN corpus c USING (article_id)
        JOIN group_roles g USING (group_id) ORDER BY e.annotation_id
    """)
    write_new_json(path, [dict(row) for row in rows])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init")
    init.add_argument("corpus")
    init.add_argument("--reserve-held-out")
    annotation = commands.add_parser("annotate")
    annotation.add_argument("article_id")
    annotation.add_argument("label", choices=LABELS)
    annotation.add_argument("--role", choices=ROLES, required=True)
    annotation.add_argument("--annotator", required=True)
    annotation.add_argument("--human-verified", action="store_true", required=True)
    annotation.add_argument("--notes", default="")
    annotation.add_argument("--guideline-version", default="")
    for name in ("queue", "export-training", "export-events", "export-snapshot"):
        command = commands.add_parser(name)
        command.add_argument("output", type=Path)
        if name == "queue":
            command.add_argument("--suggestions")
        elif name == "export-snapshot":
            command.add_argument("--version", type=int, required=True)
    commands.add_parser("status")
    commands.add_parser("freeze")
    args = parser.parse_args(argv)
    if args.command=="init":
        initialize(args.workspace,read_source(args.corpus),
                   read_source(args.reserve_held_out) if args.reserve_held_out else ())
        return 0
    with closing(open_workspace(args.workspace)) as conn:
        if args.command=="annotate":
            print(annotate(conn,args.article_id,args.label,args.role,args.annotator,
                           verified=args.human_verified,notes=args.notes,guideline_version=args.guideline_version))
        elif args.command=="status":
            print(json.dumps(progress(conn),indent=2))
        elif args.command=="queue":
            queue(conn,args.output,read_source(args.suggestions) if args.suggestions else ())
        elif args.command=="freeze":
            print(freeze(conn))
        elif args.command=="export-snapshot":
            write_new_json(args.output,snapshot(conn,args.version))
        elif args.command=="export-events":
            export_events(conn,args.output)
        elif args.command=="export-training":
            print(export_training(conn,args.output))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
