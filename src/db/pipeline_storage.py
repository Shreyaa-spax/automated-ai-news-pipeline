"""Persist one completed collection and its observed provenance atomically."""

from datetime import datetime, timezone
import os
from uuid import uuid4

from db.dataset_records import prepare_dataset, source_catalog
from db.repository import repository_scope


def storage_mode():
    value = os.getenv("PIPELINE_STORAGE_MODE", "files").strip().lower()
    if value not in {"files", "postgresql"}:
        raise ValueError("PIPELINE_STORAGE_MODE must be files or postgresql.")
    return value


def persist_collection(datasets, attempts, started_at):
    catalog = source_catalog()
    prepared = {kind: prepare_dataset(records, kind, catalog) for kind, records in datasets.items()}
    observed = {(kind, name): result for kind, name, result in attempts}
    sources = list(dict.fromkeys([
        *(catalog[name] for _, name in observed),
        *(record.source for rows, _ in prepared.values() for record in rows if record.source),
    ]))
    success = {"ok", "empty_feed"}
    successes = sum(result["status"] in success for result in observed.values())
    errors = [
        {"kind": kind, "status": result["status"]}
        for (kind, _), result in observed.items() if result["status"] not in success
    ]
    rejected = sum(report["rejected"] for _, report in prepared.values())
    if rejected:
        errors.append({"rejected_records": rejected})
    status = "success"
    if errors:
        status = "partial" if successes or any(result["status"] == "partial_parse"
                                                for result in observed.values()) else "failed"
    run_id = "run_" + uuid4().hex
    from ml.versioned_predictions import active_bundle, persist_predictions

    bundle = active_bundle()
    with repository_scope() as repository:
        registered = repository.register_sources(sources)
        repository.record_run({
            "run_id": run_id, "started_at": started_at, "finished_at": datetime.now(timezone.utc),
            "status": status, "feeds_configured": len(observed), "feeds_successful": successes,
            "feeds_failed": sum(result["status"] not in success | {"partial_parse"}
                                for result in observed.values()),
            "articles_discovered": sum(result.get("seen", 0) for (kind, _), result in observed.items()
                                       if kind == "NEWS"),
            "duplicates_removed": sum(report["duplicates"] for _, report in prepared.values())
                                  + sum(result.get("duplicates", 0) for result in observed.values()),
            "errors": errors,
        })
        by_attempt = {}
        new_articles = 0
        prediction_records = []
        for kind, (rows, _) in prepared.items():
            for record, record_id, inserted in repository.upsert_records(
                kind, rows, registered, track_inserts=kind == "NEWS"
            ):
                if kind == "NEWS":
                    if inserted:
                        new_articles += 1
                    if bundle is not None:
                        prediction_records.append((record, record_id))
                if record.source:
                    by_attempt.setdefault((kind, record.source.name), []).append((record_id, inserted))
        repository.update_new_article_count(run_id, new_articles)
        for (kind, name), result in observed.items():
            persisted = by_attempt.get((kind, name), [])
            # The collection schema names these count columns for articles.
            # Non-news records are counted from typed provenance instead.
            accepted = len(persisted) if kind == "NEWS" else 0
            attempt_id = repository.record_attempt({
                "run_id": run_id, "feed_id": registered[catalog[name]][1],
                "status": result["status"],
                "articles_seen": max(accepted, result.get("seen", 0)) if kind == "NEWS" else 0,
                "articles_accepted": accepted,
                "new_articles": sum(inserted for _, inserted in persisted) if kind == "NEWS" else 0,
            })
            repository.record_provenance(kind, attempt_id, (record_id for record_id, _ in persisted))
        if bundle is not None:
            persist_predictions(repository, bundle, prediction_records)
    return run_id, {kind: report for kind, (_, report) in prepared.items()}
