"""Tests for the AI-assisted annotation suggestion generator.

All provider responses are mocked; no real LLM or network call is made. File I/O
is confined to ``tmp_path`` and the real ``data/ml`` tree is asserted unchanged.
"""

from __future__ import annotations

import hashlib
import json
import os
import pathlib
import socket
import subprocess
import sys

import pytest

from ml import generate_suggestions as gs
from ml.dataset_loader import load_labelled_rows, read_csv, write_csv
from ml.paths import labelled_news_path, suggestion_queue_path

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
REAL_ML_DIR = PROJECT_ROOT / "data" / "ml"
REAL_SUGGESTION_FILE = pathlib.Path(suggestion_queue_path())


def _row(i: int, headline: str | None = None, description: str | None = None, relevance_label: str = ""):
    return {
        "article_id": f"nl-{i}",
        "headline": f"OpenAI ships a new AI model {i}" if headline is None else headline,
        "description": "A large language model release for enterprise developers" if description is None else description,
        "article_text": "",
        "canonical_url": f"https://example.test/{i}",
        "publisher": "Wire",
        "published_at": "2026-01-01T00:00:00Z",
        "event_id": f"evt-{i}",
        "collected_at": "2026-01-01T00:00:00Z",
        "text_quality": "ok",
        "heuristic_ai_hint": "",
        "relevance_label": relevance_label,
        "annotation_notes": "",
    }


def _response(label="1", confidence=0.9, reason="Concrete AI product launch"):
    return json.dumps({"label": label, "confidence": confidence, "reason": reason})


def _callable(label="1", confidence=0.9, reason="Concrete AI product launch"):
    payload = _response(label, confidence, reason)
    return lambda prompt: payload


def _snapshot(root: pathlib.Path) -> dict[str, str]:
    snapshot: dict[str, str] = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            snapshot[f"{path.relative_to(root)}/"] = "<dir>"
        else:
            snapshot[str(path.relative_to(root))] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


# --------------------------------------------------------------------------- #
# Response parsing
# --------------------------------------------------------------------------- #

def test_valid_ai_response_populates_suggestion_columns():
    rows = [_row(1)]
    out, report = gs.generate_suggestions(
        rows, enabled=True, provider_callable=_callable("1", 0.9, "clear AI product news")
    )
    row = out[0]
    assert row["suggested_relevance_label"] == "1"
    assert row["suggestion_confidence"] == "High"
    assert row["suggestion_confidence_score"] == "0.90"
    assert row["suggestion_reason"] == "clear AI product news"
    assert row["suggestion_status"] == gs.SUGGESTION_STATUS == "AI-generated-unverified"
    assert row["suggestion_provider"] == "custom"
    assert row["suggestion_model"] == ""
    assert report["status_counts"][gs.SUGGESTION_STATUS] == 1


def test_confidence_band_mapping():
    assert gs.confidence_band(0.95) == "High"
    assert gs.confidence_band(0.6) == "Medium"
    assert gs.confidence_band(0.2) == "Low"


def test_uncertain_label_is_accepted():
    out, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=_callable("uncertain", 0.4, "too vague")
    )
    assert out[0]["suggested_relevance_label"] == "uncertain"
    assert out[0]["suggestion_confidence"] == "Low"


def test_code_fenced_json_is_parsed():
    fenced = "```json\n" + _response("0", 0.8) + "\n```"
    out, _ = gs.generate_suggestions([_row(1)], enabled=True, provider_callable=lambda p: fenced)
    assert out[0]["suggested_relevance_label"] == "0"
    assert out[0]["suggestion_status"] == gs.SUGGESTION_STATUS


def test_parse_rejects_out_of_range_confidence():
    with pytest.raises(ValueError):
        gs.parse_provider_response(_response("1", 1.7))
    with pytest.raises(ValueError):
        gs.parse_provider_response(_response("1", -0.1))


# --------------------------------------------------------------------------- #
# Invalid / malformed responses
# --------------------------------------------------------------------------- #

def test_invalid_label_is_marked_invalid_response():
    out, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=_callable("maybe", 0.9)
    )
    assert out[0]["suggestion_status"] == gs.STATUS_INVALID_RESPONSE
    assert out[0]["suggested_relevance_label"] == ""
    assert out[0]["suggestion_confidence"] == ""


def test_malformed_response_is_marked_invalid_response():
    out, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=lambda p: "I think it is relevant, honestly"
    )
    assert out[0]["suggestion_status"] == gs.STATUS_INVALID_RESPONSE
    assert out[0]["suggested_relevance_label"] == ""


def test_non_json_object_is_invalid():
    out, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=lambda p: '{"label": }'
    )
    assert out[0]["suggestion_status"] == gs.STATUS_INVALID_RESPONSE


# --------------------------------------------------------------------------- #
# Provider availability / failures
# --------------------------------------------------------------------------- #

def test_missing_provider_configuration_marks_rows(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    out, report = gs.generate_suggestions([_row(1), _row(2)], enabled=True)
    assert all(row["suggestion_status"] == gs.STATUS_NOT_CONFIGURED for row in out)
    assert all(row["suggested_relevance_label"] == "" for row in out)
    assert report["status_counts"][gs.STATUS_NOT_CONFIGURED] == 2
    assert report["error"]


def test_timeout_is_marked_without_label():
    def _timeout(prompt):
        raise TimeoutError("simulated provider timeout")

    out, _ = gs.generate_suggestions([_row(1)], enabled=True, provider_callable=_timeout)
    assert out[0]["suggestion_status"] == gs.STATUS_TIMEOUT
    assert out[0]["suggested_relevance_label"] == ""


def test_rate_limit_and_generic_provider_failure_are_distinguished():
    def _rate_limited(prompt):
        raise RuntimeError("429 rate limit exceeded")

    def _boom(prompt):
        raise RuntimeError("unexpected provider crash")

    out_rate, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=_rate_limited, retries=0
    )
    out_err, _ = gs.generate_suggestions(
        [_row(1)], enabled=True, provider_callable=_boom, retries=0
    )
    assert out_rate[0]["suggestion_status"] == gs.STATUS_RATE_LIMITED
    assert out_err[0]["suggestion_status"] == gs.STATUS_PROVIDER_ERROR
    assert out_rate[0]["suggested_relevance_label"] == ""
    assert out_err[0]["suggested_relevance_label"] == ""


def test_disabled_mode_never_calls_provider():
    calls = []

    def _record(prompt):
        calls.append(prompt)
        return _response()

    out, report = gs.generate_suggestions([_row(1)], enabled=False, provider_callable=_record)
    assert calls == []
    assert out[0]["suggestion_status"] == gs.STATUS_DISABLED
    assert out[0]["suggested_relevance_label"] == ""
    assert report["enabled"] is False


def test_no_text_rows_are_skipped():
    rows = [_row(9, headline="", description="")]
    out, _ = gs.generate_suggestions(rows, enabled=True, provider_callable=_callable())
    assert out[0]["suggestion_status"] == gs.STATUS_NO_TEXT
    assert out[0]["suggested_relevance_label"] == ""


def test_limit_marks_remaining_rows_not_processed():
    rows = [_row(i) for i in range(3)]
    out, _ = gs.generate_suggestions(rows, enabled=True, provider_callable=_callable(), limit=1)
    assert out[0]["suggestion_status"] == gs.SUGGESTION_STATUS
    assert out[1]["suggestion_status"] == gs.STATUS_NOT_PROCESSED
    assert out[2]["suggestion_status"] == gs.STATUS_NOT_PROCESSED


# --------------------------------------------------------------------------- #
# Data integrity
# --------------------------------------------------------------------------- #

def test_existing_human_label_is_never_overwritten():
    rows = [_row(1, relevance_label="1")]
    original = dict(rows[0])
    out, _ = gs.generate_suggestions(rows, enabled=True, provider_callable=_callable("0", 0.99))
    assert out[0]["relevance_label"] == "1"  # human label untouched
    assert out[0]["suggested_relevance_label"] == "0"  # suggestion kept separate
    assert rows[0] == original  # input not mutated
    assert "human_verified_label" not in out[0]


def test_suggestions_never_become_verified_labels(tmp_path):
    rows = [_row(1), _row(2)]
    out, _ = gs.generate_suggestions(rows, enabled=True, provider_callable=_callable("1", 0.9))
    target = tmp_path / "annotation_queue_with_suggestions.csv"
    write_csv(str(target), out, gs.SUGGESTION_COLUMNS)

    loaded = load_labelled_rows(str(target))
    assert loaded["trainable"] == []  # suggestions are NOT training labels
    assert len(loaded["unlabelled"]) == len(rows)
    assert all("human_verified_label" not in row for row in out)
    assert all(row["relevance_label"] == "" for row in out)


def test_csv_round_trip_preserves_columns_and_values(tmp_path):
    source = tmp_path / "annotation_queue.csv"
    write_csv(str(source), [_row(1)], gs.ANNOTATION_COLUMNS)
    target = tmp_path / "suggestions.csv"

    report = gs.generate_suggestions_to_csv(
        str(source), str(target), enabled=True, provider_callable=_callable("1", 0.85)
    )
    assert report["output_path"] == str(target)
    rows = read_csv(str(target))
    assert list(rows[0].keys()) == gs.SUGGESTION_COLUMNS
    assert rows[0]["suggested_relevance_label"] == "1"
    assert rows[0]["suggestion_confidence_score"] == "0.85"
    assert rows[0]["article_id"] == "nl-1"
    # annotation columns survive unchanged
    assert rows[0]["headline"] == _row(1)["headline"]


def test_refuses_same_or_protected_output_path(tmp_path):
    source = tmp_path / "in.csv"
    write_csv(str(source), [_row(1)], gs.ANNOTATION_COLUMNS)
    with pytest.raises(ValueError):
        gs.generate_suggestions_to_csv(str(source), str(source), enabled=False)
    with pytest.raises(ValueError):
        gs.generate_suggestions_to_csv(str(source), labelled_news_path(), enabled=False)


# --------------------------------------------------------------------------- #
# Isolation: no network, no writes outside tmp, safe import
# --------------------------------------------------------------------------- #

def test_no_network_sockets_are_used(monkeypatch):
    def _blocked(*args, **kwargs):
        raise AssertionError("network access attempted during suggestion generation")

    monkeypatch.setattr(socket, "socket", _blocked)
    out, _ = gs.generate_suggestions([_row(1)], enabled=True, provider_callable=_callable())
    assert out[0]["suggestion_status"] == gs.SUGGESTION_STATUS


def test_generation_writes_nothing_outside_tmp(tmp_path):
    ml_before = _snapshot(REAL_ML_DIR)
    suggestion_before = REAL_SUGGESTION_FILE.read_bytes() if REAL_SUGGESTION_FILE.exists() else None

    source = tmp_path / "annotation_queue.csv"
    target = tmp_path / "suggestions.csv"
    write_csv(str(source), [_row(1), _row(2)], gs.ANNOTATION_COLUMNS)
    gs.generate_suggestions_to_csv(str(source), str(target), enabled=True, provider_callable=_callable())

    assert _snapshot(REAL_ML_DIR) == ml_before
    if suggestion_before is None:
        assert not REAL_SUGGESTION_FILE.exists()
    else:
        assert REAL_SUGGESTION_FILE.read_bytes() == suggestion_before


def test_import_has_no_side_effects(tmp_path):
    ml_before = _snapshot(REAL_ML_DIR)
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(SRC_DIR), env.get("PYTHONPATH", "")) if part
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, ml.generate_suggestions; "
            "assert 'groq' not in sys.modules, 'groq imported'; "
            "assert 'google' not in sys.modules, 'google imported'",
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    assert _snapshot(REAL_ML_DIR) == ml_before
