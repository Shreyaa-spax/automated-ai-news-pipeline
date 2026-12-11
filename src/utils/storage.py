import json
import os
import sys
import tempfile

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from utils.logger import get_logger

logger = get_logger("utils.storage")


def save_json(data, filepath):

    directory = os.path.dirname(
        filepath
    )

    if directory:
        os.makedirs(
            directory,
            exist_ok=True
        )

    temp_path = None

    try:

        # Write to a sibling temp file first, then replace atomically so a
        # crash or concurrent reader never observes a partially written file.
        handle, temp_path = tempfile.mkstemp(
            dir=directory or ".",
            prefix=".tmp_",
            suffix=".json"
        )

        with os.fdopen(
            handle,
            "w",
            encoding="utf-8"
        ) as file:

            json.dump(
                data,
                file,
                indent=4,
                ensure_ascii=False
            )

        os.replace(
            temp_path,
            filepath
        )
        temp_path = None

    except Exception:

        logger.exception(
            "Failed to save JSON to %s",
            filepath
        )

        raise

    finally:

        if temp_path and os.path.exists(temp_path):

            os.remove(temp_path)


def load_json(filepath):

    if not os.path.exists(filepath):

        return []

    try:

        with open(
            filepath,
            "r",
            encoding="utf-8"
        ) as file:

            return json.load(file)

    except json.JSONDecodeError:

        # A corrupted file is a real error, never an empty dataset.
        logger.error(
            "Corrupted JSON file (invalid JSON): %s",
            filepath
        )

        raise

    except Exception:

        logger.exception(
            "Failed to load JSON from %s",
            filepath
        )

        raise


def save_records(records, filepath):
    """Validate record envelopes, report invalid row numbers, and save atomically."""
    from schemas.models import validate_record

    for index, record in enumerate(records, start=1):
        try:
            validate_record(record)
        except ValueError:
            logger.warning("Record %d in %s failed schema validation and was preserved.", index, filepath)
    save_json(records, filepath)

