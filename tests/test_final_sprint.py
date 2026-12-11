from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from ml.annotation_workspace import HOLDOUT, TRAIN, fingerprint, initialize
from ml.versioned_predictions import active_bundle
from ml.versioned_training import train_verified


def cohort(size,role,prefix):
    rows=[]
    for i in range(size):
        label=str(i%2)
        headline=("neural robotics" if label=="1" else "garden athletics")+f" {prefix}{i}"
        rows.append({
            "article_id":f"{prefix}{i}","group_id":f"{prefix}{i}","annotation_role":role,
            "relevance_label":label,"label_provenance":"HUMAN_VERIFIED","headline":headline,
            "description":"synthetic dataset example","canonical_url":f"https://example.invalid/{prefix}/{i}",
        })
    return rows


def frozen(rows):
    return {"records":rows,"fingerprint":fingerprint(rows),"version":1}


def test_versioned_synthetic_training_and_artifact_validation(tmp_path):
    train=cohort(100,TRAIN,"train")
    held=cohort(20,HOLDOUT,"held")
    report=train_verified(train,frozen(held),tmp_path)
    assert len(report["models"])==5
    selected=report["selected_model"]
    assert set(name for name,metrics in report["models"].items() if "held_out" in metrics)=={selected}
    manifest_path=tmp_path/report["version"]/"manifest.json"
    manifest,model,pipeline=active_bundle(manifest_path)
    assert manifest["snapshot_fingerprint"]==fingerprint(held)
    assert int(pipeline.predict(["neural robotics"])[0]) in {0,1}
    artifact=manifest_path.parent/model["artifact"]
    artifact.write_bytes(b"tampered")
    with pytest.raises(ValueError,match="manifest"):
        active_bundle(manifest_path)


def test_training_rejects_unready_and_related_holdout(tmp_path):
    train=cohort(100,TRAIN,"train")
    held=cohort(20,HOLDOUT,"held")
    with pytest.raises(ValueError,match="100 verified"):
        train_verified(train[:20],frozen(held),tmp_path)
    held[0]["headline"]=train[0]["headline"]
    with pytest.raises(ValueError,match="related articles"):
        train_verified(train,frozen(held),tmp_path)
    assert list(tmp_path.iterdir())==[]


def test_annotation_ui_hides_hints_on_holdout_and_shows_current_progress(tmp_path,monkeypatch):
    db=tmp_path/"annotations.sqlite"
    initialize(db,[
        {"source":{"url":"https://example.invalid/one","name":"Fixture"},"content":{"title":"First story"}},
        {"source":{"url":"https://example.invalid/two","name":"Fixture"},"content":{"title":"Second story"}},
    ])
    monkeypatch.setenv("NEWSLENS_ANNOTATION_WORKSPACE",str(db))
    app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/"src"/"annotation_app.py"),default_timeout=30).run()
    assert not app.exception
    assert any(box.label=="Show archived AI hint" for box in app.checkbox)
    app.radio[0].set_value(HOLDOUT).run()
    assert not app.exception
    assert not any(box.label=="Show archived AI hint" for box in app.checkbox)
    assert app.metric[1].value=="2"



def test_source_configuration_rejects_embedded_credentials(tmp_path):
    import json
    from signals.crawler import load_collection_sources

    path=tmp_path/"sources.json"
    path.write_text(json.dumps({
        "news":[{"name":"News","url":"https://user:fixture@example.invalid/feed"}],
        "jobs":[{"name":"Jobs","url":"https://example.invalid/jobs","type":"rss"}],
    }),encoding="utf-8")
    with pytest.raises(ValueError,match="without embedded"):
        load_collection_sources(path)


def test_transient_feed_failure_retries_without_waiting(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock
    from signals import crawler

    class Response:
        def __init__(self,status):
            self.status=status

        async def __aenter__(self):
            return self

        async def __aexit__(self,*args):
            return False

        async def text(self):
            return "fixture payload"

    class Session:
        calls=0

        def get(self,*args,**kwargs):
            self.calls+=1
            return Response(503 if self.calls==1 else 200)

    pause=AsyncMock()
    monkeypatch.setattr(crawler.asyncio,"sleep",pause)
    session=Session()
    assert asyncio.run(crawler.fetch(session,"https://example.invalid/feed"))=="fixture payload"
    assert session.calls==2
    pause.assert_awaited_once()




def test_review_order_reserves_distinct_unassigned_groups(tmp_path):
    from contextlib import closing
    from ml.annotation_workspace import articles, open_workspace, annotate
    from ml.review_queue import reserve_groups, review_order

    path = tmp_path / "workspace.sqlite"
    initialize(path, [
        {"source":{"url":f"https://example.invalid/{i}","name":f"Source {i}"},
         "content":{"title":title,"text":"Observed content with enough detail for a reviewer."}}
        for i,title in enumerate(("Shared item","Shared item","Training item","Extra item"))
    ])
    with closing(open_workspace(path)) as conn:
        rows = list(articles(conn))
        protected = next(row for row in rows if row["headline"]=="Training item")
        annotate(conn,protected["article_id"],"1",TRAIN,"reviewer",verified=True)
        assert len(reserve_groups(conn,list(articles(conn)),2)) == 2
        assert not reserve_groups(conn,list(articles(conn)),2)
        ordered = review_order(articles(conn))
        assert len({row["group_id"] for row in ordered[:3]}) == 3
        assert next(row for row in ordered if row["article_id"]==protected["article_id"])["annotation_role"]==TRAIN


def test_daily_brief_balances_sources_and_deduplicates_related_items():
    from ml.daily_brief import create_brief

    records = [
        {"source":{"url":f"https://example.invalid/{i}","name":source},
         "content":{"title":title,"published_date":f"2026-12-0{i}","text":"Private description"}}
        for i,source,title in ((4,"A","Shared story"),(3,"A","Another A story"),(2,"B","Shared story"),(1,"B","Another B story"))
    ]
    brief=create_brief(records,2)
    assert [row["publisher"] for row in brief]==["A","B"]
    assert len({row["group_id"] for row in brief})==2
    assert all("description" not in row for row in brief)

