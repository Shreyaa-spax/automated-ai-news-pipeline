import csv

import pytest

import ml.evaluation_annotation as evaluation_annotation
from ml.evaluation_annotation import evaluation_counts, save_evaluation_annotation


def _audit(article_id, label=""):
    return {
        "article_id": article_id,
        "headline": f"Audit headline {article_id}",
        "description": "Audit story text",
        "canonical_url": f"https://audit.test/{article_id}",
        "publisher": "Audit Publisher",
        "published_at": "2026-10-20",
        "event_id": f"audit-event-{article_id}",
        "human_verified_label": label,
        "human_review_notes": "",
    }


def test_evaluation_review_saves_reloads_corrects_and_keeps_one_ledger_row(tmp_path):
    audit = [_audit("held-out"), _audit("second")]
    ledger = tmp_path / "human_verified_evaluation.csv"

    added = save_evaluation_annotation(
        ledger, audit[0], "1", "reviewed", audit_rows=audit,
        reviewed_at="2026-10-20T10:00:00+00:00",
    )
    with ledger.open(encoding="utf-8-sig", newline="") as handle:
        saved = list(csv.DictReader(handle))
    assert added["action"] == "added"
    assert saved[0]["human_verified_label"] == "1"
    assert saved[0]["evaluation_role"] == "HUMAN_VERIFIED_HELD_OUT"
    assert saved[0]["label_provenance"] == "HUMAN_VERIFIED"
    assert evaluation_counts(audit, saved) == {
        "total": 2, "reviewed": 1, "pending": 1,
        "relevant": 1, "irrelevant": 0, "uncertain": 0,
    }

    corrected = save_evaluation_annotation(
        ledger, audit[0], "0", "corrected after source review", audit_rows=audit,
        reviewed_at="2026-10-20T10:01:00+00:00",
    )
    with ledger.open(encoding="utf-8-sig", newline="") as handle:
        reloaded = list(csv.DictReader(handle))
    assert corrected["action"] == "updated"
    assert len(reloaded) == 1
    assert reloaded[0]["human_verified_label"] == "0"
    assert reloaded[0]["human_review_notes"] == "corrected after source review"


def test_uncertain_counts_as_reviewed_but_not_as_a_binary_class(tmp_path):
    audit = [_audit("held-out")]
    ledger = tmp_path / "evaluation.csv"
    save_evaluation_annotation(ledger, audit[0], "uncertain", audit_rows=audit)
    with ledger.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert evaluation_counts(audit, rows) == {
        "total": 1, "reviewed": 1, "pending": 0,
        "relevant": 0, "irrelevant": 0, "uncertain": 1,
    }


def test_only_audit_membership_and_valid_labels_can_be_saved(tmp_path):
    audit = [_audit("held-out")]
    ledger = tmp_path / "evaluation.csv"
    with pytest.raises(ValueError, match="held-out audit sample"):
        save_evaluation_annotation(ledger, _audit("outside"), "1", audit_rows=audit)
    with pytest.raises(ValueError, match="Choose Relevant"):
        save_evaluation_annotation(ledger, audit[0], "maybe", audit_rows=audit)
    assert not ledger.exists()


def test_evaluation_ledger_rejects_training_rows_and_duplicate_identities():
    audit = [_audit("held-out")]
    training_row = dict(
        _audit("held-out"), evaluation_role="HUMAN_TRAINING",
        label_provenance="HUMAN_VERIFIED",
    )
    with pytest.raises(ValueError, match="HUMAN_VERIFIED_HELD_OUT"):
        evaluation_counts(audit, [training_row])
    with pytest.raises(ValueError, match="unique, nonblank article IDs"):
        evaluation_counts([_audit("same"), _audit("same")], [])


def test_writer_refuses_audit_sample_and_training_ledger_paths(tmp_path, monkeypatch):
    audit_file = tmp_path / "audit.csv"
    training_file = tmp_path / "training-ledger.csv"
    audit_file.write_text("original audit bytes", encoding="utf-8")
    training_file.write_text("original training bytes", encoding="utf-8")
    monkeypatch.setattr(evaluation_annotation, "label_quality_audit_path", lambda: str(audit_file))
    monkeypatch.setattr(evaluation_annotation, "human_annotation_ledger_path", lambda: str(training_file))
    audit = [_audit("held-out")]

    with pytest.raises(ValueError, match="separate human_verified_evaluation.csv"):
        save_evaluation_annotation(audit_file, audit[0], "1", audit_rows=audit)
    with pytest.raises(ValueError, match="separate human_verified_evaluation.csv"):
        save_evaluation_annotation(training_file, audit[0], "1", audit_rows=audit)
    assert audit_file.read_text(encoding="utf-8") == "original audit bytes"
    assert training_file.read_text(encoding="utf-8") == "original training bytes"
