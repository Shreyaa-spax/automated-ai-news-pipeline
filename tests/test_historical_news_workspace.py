from contextlib import closing
import csv
import json
import sqlite3

import pytest

from ml import annotation_workspace as workspace
from ml.dataset_loader import load_labelled_rows
from ml.historical_news import extract, recover


def article(number, title=None):
    return {
        "recordType":"NEWS", "source":{"name":"TechCrunch AI","url":f"https://example.invalid/{number}"},
        "content":{"title":title or f"Article number {number}", "text":"An observed description"},
        "collectedAt":"2026-10-20T00:00:00Z",
    }


def test_conversion_preserves_unknowns_and_duplicate_provenance():
    a=article(1,"First   headline")
    a["source"]["url"]+="?utm_source=x"
    duplicate={"headline":"Alternative","url":"https://example.invalid/1#anchor","relevance_label":"1"}
    rejected={"url":"https://example.invalid/2","description":"No headline"}
    rows,report=recover([("new.json",[a]),("old.csv",[duplicate,rejected])],["https://example.invalid/1"])
    assert report["valid_unique"]==1 and report["additional_unique"]==0
    assert rows[0]["content"]["title"]=="First headline"
    assert rows[0]["content"]["published_date"] is None
    assert len(rows[0]["historical_provenance"])==2
    assert "relevance_label" not in rows[0]
    assert [x["reason"] for x in report["issues"]]==["duplicate_url","missing_title_or_url"]
    assert extract({"title":"Known title","published_date":"2024-02-30"})["content"]["published_date"] is None


def test_group_reservation_hints_and_append_only_history(tmp_path):
    path=tmp_path/"workspace.sqlite"
    articles=[article(1,"Shared story"),article(2,"Shared story"),article(3)]
    reserve={"canonical_url":"https://example.invalid/1","evaluation_role":workspace.HOLDOUT,
             "label_provenance":"HUMAN_VERIFIED"}
    workspace.initialize(path,articles,[reserve])
    with closing(workspace.open_workspace(path)) as conn:
        rows={r["canonical_url"]:r for r in workspace.articles(conn)}
        first=rows["https://example.invalid/1"]["article_id"]
        related=rows["https://example.invalid/2"]["article_id"]
        last=rows["https://example.invalid/3"]["article_id"]
        with pytest.raises(ValueError,match="explicit human"):
            workspace.annotate(conn,first,"1",workspace.HOLDOUT,"reviewer",verified=False)
        with pytest.raises(ValueError,match="another cohort"):
            workspace.annotate(conn,related,"1",workspace.TRAIN,"reviewer",verified=True)
        workspace.annotate(conn,first,"1",workspace.HOLDOUT,"reviewer",verified=True)
        workspace.annotate(conn,last,"0",workspace.TRAIN,"reviewer",verified=True)
        workspace.annotate(conn,last,"uncertain",workspace.TRAIN,"reviewer",verified=True)
        assert workspace.progress(conn)["uncertain"]==1
        assert workspace.export_training(conn,tmp_path/"training.csv")==0
        out=tmp_path/"queue.json"
        workspace.queue(conn,out,[{"article_id":related,"suggested_relevance_label":"1"}])
        hint=next(r for r in json.loads(out.read_bytes()) if r["article_id"]==related)
        assert hint["unverified_suggestion"]=="1" and hint["relevance_label"]==""
        assert conn.execute("SELECT count(*) FROM annotation_events").fetchone()[0]==3
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            with conn:
                conn.execute("DELETE FROM annotation_events")


def test_snapshot_seals_records_and_version(tmp_path,monkeypatch):
    monkeypatch.setattr(workspace,"MIN_EVALUATION_PER_CLASS",1)
    path=tmp_path/"workspace.sqlite"
    workspace.initialize(path,[article(1),article(2),article(3)])
    with closing(workspace.open_workspace(path)) as conn:
        first,second,third=list(workspace.articles(conn))
        for row,label,role in ((first,"0",workspace.HOLDOUT),(second,"1",workspace.HOLDOUT),(third,"1",workspace.TRAIN)):
            workspace.annotate(conn,row["article_id"],label,role,"reviewer",verified=True)
        assert workspace.freeze(conn)==1
        frozen=workspace.snapshot(conn,1)
        assert len(frozen["records"])==2
        assert all(r["annotation_role"]==workspace.HOLDOUT for r in frozen["records"])
        workspace.annotate(conn,first["article_id"],"uncertain",workspace.HOLDOUT,"reviewer",verified=True)
        assert workspace.snapshot(conn,1)==frozen
        with pytest.raises(ValueError,match="held-out groups"):
            workspace.freeze(conn)
        with pytest.raises(sqlite3.IntegrityError,match="immutable"):
            with conn:
                conn.execute("INSERT OR REPLACE INTO evaluation_snapshots VALUES (1, 'x', 'x', '[]')")


def test_training_loader_excludes_reserved_related_rows_and_provisional_labels(tmp_path):
    path=tmp_path/"mixed.csv"
    fields=["headline","description","canonical_url","relevance_label","annotation_role","label_provenance","event_id"]
    rows=[
        ["Held","text","https://example.invalid/a","0",workspace.HOLDOUT,"HUMAN_VERIFIED","event"],
        ["Related","text","https://example.invalid/b","0",workspace.TRAIN,"HUMAN_VERIFIED","event"],
        ["AI","text","https://example.invalid/c","1",workspace.TRAIN,"AI_GENERATED_PROVISIONAL",""],
        ["Human","text","https://example.invalid/d","1",workspace.TRAIN,"HUMAN_VERIFIED",""],
    ]
    with path.open("w",newline="") as file:
        writer=csv.writer(file)
        writer.writerow(fields)
        writer.writerows(rows)
    data=load_labelled_rows(str(path))
    assert len(data["excluded"])==3
    assert [row["headline"] for row in data["trainable"]]==["Human"]
