"""Prioritize independent articles for blind and assisted human review."""

from collections import defaultdict, deque
from datetime import datetime
import sqlite3

from ml.annotation_workspace import HOLDOUT, TRAIN


def review_order(rows):
    def quality(row):
        return len((row.get("description") or "").split()) >= 8

    def period(row):
        try:
            return datetime.fromisoformat(row.get("published_at") or "").strftime("%Y-%m")
        except ValueError:
            return "unknown"

    groups = set()
    deferred = []
    buckets = defaultdict(deque)
    ordered = sorted(rows, key=lambda item: (not quality(item), item["canonical_url"]))
    for row in ordered:
        if row["group_id"] in groups:
            deferred.append(row)
            continue
        groups.add(row["group_id"])
        buckets[(not quality(row), period(row), row.get("publisher") or "unknown")].append(row)
    keys = sorted(buckets)
    result = []
    while keys:
        next_keys = []
        for key in keys:
            result.append(buckets[key].popleft())
            if buckets[key]:
                next_keys.append(key)
        keys = next_keys
    return result + deferred


def reserve_groups(conn: sqlite3.Connection, candidates, target_groups):
    """Reserve only unassigned groups, under the same lock as annotation writes."""
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        assigned = dict(conn.execute("SELECT group_id,role FROM group_roles"))
        reserved = sum(value == HOLDOUT for value in assigned.values())
        added = []
        for row in review_order(candidates):
            group = row["group_id"]
            if reserved >= target_groups:
                break
            if group in assigned or not row.get("description"):
                continue
            conn.execute("INSERT INTO group_roles VALUES (?,?)", (group,HOLDOUT))
            assigned[group] = HOLDOUT
            reserved += 1
            added.append(group)
    return added


def pending_batch(rows, role, hints, limit):
    """Offer one new story per group before revisiting related articles."""
    seen = {r["group_id"] for r in rows if r["relevance_label"] in ("0", "1")}
    pending = review_order(r for r in rows if not r["relevance_label"]
                           and r["annotation_role"] in ((HOLDOUT,) if role == HOLDOUT else (None, TRAIN)))
    fresh, extras = [], []
    for row in pending:
        group = row["group_id"]
        (extras if group in seen else fresh).append(row)
        seen.add(group)
    if role == HOLDOUT:
        return fresh + extras
    pools = defaultdict(deque)
    for row in fresh:
        pools[hints.get(row["article_id"], {}).get("suggested_relevance_label")].append(row)
    # Mix the historical hints with newer, unassisted stories across months.
    # Alternate broad subject areas without using them as relevance labels.
    topics = defaultdict(deque)
    for row in pools.pop(None, ()):
        title = row["headline"].lower()
        topic = next((term for term in ("security", "chip", "cloud", "robot", "funding",
                                        "model", "data", "software", "market", "research")
                      if term in title), "other")
        topics[topic].append(row)
    unassisted = deque()
    while topics:
        for topic in list(topics):
            unassisted.append(topics[topic].popleft())
            if not topics[topic]:
                del topics[topic]
    result = []
    while pools["1"] or pools["0"]:
        for label in ("1", "0"):
            if pools[label]:
                result.append(pools[label].popleft())
                if unassisted:
                    result.append(unassisted.popleft())
    result.extend(unassisted)
    for pool in pools.values():
        result.extend(pool)
    return (result + extras)[:limit]


def uncertainty_order(rows, predictions):
    """Rank pending training candidates by distance from the decision boundary."""
    scores = {}
    for item in predictions:
        if "relevant_probability" in item:
            scores[item["article_id"]] = abs(item["relevant_probability"] - .5)
        elif "decision_score" in item:
            scores[item["article_id"]] = abs(item["decision_score"])
    return sorted(rows, key=lambda row: scores.get(row["article_id"], float("inf")))
