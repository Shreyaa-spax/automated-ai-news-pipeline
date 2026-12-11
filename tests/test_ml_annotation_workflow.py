from ml.create_annotation_pilot import select_pilot
from ml.merge_annotations import merge_annotations


def _row(article_id, publisher, label="", notes="", url=None):
    return {
        "article_id": article_id,
        "publisher": publisher,
        "canonical_url": url or f"https://example.com/{article_id}",
        "headline": f"Headline {article_id}",
        "relevance_label": label,
        "annotation_notes": notes,
    }


def test_pilot_is_deterministic_unique_publisher_balanced_and_unlabelled():
    rows = [_row(f"{publisher}-{i}", publisher, "1", "old") for publisher in ("B", "A", "C") for i in range(8)]
    rows.append(_row("A-0-copy", "A", url="https://example.com/A-0"))
    first = select_pilot(rows, 7)
    second = select_pilot(rows, 7)
    assert [r["article_id"] for r in first] == [r["article_id"] for r in second]
    assert len({r["canonical_url"] for r in first}) == len(first)
    assert {r["publisher"] for r in first} == {"A", "B", "C"}
    assert all(r["relevance_label"] == "" and r["annotation_notes"] == "" for r in first)


def test_merge_matches_url_or_article_id_preserves_existing_and_imports_notes():
    main = [_row("one", "A", "", "existing note"), _row("two", "B", "0", "main note")]
    pilot = [
        _row("one", "A", "1", "pilot note"),
        _row("two", "B", "0", "second note", url="https://redirect.example/two"),
    ]
    merged, report = merge_annotations(main, pilot)
    assert merged[0]["relevance_label"] == "1"
    assert merged[0]["annotation_notes"] == "existing note | pilot note"
    assert merged[1]["relevance_label"] == "0"
    assert merged[1]["annotation_notes"] == "main note | second note"
    assert report["updated"] == 1
    assert report["conflicts"] == []


def test_merge_reports_conflicting_labels_without_mutating_main_rows():
    main = [_row("one", "A", "0")]
    original = [dict(main[0])]
    merged, report = merge_annotations(main, [_row("one", "A", "1")])
    assert report["conflicts"]
    assert merged[0]["relevance_label"] == "0"
    assert main == original


def test_merge_accepts_uncertain_and_skips_blank_labels():
    main = [_row("one", "A"), _row("two", "A")]
    merged, report = merge_annotations(
        main, [_row("one", "A", "uncertain"), _row("two", "A", "")]
    )
    assert merged[0]["relevance_label"] == "uncertain"
    assert merged[1]["relevance_label"] == ""
    assert report["updated"] == 1

