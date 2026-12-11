import json
import os
import csv
import sys
import tempfile

_SRC_DIR = os.path.dirname(os.path.abspath(__file__))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.logger import get_logger

logger = get_logger("export")


DATASETS = {
    "Startups": "data/startups_resolved.json",
    "Products": "data/products.json",
    "Research Papers": "data/research_papers.json",
    "Jobs": "data/jobs.json",
    "News": "data/news.json",
    "Entity Mapping Log": "data/entity_mapping_log.json"
}


def flatten(record):

    result = {}

    def walk(value, prefix=""):

        if isinstance(value, dict):

            for key, val in value.items():

                new_prefix = (
                    f"{prefix}.{key}"
                    if prefix
                    else key
                )

                walk(val, new_prefix)

        elif isinstance(value, list):

            result[prefix] = ", ".join(
                str(x) for x in value
            )

        else:

            result[prefix] = value

    walk(record)

    return result


def validate_records(name, records):
    """Log schema problems for ``records`` without ever discarding any row.

    Validation is opt-in. Invalid records are reported and the export still
    includes them so no data is silently dropped.
    """

    from schemas.models import validate_record

    invalid = 0

    for index, record in enumerate(records):

        try:

            validate_record(record)

        except Exception as error:

            invalid += 1

            logger.warning(
                "%s: record #%d failed schema validation: %s",
                name,
                index,
                error,
            )

    if invalid:

        logger.warning(
            "%s: %d/%d records failed validation but were preserved in the export.",
            name,
            invalid,
            len(records),
        )

    return invalid


def export_dataset(name, path, validate=False):

    if not os.path.exists(path):

        logger.warning(
            "Skipping %s: file not found (%s)",
            name,
            path,
        )

        return

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:

        records = json.load(f)

    if not records:

        logger.warning(
            "Skipping %s: empty",
            name,
        )

        return

    if validate:

        validate_records(
            name,
            records
        )

    rows = [
        flatten(record)
        for record in records
    ]

    fields = sorted({
        key
        for row in rows
        for key in row
    })

    output = (
        "data/export_"
        + name.lower().replace(" ", "_")
        + ".csv"
    )

    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", newline="", encoding="utf-8-sig",
            dir=os.path.dirname(output), prefix=".export_", delete=False,
        ) as file:
            temporary = file.name
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        os.replace(temporary, output)
        temporary = None
    finally:
        if temporary is not None:
            os.unlink(temporary)

    logger.info(
        "%s: %d rows -> %s",
        name,
        len(rows),
        output,
    )


def main():

    for name, path in DATASETS.items():

        export_dataset(
            name,
            path
        )


if __name__ == "__main__":

    main()