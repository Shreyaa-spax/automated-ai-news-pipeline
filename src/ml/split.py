"""Leakage-aware train/test partitioning."""

from __future__ import annotations

from collections import Counter

from sklearn.model_selection import GroupShuffleSplit

from ml.config import RANDOM_SEED, TEST_SIZE


class SplitError(ValueError):
    pass


def _class_counts(labels: list[int]) -> dict[str, int]:
    counts = Counter(labels)
    return {"relevant": int(counts.get(1, 0)), "irrelevant": int(counts.get(0, 0))}


def grouped_train_test_split(
    texts: list[str],
    labels: list[int],
    groups: list[str],
    test_size: float = TEST_SIZE,
    random_state: int = RANDOM_SEED,
) -> dict:
    if len(texts) != len(labels) or len(texts) != len(groups):
        raise SplitError("texts, labels, and groups must have the same length.")
    if len(set(labels)) < 2:
        raise SplitError(
            "Both Relevant (1) and Irrelevant (0) examples are required before splitting."
        )

    unique_groups = len(set(groups))
    # Search only group-aware partitions. Never fall back to article-level
    # splitting: that would permit duplicate/event coverage to leak.
    splitter = GroupShuffleSplit(
        n_splits=100, test_size=test_size, random_state=random_state
    )
    candidates = []
    for train_idx, test_idx in splitter.split(texts, labels, groups):
        train_labels = [labels[i] for i in train_idx]
        test_labels = [labels[i] for i in test_idx]
        if len(set(train_labels)) == 2 and len(set(test_labels)) == 2:
            size_error = abs((len(test_idx) / len(texts)) - test_size)
            candidates.append((size_error, list(train_idx), list(test_idx)))
    if not candidates:
        raise SplitError(
            "Could not create a group-aware train/test split with both classes "
            "in each partition. Add more human-labelled examples across distinct "
            "articles/events; article-level fallback is disabled to prevent leakage."
        )
    _, train_idx, test_idx = min(candidates, key=lambda item: item[0])
    strategy = "group_shuffle"
    warning = None

    def take(indices):
        return {
            "texts": [texts[i] for i in indices],
            "labels": [labels[i] for i in indices],
            "groups": [groups[i] for i in indices],
            "indices": list(indices),
        }

    train = take(train_idx)
    test = take(test_idx)
    overlap = set(train["groups"]) & set(test["groups"])
    if strategy == "group_shuffle" and overlap:
        raise SplitError(f"Group leakage detected: {sorted(overlap)[:5]}")

    return {
        "train": train,
        "test": test,
        "strategy": strategy,
        "test_size": test_size,
        "random_state": random_state,
        "unique_groups": unique_groups,
        "leaked_groups": sorted(overlap),
        "warning": warning,
        "train_class_counts": _class_counts(train["labels"]),
        "test_class_counts": _class_counts(test["labels"]),
    }
