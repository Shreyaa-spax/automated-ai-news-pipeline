"""Persistent, leakage-aware human annotation for the training population."""

from __future__ import annotations

import csv
import os
import tempfile
from csv import Error as CsvError
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ml.dataset_loader import ANNOTATION_COLUMNS, assign_related_groups, canonical_url
from ml.labels import normalize_label
from ml.paths import (
    annotation_queue_path,
    human_verified_evaluation_path,
    label_quality_audit_path,
    labelled_news_path,
    provisional_training_path,
    suggestion_queue_path,
)

LEDGER_COLUMNS = ANNOTATION_COLUMNS + [
    "human_verified_label",
    "human_review_notes",
    "annotation_role",
    "label_provenance",
    "reviewed_at",
    "source_reference",
]
TRAINING_ROLE = "HUMAN_TRAINING"
EVALUATION_ROLE = "HUMAN_VERIFIED_HELD_OUT"


def _keys(row: dict[str, Any]) -> list[str]:
    keys = []
    url = canonical_url(row.get("canonical_url"))
    article_id = str(row.get("article_id") or "").strip()
    if url:
        keys.append(f"url:{url}")
    if article_id:
        keys.append(f"id:{article_id}")
    return keys


def build_training_review_corpus(
    queue_rows: list[dict[str, Any]], evaluation_rows: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return unique queue articles outside every held-out evaluation group.

    The provided evaluation rows should include the complete audit sample and
    any records already imported to the human evaluation ledger.
    """
    candidates = [dict(row) for row in queue_rows]
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for row in candidates:
        article_id = str(row.get("article_id") or "").strip()
        if not article_id or article_id in seen_ids:
            raise ValueError("Candidate queue must have a nonblank, unique article_id for every article.")
        seen_ids.add(article_id)
        url = canonical_url(row.get("canonical_url"))
        if url:
            if url in seen_urls:
                raise ValueError(f"Candidate queue contains a duplicate canonical URL: {url}")
            seen_urls.add(url)

    evals = [dict(row) for row in evaluation_rows]
    combined = candidates + evals
    if not combined:
        return [], []
    assign_related_groups(combined)
    candidate_groups = combined[:len(candidates)]
    evaluation_groups = {
        row["group_id"] for row in combined[len(candidates):]
    }
    protected_ids = {str(row.get("article_id") or "").strip() for row in evals}
    eligible, held_out = [], []
    for row in candidate_groups:
        candidate = dict(row)
        candidate["_annotation_group"] = row["group_id"]
        if row["group_id"] in evaluation_groups or candidate["article_id"] in protected_ids:
            held_out.append(candidate)
        else:
            eligible.append(candidate)
    return eligible, held_out


def round_robin_publishers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Order rows across publishers so early review touches each source."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        buckets.setdefault(str(row.get("publisher") or "Unknown"), []).append(row)
    for publisher in buckets:
        buckets[publisher].sort(
            key=lambda row: (str(row.get("published_at") or ""), str(row.get("article_id") or "")),
            reverse=True,
        )
    ordered = []
    publishers = sorted(buckets)
    while any(buckets.values()):
        for publisher in publishers:
            if buckets[publisher]:
                ordered.append(buckets[publisher].pop(0))
    return ordered


def annotation_counts(
    eligible_rows: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
    existing_labels: dict[str, str] | None = None,
) -> dict[str, int]:
    """Count reviewed/pending and three human-label classes over eligible IDs."""
    existing_labels = existing_labels or {}
    ledger_map = _unique_ledger_index(ledger_rows)
    counts = Counter()
    for row in eligible_rows:
        article_id = str(row.get("article_id") or "").strip()
        saved = ledger_map.get(f"id:{article_id}")
        value = str(saved.get("human_verified_label") if saved else existing_labels.get(article_id, "")).strip()
        try:
            label = normalize_label(value)
        except ValueError:
            counts["invalid"] += 1
            continue
        if label is None:
            counts["pending"] += 1
        elif label == "uncertain":
            counts["uncertain"] += 1
            counts["reviewed"] += 1
        elif label == 1:
            counts["relevant"] += 1
            counts["reviewed"] += 1
        else:
            counts["irrelevant"] += 1
            counts["reviewed"] += 1
    counts["total"] = len(eligible_rows)
    return {key: int(counts[key]) for key in ("total", "reviewed", "pending", "uncertain", "relevant", "irrelevant", "invalid")}


def _unique_ledger_index(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for row in rows:
        keys = _keys(row)
        if not keys:
            raise ValueError("Annotation ledger row has neither article_id nor canonical_url.")
        matching = {id(index[key]) for key in keys if key in index}
        if matching:
            target = next(index[key] for key in keys if key in index)
            if target.get("article_id") != row.get("article_id") or canonical_url(target.get("canonical_url")) != canonical_url(row.get("canonical_url")):
                raise ValueError("Annotation ledger contains conflicting duplicate article IDs or URLs.")
            raise ValueError(f"Annotation ledger contains a duplicate annotation for {keys[0]}.")
        for key in keys:
            index[key] = row
    return index


def _atomic_write(path: str | Path, rows: list[dict[str, Any]]) -> None:
    target = Path(path)
    protected = {
        annotation_queue_path(),
        suggestion_queue_path(),
        label_quality_audit_path(),
        human_verified_evaluation_path(),
        provisional_training_path(),
        labelled_news_path(),
    }
    resolved = os.path.normcase(os.path.abspath(target))
    if resolved in {os.path.normcase(os.path.abspath(item)) for item in protected}:
        raise ValueError("Refusing to overwrite a source, evaluation, or provisional training file with annotations.")
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".human_annotation_", suffix=".csv", dir=str(target.parent))
    os.close(fd)
    try:
        fields = list(LEDGER_COLUMNS)
        fields.extend(key for row in rows for key in row if key not in fields)
        with open(temporary, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows({field: row.get(field, "") for field in fields} for row in rows)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _validate_ledger_target(path: str | Path) -> None:
    protected = {
        annotation_queue_path(), suggestion_queue_path(), label_quality_audit_path(),
        human_verified_evaluation_path(), provisional_training_path(), labelled_news_path(),
    }
    resolved = os.path.normcase(os.path.abspath(path))
    if resolved in {os.path.normcase(os.path.abspath(item)) for item in protected}:
        raise ValueError("Refusing to overwrite a source, evaluation, or provisional training file with annotations.")


def save_human_annotation(
    path: str | Path,
    article: dict[str, Any],
    label: str,
    note: str = "",
    queue_rows: list[dict[str, Any]] | None = None,
    evaluation_rows: list[dict[str, Any]] | None = None,
    legacy_human_label: str = "",
    reviewed_at: str | None = None,
) -> dict[str, Any]:
    """Validate and atomically upsert one training-side human decision.

    The authoritative candidate record is taken from the supplied queue rows;
    suggestion fields never populate or override the human label.
    """
    if label not in {"1", "0", "uncertain"}:
        raise ValueError("Choose Relevant (1), Irrelevant (0), or Uncertain.")
    queue_rows = queue_rows or []
    evaluation_rows = evaluation_rows or []
    eligible, _ = build_training_review_corpus(queue_rows, evaluation_rows)
    article_id = str(article.get("article_id") or "").strip()
    authoritative = next((row for row in eligible if str(row.get("article_id") or "").strip() == article_id), None)
    if not article_id or authoritative is None:
        raise ValueError("This article is not in the training annotation population; held-out evaluation articles cannot be saved here.")
    supplied_url = canonical_url(article.get("canonical_url"))
    source_url = canonical_url(authoritative.get("canonical_url"))
    if supplied_url != source_url:
        raise ValueError("Article URL does not match the candidate queue record.")

    normalized = str(normalize_label(label))
    legacy_label = str(legacy_human_label or "").strip()
    if legacy_label and normalize_label(legacy_label) != normalize_label(normalized):
        raise ValueError("This article already has a different human label in labelled_news.csv; resolve that conflict before saving.")

    target_path = Path(path)
    _validate_ledger_target(target_path)
    existing: list[dict[str, Any]] = []
    if target_path.is_file():
        try:
            with target_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle, strict=True)
                fields = set(reader.fieldnames or [])
                required = {"article_id", "canonical_url", "human_verified_label"}
                if (not required.issubset(fields) or None in fields or "" in fields
                        or len(fields) != len(reader.fieldnames or [])):
                    raise ValueError("Existing annotation ledger has an invalid header; it was left unchanged.")
                existing = list(reader)
                if any(None in row or any(value is None for value in row.values()) for row in existing):
                    raise ValueError("Existing annotation ledger has malformed rows; it was left unchanged.")
        except (OSError, UnicodeError, CsvError) as exc:
            raise ValueError(f"Existing annotation ledger is unreadable or malformed; it was left unchanged ({type(exc).__name__}).") from exc
    index = _unique_ledger_index(existing)
    existing_keys = _keys(authoritative)
    matches = {id(index[key]) for key in existing_keys if key in index}
    if len(matches) > 1:
        raise ValueError("Annotation ledger identity collision; no changes were written.")
    role_rows = existing
    now = reviewed_at or datetime.now(timezone.utc).isoformat()
    if matches:
        old_row = next(row for row in existing if id(row) in matches)
        try:
            old_label = normalize_label(old_row.get("human_verified_label"))
        except ValueError as exc:
            raise ValueError(f"Existing ledger label is invalid: {exc}") from exc
        saved = dict(old_row)
        saved.update({field: authoritative.get(field, "") for field in ANNOTATION_COLUMNS})
        saved.update({
            "human_verified_label": normalized,
            "human_review_notes": note.strip(),
            "annotation_role": TRAINING_ROLE,
            "label_provenance": "HUMAN_VERIFIED",
            "reviewed_at": now,
            "source_reference": str(authoritative.get("source_feed_url") or authoritative.get("source_reference") or authoritative.get("publisher") or "").strip(),
        })
        role_rows = [saved if id(row) in matches else row for row in existing]
        action = "updated"
    else:
        saved = {field: authoritative.get(field, "") for field in ANNOTATION_COLUMNS}
        saved.update({
            "human_verified_label": normalized,
            "human_review_notes": note.strip(),
            "annotation_role": TRAINING_ROLE,
            "label_provenance": "HUMAN_VERIFIED",
            "reviewed_at": now,
            "source_reference": str(authoritative.get("source_feed_url") or authoritative.get("source_reference") or authoritative.get("publisher") or "").strip(),
        })
        role_rows = existing + [saved]
        action = "added"

    # Reject any row from a protected group, even if an older ledger pre-dates this guard.
    all_index_rows = [dict(row) for row in queue_rows] + [dict(row) for row in evaluation_rows]
    assign_related_groups(all_index_rows)
    held_groups = {row["group_id"] for row in all_index_rows[len(queue_rows):]}
    queue_by_id = {str(row.get("article_id") or "").strip(): row for row in all_index_rows[:len(queue_rows)]}
    for row in role_rows:
        source = queue_by_id.get(str(row.get("article_id") or "").strip())
        if source and source["group_id"] in held_groups:
            raise ValueError("The annotation ledger contains an article linked to the held-out evaluation set; no changes were written.")
        if row.get("annotation_role") == EVALUATION_ROLE:
            raise ValueError("Evaluation rows cannot be stored in the training annotation ledger.")

    _atomic_write(target_path, role_rows)
    return {"action": action, "article_id": article_id, "label": normalized, "rows": len(role_rows)}

