"""Human review helpers for the fixed, held-out audit sample."""

from __future__ import annotations

import csv
import os
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ml.dataset_loader import canonical_url
from ml.labels import normalize_label
from ml.paths import (
    annotation_queue_path,
    human_annotation_ledger_path,
    human_verified_evaluation_path,
    label_quality_audit_path,
    labelled_news_path,
    provisional_training_path,
    suggestion_queue_path,
)

EVALUATION_FIELDS = [
    "article_id", "headline", "description", "canonical_url", "publisher",
    "published_at", "event_id", "human_verified_label", "human_review_notes",
    "evaluation_role", "label_provenance", "reviewed_at",
]
EVALUATION_ROLE = "HUMAN_VERIFIED_HELD_OUT"


def _identity(row: dict[str, Any]) -> tuple[str, str]:
    return (
        str(row.get("article_id") or "").strip(),
        canonical_url(row.get("canonical_url")),
    )


def _read_ledger(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            fields = reader.fieldnames or []
            if (not {"article_id", "canonical_url", "human_verified_label"}.issubset(fields)
                    or None in fields or "" in fields or len(fields) != len(set(fields))):
                raise ValueError("Evaluation ledger has an invalid header; it was left unchanged.")
            rows = list(reader)
            if any(None in row or any(value is None for value in row.values()) for row in rows):
                raise ValueError("Evaluation ledger has malformed rows; it was left unchanged.")
            return rows
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"Evaluation ledger is unreadable or malformed; it was left unchanged ({type(exc).__name__}).") from exc


def _write_ledger(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(EVALUATION_FIELDS)
    fields.extend(key for row in rows for key in row if key not in fields)
    fd, temporary = tempfile.mkstemp(prefix=".evaluation_annotation_", suffix=".csv", dir=str(path.parent))
    os.close(fd)
    try:
        with open(temporary, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({field: row.get(field, "") for field in fields} for row in rows)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def evaluation_counts(
    audit_rows: list[dict[str, Any]], ledger_rows: list[dict[str, Any]]
) -> dict[str, int]:
    """Count decisions over audit membership, with ledger values authoritative."""
    audit_by_id = {}
    audit_by_url = {}
    for row in audit_rows:
        article_id, url = _identity(row)
        if not article_id or article_id in audit_by_id:
            raise ValueError("Held-out audit must have unique, nonblank article IDs.")
        audit_by_id[article_id] = row
        if url:
            if url in audit_by_url:
                raise ValueError("Held-out audit contains duplicate canonical URLs.")
            audit_by_url[url] = row

    ledger_by_id = {}
    ledger_by_url = {}
    for row in ledger_rows:
        if row.get("evaluation_role") != EVALUATION_ROLE or row.get("label_provenance") != "HUMAN_VERIFIED":
            raise ValueError("Evaluation ledger rows must be marked HUMAN_VERIFIED_HELD_OUT with HUMAN_VERIFIED provenance.")
        article_id, url = _identity(row)
        if not article_id or (article_id not in audit_by_id and url not in audit_by_url):
            raise ValueError("Evaluation ledger contains an article outside the held-out audit sample.")
        audit_row = audit_by_id.get(article_id) or audit_by_url.get(url)
        audit_id, audit_url = _identity(audit_row)
        if article_id != audit_id or url != audit_url:
            raise ValueError("Evaluation ledger article identity does not match the audit sample.")
        if article_id in ledger_by_id or (url and url in ledger_by_url):
            raise ValueError("Evaluation ledger contains duplicate article annotations.")
        ledger_by_id[article_id] = row
        if url:
            ledger_by_url[url] = row

    counts = Counter()
    for article_id, audit in audit_by_id.items():
        url = _identity(audit)[1]
        saved = ledger_by_id.get(article_id) or ledger_by_url.get(url)
        raw = (saved or audit).get("human_verified_label", "")
        normalized = normalize_label(raw)
        if normalized is None:
            counts["pending"] += 1
        elif normalized == "uncertain":
            counts["uncertain"] += 1
        elif normalized == 1:
            counts["relevant"] += 1
        else:
            counts["irrelevant"] += 1
    counts["total"] = len(audit_by_id)
    counts["reviewed"] = counts["relevant"] + counts["irrelevant"] + counts["uncertain"]
    return {key: int(counts[key]) for key in ("total", "reviewed", "pending", "relevant", "irrelevant", "uncertain")}


def save_evaluation_annotation(
    path: str | Path,
    article: dict[str, Any],
    label: str,
    note: str = "",
    audit_rows: list[dict[str, Any]] | None = None,
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    """Atomically add or correct a decision for an article in the held-out audit only."""
    if label not in {"1", "0", "uncertain"}:
        raise ValueError("Choose Relevant (1), Irrelevant (0), or Uncertain.")
    audit_rows = audit_rows or []
    article_id, url = _identity(article)
    authoritative = next((row for row in audit_rows if _identity(row)[0] == article_id), None)
    if authoritative is None or not article_id or not url or _identity(authoritative)[1] != url:
        raise ValueError("Only an article in the existing held-out audit sample can be reviewed here.")

    target = Path(path)
    protected = {
        label_quality_audit_path(), annotation_queue_path(), suggestion_queue_path(),
        human_annotation_ledger_path(), provisional_training_path(), labelled_news_path(),
    }
    resolved = os.path.normcase(os.path.abspath(target))
    if resolved != os.path.normcase(os.path.abspath(human_verified_evaluation_path())) and resolved in {
        os.path.normcase(os.path.abspath(item)) for item in protected
    }:
        raise ValueError("Evaluation decisions must be written to the separate human_verified_evaluation.csv ledger.")

    existing = _read_ledger(target)
    counts = evaluation_counts(audit_rows, existing)
    found_index = None
    for index, row in enumerate(existing):
        row_id, row_url = _identity(row)
        if row_id == article_id or row_url == url:
            if row_id != article_id or row_url != url:
                raise ValueError("Evaluation ledger identity collision; no changes were written.")
            found_index = index
            break

    saved = dict(existing[found_index]) if found_index is not None else {}
    for field in EVALUATION_FIELDS:
        if field in authoritative:
            saved[field] = authoritative.get(field, "")
    saved.update({
        "human_verified_label": str(normalize_label(label)),
        "human_review_notes": note.strip(),
        "evaluation_role": EVALUATION_ROLE,
        "label_provenance": "HUMAN_VERIFIED",
        "reviewed_at": reviewed_at or datetime.now(timezone.utc).isoformat(),
    })
    if found_index is None:
        existing.append(saved)
        action = "added"
    else:
        existing[found_index] = saved
        action = "updated"

    # Validate the resulting ledger against the fixed sample before any write.
    evaluation_counts(audit_rows, existing)
    _write_ledger(target, existing)
    return {"action": action, "article_id": article_id, "label": saved["human_verified_label"], "rows": len(existing)}
