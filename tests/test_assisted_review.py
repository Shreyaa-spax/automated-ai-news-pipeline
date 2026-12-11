from contextlib import closing
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ml.annotation_workspace import HOLDOUT, TRAIN, annotate, articles, initialize, open_workspace
from ml.review_queue import pending_batch
from ml.verified_run import run
from ml.versioned_training import readiness


def workspace(tmp_path, n):
    path = tmp_path / "annotations.sqlite"
    initialize(path, [
        {"source": {"url": f"https://example.invalid/{i}", "name": "Source"},
         "content": {"title": f"Example {i} " + ("robotics networks" if i % 2 else "garden sports")}}
        for i in range(n)
    ])
    return path


def test_blind_review_and_explicit_confirmation(tmp_path, monkeypatch):
    path = workspace(tmp_path, 3)
    with closing(open_workspace(path)) as conn, conn:
        rows = list(articles(conn))
        conn.execute("INSERT INTO group_roles VALUES (?,?)", (rows[0]["group_id"], HOLDOUT))
    (tmp_path / "archived-suggestions.csv").write_text(
        "article_id,suggested_relevance_label,reason\n" +
        "".join(f"{r['article_id']},1,private hint\n" for r in rows))
    monkeypatch.setenv("NEWSLENS_ANNOTATION_WORKSPACE", str(path))
    app = AppTest.from_file(str(Path(__file__).parents[1]/"src/annotation_app.py"), default_timeout=30).run()
    assert not app.exception and any(c.value == "private hint" for c in app.caption)
    with closing(open_workspace(path)) as conn:
        assert not conn.execute("SELECT 1 FROM annotation_events").fetchone()
    next(b for b in app.button if b.label.startswith("Confirm")).click().run()
    assert not app.exception
    with closing(open_workspace(path)) as conn:
        assert [r[0] for r in conn.execute("SELECT label FROM annotation_events")] == ["1"]
    app.radio[0].set_value(HOLDOUT).run()
    assert not app.exception and not any(c.value == "private hint" for c in app.caption)
    assert not any(b.label.startswith("Confirm") for b in app.button)


def test_ready_run_reuses_snapshot_and_predictions(tmp_path, monkeypatch):
    path = workspace(tmp_path, 121)
    output = tmp_path / "data/ml/runs"
    with pytest.raises(ValueError, match="100 more"):
        run(path, output)
    with closing(open_workspace(path)) as conn:
        assert not conn.execute("SELECT 1 FROM evaluation_snapshots").fetchone()
        for row in list(articles(conn)):
            i = int(row["headline"].split()[1])
            annotate(conn, row["article_id"], "uncertain" if i == 120 else str(i % 2),
                     HOLDOUT if i < 20 else TRAIN, "fixture", verified=True)
        assert readiness(list(articles(conn)))["ready"]
    result = run(path, output)
    data = json.loads(result.read_text())
    assert len(data["predictions"]) == 121
    assert data["model_version"] == result.parent.name
    assert run(path, output) == result
    monkeypatch.setenv("NEWSLENS_ANNOTATION_WORKSPACE", str(path))
    monkeypatch.setenv("NEWSLENS_DASHBOARD_PREDICTIONS", "0")
    app = AppTest.from_string(
        f"from dashboard_operations import ml_intelligence\nml_intelligence({str(tmp_path)!r})",
        default_timeout=30).run()
    assert not app.exception
    assert any("Local predictions" in entry.value for entry in app.subheader)
    with closing(open_workspace(path)) as conn:
        assert conn.execute("SELECT count(*) FROM evaluation_snapshots").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM annotation_events").fetchone()[0] == 121


def test_distinct_balanced_batch_and_group_deficits(tmp_path):
    with closing(open_workspace(workspace(tmp_path, 6))) as conn:
        rows = list(articles(conn))
    hints = {r["article_id"]: {"suggested_relevance_label": str(i % 2)} for i, r in enumerate(rows)}
    batch = pending_batch(rows, TRAIN, hints, 4)
    assert [hints[r["article_id"]]["suggested_relevance_label"] for r in batch] == ["1","0","1","0"]
    for r in rows:
        r.update(annotation_role=HOLDOUT, label_provenance="HUMAN_VERIFIED", relevance_label="1", group_id="same")
    assert readiness(rows)["held_needed"] == 19


def test_hints_do_not_crowd_out_expanded_articles(tmp_path):
    with closing(open_workspace(workspace(tmp_path, 12))) as conn:
        rows = list(articles(conn))
    hints = {r["article_id"]: {"suggested_relevance_label": str(i % 2)}
             for i, r in enumerate(rows[:6])}
    batch = pending_batch(rows, TRAIN, hints, 6)
    assert sum(r["article_id"] in hints for r in batch) == 3
    assert len({r["group_id"] for r in batch}) == 6


def test_prediction_retry_isolated_to_missing_or_failed_rows(tmp_path, monkeypatch):
    from ml import verified_run as vr

    manifest = tmp_path / "manifest.json"
    monkeypatch.setattr(vr, "active_bundle", lambda _: ({"version":"v"}, {"model_run_id":"run"}, object()))
    calls = []
    def predict(_, texts):
        calls.append(len(texts))
        if any("failure" in text for text in texts):
            raise ValueError("sample failure")
        return [{"predicted_label":1} for _ in texts]
    monkeypatch.setattr(vr, "predict_texts", predict)
    rows = [{"article_id":str(i), "headline":"normal input"} for i in range(257)]
    rows.append({"article_id":"bad", "headline":"failure case"})
    path = vr.local_predictions(manifest, rows)
    payload = json.loads(path.read_text())
    assert len(payload["predictions"]) == 257 and max(calls) == 256
    assert payload["failures"] == [{"article_id":"bad", "reason":"ValueError"}]
    calls.clear()
    rows[-1]["headline"] = "recovered input"
    vr.local_predictions(manifest, rows)
    assert calls == [1] and len(json.loads(path.read_text())["predictions"]) == 258
    calls.clear()
    vr.local_predictions(manifest, rows)
    assert not calls


def test_backfill_reuses_only_matching_inputs(monkeypatch):
    from ml import versioned_predictions as vp
    from ml.annotation_workspace import fingerprint

    calls = []
    def infer(_, texts):
        calls.extend(texts)
        return [{"predicted_label": 0} for _ in texts]
    monkeypatch.setattr(vp, "predict_texts", infer)
    cache = {key: {"input_fingerprint": fingerprint("original"), "predicted_label": 1}
             for key in ("same", "edited")}
    output = vp.prediction_batch(None, [("same", "original"), ("edited", "changed")], cache)
    assert calls == ["changed"]
    assert [item["predicted_label"] for item in output] == [1, 0]
