"""Load candidate and labelled CSVs. Never treat blank/uncertain/heuristic values as training labels."""

from __future__ import annotations

import csv
import hashlib
import os
import re
from typing import Any

from ml.labels import LabelError, is_trainable_label, normalize_label
from ml.preprocess import combine_title_description, normalize_whitespace, text_quality

ANNOTATION_COLUMNS = [
    "article_id",
    "headline",
    "description",
    "article_text",
    "canonical_url",
    "publisher",
    "published_at",
    "event_id",
    "collected_at",
    "text_quality",
    "heuristic_ai_hint",
    "relevance_label",
    "annotation_notes",
]


def canonical_url(url: str | None) -> str:
    value = normalize_whitespace(url).lower()
    value = re.sub(r"[?#].*$", "", value)
    value = value.rstrip("/")
    return value


def group_id_for(headline: str | None, url: str | None, event_id: str | None = None) -> str:
    """Group known events, duplicate URLs, then identical normalized headlines.

    This helper returns the strongest available single-record key. Dataset
    loading also unions rows sharing any event ID, URL, or exact headline key.
    """
    event = normalize_whitespace(event_id)
    if event:
        return f"event:{event.lower()}"
    url_key = canonical_url(url)
    if url_key:
        return f"url:{url_key}"
    title_key = re.sub(r"[^a-z0-9]+", " ", (headline or "").lower()).strip()
    if title_key:
        return f"title:{title_key[:160]}"
    return "unknown"


def assign_related_groups(rows: list[dict[str, Any]]) -> None:
    """Connect rows that share an event ID, canonical URL, or exact headline."""
    parents = list(range(len(rows)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parents[max(root_left, root_right)] = min(root_left, root_right)

    seen: dict[str, int] = {}
    for index, row in enumerate(rows):
        keys = []
        event = normalize_whitespace(row.get("event_id")).lower()
        url = canonical_url(row.get("canonical_url"))
        title = re.sub(r"[^a-z0-9]+", " ", (row.get("headline") or "").lower()).strip()
        if event:
            keys.append(f"event:{event}")
        if url:
            keys.append(f"url:{url}")
        if title:
            keys.append(f"title:{title[:160]}")
        for key in keys:
            if key in seen:
                union(index, seen[key])
            else:
                seen[key] = index

    components: dict[int, list[int]] = {}
    for index in range(len(rows)):
        components.setdefault(find(index), []).append(index)
    for indices in components.values():
        stable_keys = sorted(
            "|".join(
                [
                    canonical_url(rows[i].get("canonical_url")),
                    str(rows[i].get("article_id", "")),
                    re.sub(r"[^a-z0-9]+", " ", (rows[i].get("headline") or "").lower()).strip(),
                ]
            )
            for i in indices
        )
        digest = hashlib.sha256("\n".join(stable_keys).encode("utf-8")).hexdigest()[:16]
        for i in indices:
            rows[i]["group_id"] = f"group:{digest}"


def article_id_for(url: str | None, headline: str | None, publisher: str | None) -> str:
    basis = "|".join(
        [
            canonical_url(url),
            normalize_whitespace(headline).lower(),
            normalize_whitespace(publisher).lower(),
        ]
    )
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]
    return f"nl_{digest}"


def news_record_to_row(record: dict[str, Any], heuristic_hint: str = "") -> dict[str, str]:
    source = record.get("source") or {}
    content = record.get("content") or {}
    headline = content.get("title") or record.get("headline") or ""
    description = content.get("text") or record.get("description") or ""
    article_text = content.get("article_text") or record.get("article_text") or ""
    url = source.get("url") or record.get("canonical_url") or ""
    publisher = source.get("name") or record.get("publisher") or ""
    published_at = content.get("published_date") or record.get("published_at") or ""
    event_id = record.get("event_id") or content.get("event_id") or ""
    collected_at = record.get("collectedAt") or record.get("collected_at") or ""
    return {
        "article_id": article_id_for(url, headline, publisher),
        "headline": normalize_whitespace(headline),
        "description": normalize_whitespace(description),
        "article_text": normalize_whitespace(article_text),
        "canonical_url": canonical_url(url) or normalize_whitespace(url),
        "publisher": normalize_whitespace(publisher),
        "published_at": str(published_at or ""),
        "event_id": str(event_id or ""),
        "collected_at": str(collected_at or ""),
        "text_quality": text_quality(headline, description, article_text),
        "heuristic_ai_hint": heuristic_hint,
        "relevance_label": "",
        "annotation_notes": "",
    }


def write_csv(path: str, rows: list[dict[str, Any]], fieldnames: list[str] | None = None) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fields = fieldnames or ANNOTATION_COLUMNS
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fields})


def read_csv(path: str) -> list[dict[str, str]]:
    if not os.path.exists(path):
        raise FileNotFoundError(path)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_labelled_rows(path: str) -> dict[str, Any]:
    """Split a labelled CSV into trainable, uncertain, blank, and invalid rows."""
    rows = read_csv(path)
    missing = [col for col in ("headline", "description", "relevance_label") if col not in (rows[0].keys() if rows else ANNOTATION_COLUMNS)]
    # Header-only files are valid but have no labelled examples.
    trainable: list[dict[str, Any]] = []
    uncertain: list[dict[str, Any]] = []
    unlabelled: list[dict[str, Any]] = []
    invalid: list[dict[str, Any]] = []
    excluded = []
    cohort_rows = [dict(row) for row in rows]
    assign_related_groups(cohort_rows)
    held_out_groups = {
        row["group_id"] for row in cohort_rows
        if "HUMAN_VERIFIED_HELD_OUT" in (row.get("annotation_role"), row.get("evaluation_role"))
    }
    for row in cohort_rows:
        provenance = row.get("label_provenance")
        if (
            row["group_id"] in held_out_groups
            or row.get("is_deleted", "").strip().lower() in {"true", "1", "yes"}
            or (provenance and provenance != "HUMAN_VERIFIED")
        ):
            excluded.append(row)
            continue
        try:
            label = normalize_label(row.get("relevance_label"))
        except LabelError as exc:
            invalid.append({"row": row, "error": str(exc)})
            continue
        prepared = dict(row)
        prepared["text"] = combine_title_description(
            row.get("headline"),
            row.get("description"),
            row.get("article_text"),
            include_article_text=False,
        )
        prepared["relevance_label_normalized"] = label
        if label is None:
            unlabelled.append(prepared)
        elif label == "uncertain":
            uncertain.append(prepared)
        elif is_trainable_label(label):
            if not prepared["text"]:
                invalid.append(
                    {
                        "row": row,
                        "error": "Empty title and description; cannot train on this record.",
                    }
                )
            else:
                trainable.append(prepared)
    return {
        "path": path,
        "all_rows": rows,
        "trainable": trainable,
        "uncertain": uncertain,
        "unlabelled": unlabelled,
        "invalid": invalid,
        "excluded": excluded,
        "missing_columns": missing,
    }


def dataset_fingerprint(rows: list[dict[str, Any]]) -> str:
    parts = []
    for row in sorted(rows, key=lambda item: str(item.get("article_id") or item.get("canonical_url") or "")):
        parts.append(
            "|".join(
                [
                    str(row.get("article_id", "")),
                    str(row.get("canonical_url", "")),
                    str(row.get("relevance_label_normalized", row.get("relevance_label", ""))),
                ]
            )
        )
    payload = "\n".join(parts).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:16]
