"""Create a reproducible, publisher-balanced Excel pilot without editing the queue."""

from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.dataset_loader import ANNOTATION_COLUMNS, canonical_url, read_csv, write_csv
from ml.paths import annotation_queue_path, labelled_news_path


def select_pilot(rows: list[dict], limit: int = 100) -> list[dict]:
    """Select unique rows round-robin across sorted publishers, deterministically."""
    if limit < 1:
        raise ValueError("limit must be at least 1")
    publishers: dict[str, list[dict]] = defaultdict(list)
    seen: set[str] = set()
    for row in rows:
        url = canonical_url(row.get("canonical_url"))
        identity = f"url:{url}" if url else f"id:{row.get('article_id', '').strip()}"
        if identity == "id:" or identity in seen:
            continue
        seen.add(identity)
        publishers[(row.get("publisher") or "Unknown publisher").strip()].append(row)

    for publisher in publishers:
        publishers[publisher].sort(
            key=lambda row: (row.get("published_at", ""), row.get("article_id", ""), row.get("canonical_url", ""))
        )

    selected: list[dict] = []
    publisher_names = sorted(publishers, key=str.casefold)
    offset = 0
    while len(selected) < limit:
        added = False
        for publisher in publisher_names:
            if offset < len(publishers[publisher]):
                row = dict(publishers[publisher][offset])
                # The pilot is for manual annotation; never carry a previous label.
                row["relevance_label"] = ""
                row["annotation_notes"] = ""
                selected.append(row)
                added = True
                if len(selected) == limit:
                    break
        if not added:
            break
        offset += 1
    return selected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=annotation_queue_path())
    parser.add_argument("--output", default=None)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    output = args.output or os.path.join(os.path.dirname(annotation_queue_path()), "annotation_pilot.csv")
    if os.path.abspath(args.input) == os.path.abspath(output):
        parser.error("pilot output must be a separate file from the main queue")
    if os.path.exists(output):
        parser.error(f"output already exists; choose a new --output path to avoid overwriting it: {output}")
    rows = read_csv(args.input)
    if os.path.exists(labelled_news_path()):
        labelled_ids = set()
        for row in read_csv(labelled_news_path()):
            if not (row.get("relevance_label") or "").strip():
                continue
            url = canonical_url(row.get("canonical_url"))
            article_id = (row.get("article_id") or "").strip()
            if url:
                labelled_ids.add(f"url:{url}")
            if article_id:
                labelled_ids.add(f"id:{article_id}")
        rows = [
            row for row in rows
            if f"url:{canonical_url(row.get('canonical_url'))}" not in labelled_ids
            and f"id:{(row.get('article_id') or '').strip()}" not in labelled_ids
        ]
    rows = select_pilot(rows, args.limit)
    write_csv(output, rows, ANNOTATION_COLUMNS)
    publishers = len({row.get("publisher", "") for row in rows})
    print(f"Wrote {len(rows)} blank-label pilot rows from {publishers} publishers to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
