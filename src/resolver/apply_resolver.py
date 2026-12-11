from copy import deepcopy
import os
import sys

# Ensure local directory and src directory are in system path for sub-imports
_RESOLVER_DIR = os.path.dirname(os.path.abspath(__file__))
_SRC_DIR = os.path.dirname(_RESOLVER_DIR)
for _path in (_RESOLVER_DIR, _SRC_DIR):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from entity_resolver import resolve_entity
from utils.logger import get_logger
from utils.storage import load_json, save_json, save_records

logger = get_logger("resolver.apply_resolver")


INPUT = "data/startups.json"
OUTPUT = "data/startups_resolved.json"
LOG = "data/entity_mapping_log.json"


def resolve_startups(records):
    startups = deepcopy(records)
    mapping_log = []

    for startup in startups:

        content = startup.get("content", {})
        raw_name = content.get("entityName")

        if not raw_name:
            continue

        canonical = resolve_entity(raw_name)

        content["entityName"] = canonical

        mapping_log.append({
            "rawName": raw_name,
            "canonicalName": canonical,
            "sourceUrl": startup.get("source", {}).get("url")
        })

    return startups, mapping_log


def save_resolution(startups, mapping_log):
    save_records(startups, OUTPUT)
    save_json(mapping_log, LOG)
    logger.info("Resolved %d startup records.", len(startups))
    logger.info("Saved: %s", OUTPUT)
    logger.info("Saved: %s", LOG)


def main():
    if not os.path.isfile(INPUT):
        raise FileNotFoundError(INPUT)
    save_resolution(*resolve_startups(load_json(INPUT)))


if __name__ == "__main__":
    main()
