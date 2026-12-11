from ml.create_label_quality_audit import create_audit_sample
from ml.merge_human_audit import merge_human_audit_rows
from ml.provisional_workflow import (
    evaluation_block_reason,
    prepare_provisional_training,
    train_and_evaluate_provisional,
)


def _suggestion(article_id, publisher, label, confidence="High", event_id=""):
    return {
        "article_id": article_id,
        "headline": f"Headline {article_id}",
        "description": f"Description {article_id}",
        "canonical_url": f"https://example.test/{article_id}",
        "publisher": publisher,
        "event_id": event_id,
        "suggested_relevance_label": label,
        "suggestion_confidence": confidence,
        "suggestion_notes": "AI note",
        "suggestion_status": "AI-generated-unverified",
        "relevance_label": "",
        "annotation_notes": "",
    }


def _human_eval(article_id, label, event_id=""):
    return {
        "article_id": article_id,
        "headline": f"Eval {article_id}",
        "description": "Reference text",
        "canonical_url": f"https://example.test/{article_id}",
        "event_id": event_id,
        "human_verified_label": label,
        "evaluation_role": "HUMAN_VERIFIED_HELD_OUT",
        "label_provenance": "HUMAN_VERIFIED",
    }


def test_audit_sample_is_deterministic_balanced_and_includes_uncertain():
    rows = []
    for i in range(12):
        rows.append(_suggestion(f"p-{i}", f"Publisher {i % 4}", "1" if i % 2 else "0", "Medium" if i % 3 == 0 else "High"))
    rows.extend(_suggestion(f"u-{i}", f"Publisher {i}", "uncertain", "Low") for i in range(2))
    first = create_audit_sample(rows, 10, seed=17)
    second = create_audit_sample(rows, 10, seed=17)
    assert [row["article_id"] for row in first] == [row["article_id"] for row in second]
    assert len(first) == 10
    assert sum(row["suggested_relevance_label"] == "uncertain" for row in first) == 1
    assert sum(row["suggested_relevance_label"] == "1" for row in first) == 4
    assert sum(row["suggested_relevance_label"] == "0" for row in first) == 5
    assert all(row["human_verified_label"] == "" for row in first)
    assert all(row["audit_review_instructions"] for row in first)


def test_human_merge_uses_separate_ledger_and_stops_conflicts_without_mutation():
    audit = [_human_eval("a", "1")]
    merged, report = merge_human_audit_rows([], audit)
    assert report["added"] == 1
    assert merged[0]["label_provenance"] == "HUMAN_VERIFIED"
    assert merged[0]["evaluation_role"] == "HUMAN_VERIFIED_HELD_OUT"
    assert audit[0]["human_verified_label"] == "1"

    original = [dict(merged[0])]
    conflict, report = merge_human_audit_rows(merged, [_human_eval("a", "0")])
    assert report["conflicts"]
    assert merged == original
    assert conflict[0]["human_verified_label"] == "1"


def test_provisional_training_excludes_uncertain_low_confidence_and_audit_groups():
    suggestions = [
        _suggestion("audit", "A", "1", event_id="same-event"),
        _suggestion("same-event-copy", "B", "0", event_id="same-event"),
        _suggestion("keep-positive", "A", "1"),
        _suggestion("keep-negative", "B", "0"),
        _suggestion("low", "A", "0", confidence="Low"),
        _suggestion("uncertain", "B", "uncertain"),
    ]
    audit = [dict(suggestions[0], human_verified_label="")]
    rows, excluded = prepare_provisional_training(suggestions, audit)
    assert {row["article_id"] for row in rows} == {"keep-positive", "keep-negative"}
    assert all(row["label_provenance"] == "AI_GENERATED_PROVISIONAL" for row in rows)
    assert all(row["human_verified_label"] == "" for row in rows)
    assert excluded["excluded_audit_groups"] == 2
    assert excluded["excluded_low_confidence"] == 1
    assert excluded["excluded_uncertain"] == 1


def test_no_evaluation_or_insufficient_classes_blocks_training():
    train = [
        {"article_id": f"t{i}", "headline": "AI text" if i < 5 else "Sports text", "description": "text", "canonical_url": f"https://x.test/{i}", "event_id": f"train{i}", "provisional_training_label": "1" if i < 5 else "0", "label_provenance": "AI_GENERATED_PROVISIONAL", "training_role": "PROVISIONAL_TRAINING_ONLY"}
        for i in range(10)
    ]
    blocked = train_and_evaluate_provisional(train, [], persist=False)
    assert blocked["status"] == "pending_human_verified_evaluation"
    assert "No human-verified" in blocked["message"]
    eval_rows = [_human_eval("e0", "0"), _human_eval("e1", "1")]
    reason = evaluation_block_reason(train, eval_rows, min_per_class=2)
    assert "Need at least 2" in reason


def test_provisional_trainer_rejects_low_confidence_or_human_labels_before_fitting():
    train = []
    for i in range(10):
        row = _suggestion(f"t{i}", "Train", "1" if i < 5 else "0")
        row.update({
            "provisional_training_label": row["suggested_relevance_label"],
            "label_provenance": "AI_GENERATED_PROVISIONAL",
            "training_role": "PROVISIONAL_TRAINING_ONLY",
        })
        train.append(row)
    train[0]["suggestion_confidence"] = "Low"
    evaluation = [
        _human_eval(f"e{i}", "1" if i < 10 else "0")
        for i in range(20)
    ]
    result = train_and_evaluate_provisional(train, evaluation, persist=False, min_eval_per_class=10)
    assert result["status"] == "invalid_training_provenance"
    assert result["comparison"] == []


def test_group_overlap_between_provisional_and_human_evaluation_is_blocked():
    train = [
        {"article_id": f"t{i}", "headline": f"train {i}", "description": "text", "canonical_url": f"https://x.test/{i}", "event_id": f"train{i}", "provisional_training_label": "1" if i < 5 else "0", "label_provenance": "AI_GENERATED_PROVISIONAL", "training_role": "PROVISIONAL_TRAINING_ONLY"}
        for i in range(10)
    ]
    evaluation = []
    for i in range(20):
        evaluation.append(_human_eval(f"e{i}", "1" if i < 10 else "0", "shared-event" if i == 0 else f"eval{i}"))
    train[0]["event_id"] = "shared-event"
    reason = evaluation_block_reason(train, evaluation, min_per_class=10)
    assert "group leakage detected" in reason


def test_group_overlap_by_canonical_url_or_exact_headline_is_blocked():
    for key in ("canonical_url", "headline"):
        train = [
            {"article_id": f"t{i}", "headline": f"Train {i}", "description": "text", "canonical_url": f"https://train.test/{i}", "event_id": f"train{i}", "provisional_training_label": "1" if i < 5 else "0", "label_provenance": "AI_GENERATED_PROVISIONAL", "training_role": "PROVISIONAL_TRAINING_ONLY"}
            for i in range(10)
        ]
        evaluation = [
            _human_eval(f"e{i}", "1" if i < 10 else "0", f"eval{i}")
            for i in range(20)
        ]
        evaluation[0][key] = train[0][key]
        reason = evaluation_block_reason(train, evaluation, min_per_class=10)
        assert "group leakage detected" in reason
