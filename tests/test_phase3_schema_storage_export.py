"""Phase 3 tests: schema factories, Pydantic validation, storage and export.

No live crawlers, external APIs, LLM requests or databases are touched here.
All filesystem work happens under pytest's temporary directories.
"""

from __future__ import annotations

import csv
import json
import sqlite3
import warnings
from pathlib import Path

import pytest

import export as export_module
from db import analytics_store
from schemas import records
from schemas.models import ValidationError, validate_record
from utils import storage

ROOT = Path(__file__).resolve().parents[1]

JOB_HEADER = [
    "collectedAt",
    "content.company",
    "content.date",
    "content.is_remote",
    "content.role_family",
    "recordType",
    "schemaVersion",
    "source.name",
    "source.url",
]


def _job(**overrides):
    record = {
        "schemaVersion": "1.0",
        "recordType": "JOB",
        "source": {"name": "Alpha", "url": "https://jobs.test/1"},
        "content": {
            "company": "Alpha AI",
            "date": "2026-01-01T00:00:00+00:00",
            "is_remote": False,
            "role_family": "Engineering",
        },
        "collectedAt": "2026-01-01T00:00:00Z",
    }
    record.update(overrides)
    return record


def _sample_records_by_type():
    return {
        "STARTUP": {
            "schemaVersion": "1.0",
            "recordType": "STARTUP",
            "source": {"name": "YC", "url": "https://example.com"},
            "content": {"entityName": "OpenAI", "data": {"employeeCount": 300}},
            "collectedAt": "2026-01-01T00:00:00+00:00",
        },
        "PRODUCT": {
            "schemaVersion": "1.0",
            "recordType": "PRODUCT",
            "source": {"name": "Tools", "url": "https://example.com"},
            "content": {
                "productName": "Scrip AI",
                "startupName": "Scripai",
                "pricingModel": "FREE",
            },
            "collectedAt": "2026-01-01T00:00:00+00:00",
        },
        "RESEARCH_PAPER": {
            "schemaVersion": "1.0",
            "recordType": "RESEARCH_PAPER",
            "source": {"name": "ArXiv", "url": "https://arxiv.org/abs/1"},
            "content": {
                "title": "Paper",
                "authors": ["A", "B"],
                "paper_url": "https://arxiv.org/abs/1",
                "github_url": None,
                "github_stars": None,
                "published_date": "2026-01-01T00:00:00Z",
                "summary": "Abstract text.",
            },
            "collectedAt": "2026-01-01T00:00:00+00:00",
        },
        "NEWS": {
            "schemaVersion": "1.0",
            "recordType": "NEWS",
            "source": {"name": "Feed", "url": "https://news.test/1"},
            "content": {
                "title": "Headline",
                "text": "Body",
                "published_date": "2026-01-01T00:00:00+00:00",
            },
            "collectedAt": "2026-01-01T00:00:00+00:00",
        },
        "JOB": _job(),
    }


# ---------------------------------------------------------------------------
# Group A + B: record factories
# ---------------------------------------------------------------------------


def test_factories_emit_timezone_aware_utc_without_deprecation_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        startup = records.startup_record("S", "https://e.com", "OpenAI", 10)
        product = records.product_record("S", "https://e.com", "OpenAI", "PAID")
        paper = records.paper_record("T", ["A"], "https://p")
        job = records.job_record("OpenAI", "2026-01-01T00:00:00Z", True, "Engineering")

    for record in (startup, product, paper, job):
        assert record["collectedAt"].endswith("Z")
        assert "+00:00" not in record["collectedAt"]


def test_product_record_includes_product_name_and_never_defaults_to_startup_name():
    default = records.product_record("S", "https://e.com", "OpenAI", "PAID")
    assert default["content"]["productName"] is None
    assert default["content"]["startupName"] == "OpenAI"

    explicit = records.product_record(
        "S", "https://e.com", "OpenAI", "PAID", product_name="ChatGPT"
    )
    assert explicit["content"]["productName"] == "ChatGPT"


def test_paper_record_collected_at_summary_and_optional_source():
    no_source = records.paper_record("T", ["A"], "https://p")
    assert "collectedAt" in no_source
    assert "source" not in no_source
    assert no_source["content"]["summary"] is None

    with_source = records.paper_record(
        "T",
        ["A"],
        "https://p",
        summary="Abstract",
        source_name="ArXiv",
        source_url="https://arxiv.org/abs/1",
    )
    assert with_source["source"] == {"name": "ArXiv", "url": "https://arxiv.org/abs/1"}
    assert with_source["content"]["summary"] == "Abstract"


def test_job_record_collected_at_optional_source_and_no_title():
    no_source = records.job_record("OpenAI", "2026-01-01T00:00:00Z", True, "Engineering")
    assert "collectedAt" in no_source
    assert "source" not in no_source
    assert set(no_source["content"].keys()) == {
        "company",
        "date",
        "is_remote",
        "role_family",
    }

    with_source = records.job_record(
        "OpenAI",
        "2026-01-01T00:00:00Z",
        True,
        "Engineering",
        source_name="Remotive",
        source_url="https://remotive.com/1",
    )
    assert with_source["source"] == {"name": "Remotive", "url": "https://remotive.com/1"}


def test_existing_positional_calls_still_work():
    assert records.startup_record("s", "u", "n", 5)["recordType"] == "STARTUP"
    assert records.product_record("s", "u", "openai", "PAID")["recordType"] == "PRODUCT"
    assert records.paper_record("t", ["a"], "p", "gh", 10, "2026-01-01")[
        "recordType"
    ] == "RESEARCH_PAPER"
    assert records.job_record("c", "d", True, "Engineering")["recordType"] == "JOB"


# ---------------------------------------------------------------------------
# Group C: Pydantic validation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("record_type", list(_sample_records_by_type().keys()))
def test_validate_record_accepts_real_shapes(record_type):
    record = _sample_records_by_type()[record_type]
    assert validate_record(record)["recordType"] == record_type


def test_validate_record_rejects_title_in_job_records():
    invalid = _job()
    invalid["content"]["title"] = "Sneaky title"
    with pytest.raises(ValidationError):
        validate_record(invalid)


def test_validate_record_rejects_unknown_record_type():
    with pytest.raises(ValueError):
        validate_record({"recordType": "UNKNOWN"})


def test_validate_record_allows_nullable_fields():
    record = _sample_records_by_type()["RESEARCH_PAPER"]
    record["content"]["github_url"] = None
    record["content"]["github_stars"] = None
    assert validate_record(record)["content"]["github_stars"] is None


def test_existing_datasets_validate_when_present():
    datasets = {
        "startups_resolved.json": "STARTUP",
        "products.json": "PRODUCT",
        "research_papers.json": "RESEARCH_PAPER",
        "jobs.json": "JOB",
        "news.json": "NEWS",
    }
    checked = 0
    for filename, expected_type in datasets.items():
        path = ROOT / "data" / filename
        if not path.is_file():
            continue
        for record in json.loads(path.read_text(encoding="utf-8")):
            assert validate_record(record)["recordType"] == expected_type
            checked += 1
    if checked == 0:
        pytest.skip("No existing datasets available to validate.")


# ---------------------------------------------------------------------------
# Group 5: storage
# ---------------------------------------------------------------------------


def test_storage_round_trip_unicode_and_missing_file(tmp_path):
    target = tmp_path / "nested" / "data.json"
    payload = {"name": "café", "items": [1, 2, 3]}
    storage.save_json(payload, str(target))

    assert storage.load_json(str(target)) == payload
    assert storage.load_json(str(tmp_path / "absent.json")) == []

    leftover = [
        child for child in target.parent.iterdir() if child.name.startswith(".tmp_")
    ]
    assert leftover == []


def test_storage_does_not_treat_corrupted_json_as_empty(tmp_path):
    corrupted = tmp_path / "corrupted.json"
    corrupted.write_text("{ this is not valid json", encoding="utf-8")

    with pytest.raises(json.JSONDecodeError):
        storage.load_json(str(corrupted))


# ---------------------------------------------------------------------------
# Group 6: export
# ---------------------------------------------------------------------------


def test_export_preserves_jobs_header_contract(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "jobs.json").write_text(json.dumps([_job()]), encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    export_module.export_dataset("Jobs", str(data_dir / "jobs.json"))

    with open(data_dir / "export_jobs.csv", "r", encoding="utf-8-sig") as handle:
        assert next(csv.reader(handle)) == JOB_HEADER


def test_export_validation_never_discards_invalid_rows(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()

    good = _job()
    bad = _job()
    bad["content"]["title"] = "Should be preserved, not dropped"
    (data_dir / "jobs.json").write_text(json.dumps([good, bad]), encoding="utf-8")

    monkeypatch.chdir(tmp_path)
    export_module.export_dataset("Jobs", str(data_dir / "jobs.json"), validate=True)

    with open(data_dir / "export_jobs.csv", "r", encoding="utf-8-sig") as handle:
        rows = list(csv.reader(handle))

    # header + 2 data rows: the invalid record is reported but kept.
    assert len(rows) == 3


def test_validate_records_reports_invalid_without_raising():
    good = _job()
    bad = _job()
    bad["content"]["title"] = "x"
    assert export_module.validate_records("Jobs", [good, bad]) == 1


# ---------------------------------------------------------------------------
# Group D: optional analytical store
# ---------------------------------------------------------------------------


def test_analytics_store_has_no_import_side_effects(tmp_path):
    assert isinstance(analytics_store.sqlite_available(), bool)
    assert analytics_store.sqlite_available() is True
    assert isinstance(analytics_store.duckdb_available(), bool)
    assert not (tmp_path / "unexpected.db").exists()


def test_sqlite_mirror_round_trip(tmp_path):
    db_path = tmp_path / "analytics.db"
    datasets = {"Jobs": [_job()], "News": [_sample_records_by_type()["NEWS"]]}

    summary = analytics_store.mirror_datasets_to_sqlite(datasets, str(db_path))

    assert db_path.is_file()
    assert summary == {"Jobs": 1, "News": 1}

    connection = sqlite3.connect(str(db_path))
    try:
        assert connection.execute('SELECT COUNT(*) FROM "Jobs"').fetchone()[0] == 1
        assert connection.execute('SELECT COUNT(*) FROM "News"').fetchone()[0] == 1
    finally:
        connection.close()


def test_sqlite_mirror_requires_db_path_and_refuses_silent_overwrite(tmp_path):
    with pytest.raises(ValueError):
        analytics_store.mirror_datasets_to_sqlite({"Jobs": [_job()]}, "")

    db_path = tmp_path / "analytics.db"
    analytics_store.mirror_datasets_to_sqlite({"Jobs": [_job()]}, str(db_path))

    with pytest.raises(FileExistsError):
        analytics_store.mirror_datasets_to_sqlite({"Jobs": [_job()]}, str(db_path))

    # Explicit overwrite is required and permitted.
    analytics_store.mirror_datasets_to_sqlite(
        {"Jobs": [_job()]}, str(db_path), overwrite=True
    )


def test_duckdb_mirror_is_optional(tmp_path):
    if not analytics_store.duckdb_available():
        pytest.skip("duckdb is not installed (optional dependency).")

    db_path = tmp_path / "analytics.duckdb"
    summary = analytics_store.mirror_datasets_to_duckdb({"Jobs": [_job()]}, str(db_path))
    assert summary == {"Jobs": 1}
    assert db_path.is_file()
