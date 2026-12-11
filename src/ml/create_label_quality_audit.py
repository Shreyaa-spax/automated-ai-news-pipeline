"""Create a deterministic human review sample from suggested labels."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections import defaultdict

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.dataset_loader import read_csv, write_csv
from ml.paths import label_quality_audit_path, suggestion_queue_path

REVIEW_INSTRUCTIONS = (
    "Review headline and description independently. Enter 1, 0, or uncertain in "
    "human_verified_label; never copy suggested_relevance_label. Add optional "
    "reasoning in human_review_notes. For a less biased check, hide suggestion "
    "columns until after you choose your label."
)


def _stable_key(row: dict, seed: int) -> str:
    identity = row.get("article_id") or row.get("canonical_url") or row.get("headline", "")
    return hashlib.sha256(f"{seed}:{identity}".encode("utf-8")).hexdigest()


def _sample_label(rows: list[dict], count: int, seed: int) -> list[dict]:
    """Round-robin publisher and confidence strata using stable article IDs."""
    by_publisher: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_publisher[(row.get("publisher") or "Unknown publisher").strip()].append(row)
    for publisher in by_publisher:
        by_publisher[publisher].sort(
            key=lambda row: (
                _stable_key(row, seed),
                row.get("article_id", ""),
            )
        )

    selected: list[dict] = []
    selected_by_publisher: dict[str, int] = defaultdict(int)
    selected_by_confidence: dict[str, int] = defaultdict(int)
    remaining = {key: list(value) for key, value in by_publisher.items()}
    while len(selected) < count and any(remaining.values()):
        available_publishers = [key for key, value in remaining.items() if value]
        publisher = min(
            available_publishers,
            key=lambda key: (selected_by_publisher[key], key.casefold()),
        )
        row = min(
            remaining[publisher],
            key=lambda item: (
                selected_by_confidence[(item.get("suggestion_confidence") or "Unknown").title()],
                _stable_key(item, seed),
            ),
        )
        remaining[publisher].remove(row)
        selected.append(row)
        selected_by_publisher[publisher] += 1
        selected_by_confidence[(row.get("suggestion_confidence") or "Unknown").title()] += 1
    return selected


def create_audit_sample(rows: list[dict], sample_size: int = 60, seed: int = 42) -> list[dict]:
    if sample_size < 1:
        raise ValueError("sample_size must be at least 1")
    ids = [row.get("article_id", "").strip() for row in rows]
    if any(not value for value in ids) or len(set(ids)) != len(ids):
        raise ValueError("Suggestion file must have nonblank, unique article_id values.")
    if any("human_verified_label" in row for row in rows):
        raise ValueError("Suggestion file already contains human_verified_label; inspect before sampling.")

    uncertain_rows = [row for row in rows if row.get("suggested_relevance_label", "").strip() == "uncertain"]
    target_uncertain = min(len(uncertain_rows), max(0, sample_size // 10))
    target_binary = min(sample_size - target_uncertain, len(rows) - target_uncertain)
    relevant = [row for row in rows if row.get("suggested_relevance_label", "").strip() == "1"]
    irrelevant = [row for row in rows if row.get("suggested_relevance_label", "").strip() == "0"]
    target_relevant = min(len(relevant), target_binary // 2)
    target_irrelevant = min(len(irrelevant), target_binary - target_relevant)
    if target_relevant < target_binary // 2:
        target_irrelevant = min(len(irrelevant), target_binary - target_relevant)
    if target_irrelevant < target_binary - target_relevant:
        target_relevant = min(len(relevant), target_binary - target_irrelevant)

    chosen = (
        _sample_label(relevant, target_relevant, seed)
        + _sample_label(irrelevant, target_irrelevant, seed)
        + _sample_label(uncertain_rows, target_uncertain, seed)
    )
    chosen_ids = {row["article_id"] for row in chosen}
    sampled = []
    for source in rows:
        if source.get("article_id") not in chosen_ids:
            continue
        row = dict(source)
        row["human_verified_label"] = ""
        row["human_review_notes"] = ""
        row["audit_review_instructions"] = REVIEW_INSTRUCTIONS
        row["audit_sampling_stratum"] = source.get("suggested_relevance_label", "")
        sampled.append(row)
    return sampled


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", default=suggestion_queue_path())
    parser.add_argument("--output", default=label_quality_audit_path())
    parser.add_argument("--sample-size", type=int, default=60)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if os.path.exists(args.output):
        parser.error(f"refusing to overwrite existing audit file: {args.output}")
    rows = create_audit_sample(read_csv(args.input), args.sample_size, args.seed)
    if not rows:
        parser.error("no rows were selected")
    write_csv(args.output, rows, list(rows[0]))
    print(f"Created {len(rows)} review rows from {args.input}: {args.output}")
    print("human_verified_label is blank in every row; suggested labels remain separate.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
