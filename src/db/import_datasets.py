"""Validate canonical legacy JSON files and optionally write approved PostgreSQL batches."""

import argparse
import json
from pathlib import Path

from db.connection import DatabaseConfigurationError, get_database_url
from db.dataset_records import DATASETS, prepare_dataset, source_catalog
from db.repository import RepositoryError, batches, repository_scope


def plan_import(data_dir):
    catalog = source_catalog()
    plan, report = {}, {}
    for kind, filename in DATASETS.items():
        try:
            with (data_dir / filename).open(encoding="utf-8-sig") as source:
                records = json.load(source)
            if not isinstance(records, list):
                raise ValueError("Expected an array.")
        except (OSError, ValueError):
            raise ValueError(f"Cannot load {filename} as a JSON record array.") from None
        plan[kind], report[filename] = prepare_dataset(records, kind, catalog)
    return plan, report


def execute_import(plan, batch_size, committed):
    sources = {}
    for kind, records in plan.items():
        for block in batches(records, batch_size):
            with repository_scope() as repository:
                missing = list(dict.fromkeys(
                    item.source for item in block if item.source and item.source not in sources
                ))
                registered = repository.register_sources(missing) if missing else {}
                repository.upsert_records(kind, block, sources | registered)
            sources.update(registered)
            committed[DATASETS[kind]] += len(block)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path(__file__).resolve().parents[2] / "data")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Validate and report only (the default).")
    mode.add_argument("--apply", metavar="APPROVED_DATABASE", choices=["ai_intelligence"])
    parser.add_argument("--batch-size", type=int, default=200)
    args = parser.parse_args(argv)
    if args.batch_size < 1 or args.batch_size > 1000:
        parser.error("--batch-size must be between 1 and 1000.")
    try:
        plan, report = plan_import(args.data_dir)
        print(json.dumps({"mode": "apply" if args.apply else "dry-run", "datasets": report}, indent=2))
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
    if not args.apply:
        return 0

    committed = dict.fromkeys(DATASETS.values(), 0)
    try:
        url = get_database_url()
        if url.database != args.apply or {"dbname", "service", "database"} & url.query.keys():
            parser.error("DATABASE_URL must explicitly name the approved ai_intelligence database.")
        with repository_scope() as repository:
            repository.verify_database(args.apply)
        execute_import(plan, args.batch_size, committed)
        with repository_scope() as repository:
            counts = repository.record_counts()
    except (DatabaseConfigurationError, RepositoryError) as exc:
        print(json.dumps({"committed": committed}))
        parser.exit(1, f"{exc} Prior batches remain committed and can be safely rerun.\n")
    print(json.dumps({"target_database": args.apply, "committed": committed, "table_counts": counts}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
