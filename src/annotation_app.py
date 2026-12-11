"""Streamlit reviewer for the local append-only annotation workspace."""

from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

import streamlit as st

from ml.annotation_workspace import HOLDOUT, TRAIN, annotate, articles, open_workspace, progress
from ml.historical_news import read_source
from ml.review_queue import pending_batch, reserve_groups, review_order, uncertainty_order
from ml.versioned_training import readiness
from inspect import signature
from subprocess import CalledProcessError


ROOT = Path(__file__).resolve().parents[1]


def workspace_path():
    value = Path(os.getenv("NEWSLENS_ANNOTATION_WORKSPACE") or "data/ml/workspace/annotations.sqlite")
    return ROOT / value


def move(conn, key, article_id):
    with conn:
        conn.execute("CREATE TABLE IF NOT EXISTS review_position (reviewer_cohort TEXT PRIMARY KEY, article_id TEXT NOT NULL)")
        conn.execute("INSERT INTO review_position VALUES (?, ?) ON CONFLICT(reviewer_cohort) "
                     "DO UPDATE SET article_id=excluded.article_id", (key,article_id))
    st.rerun()


def render(default_role=None):
    st.header("Human annotation")
    path=workspace_path()
    if not path.is_file():
        st.info("Initialize an annotation workspace before reviewing articles. See the historical news workflow guide.")
        return
    role=default_role or st.radio("Cohort", [TRAIN,HOLDOUT], format_func=lambda value:
                                  "Training" if value==TRAIN else "Held-out", horizontal=True)
    reviewer=st.text_input("Annotator ID", value="local-reviewer", key=f"reviewer_{role}").strip()
    only_pending=st.toggle("Unreviewed only", value=True, key=f"pending_{role}")
    if not reviewer:
        st.info("Enter an annotator ID to resume your review.")
        return
    key=f"{reviewer}:{role}"
    with closing(open_workspace(path)) as conn:
        stats=progress(conn)
        for col,(title,value) in zip(st.columns(4),[
            ("Articles",stats["total"]),("Unreviewed",stats["unlabeled"]),
            ("Uncertain",stats["uncertain"]),("Held-out reservations",stats["reserved_held_out"]),
        ]):
            col.metric(title,value)
        st.caption(f"Verified training: {stats['training'].get('1',0)} relevant · "
                   f"{stats['training'].get('0',0)} not relevant. Held-out: "
                   f"{stats['held_out'].get('1',0)} relevant · {stats['held_out'].get('0',0)} not relevant.")
        corpus = list(articles(conn))
        state = readiness(corpus)
        st.info(state["message"])
        if role == HOLDOUT:
            reserved = {r["group_id"] for r in corpus if r["annotation_role"] == HOLDOUT}
            pending_groups = {r["group_id"] for r in corpus if r["annotation_role"] == HOLDOUT
                              and not r["relevance_label"]}
            decided = {r["group_id"] for r in corpus if r["annotation_role"] == HOLDOUT
                       and r["relevance_label"] in ("0", "1")}
            deficit = state["held_needed"] - len(pending_groups - decided)
            if deficit > 0 and st.button(f"Reserve {deficit} additional independent groups"):
                if reserve_groups(conn, corpus, len(reserved) + deficit):
                    st.rerun()
                st.warning("No additional eligible groups. Revisit uncertain held-out decisions.")
        hints = {}
        show = role == TRAIN and st.checkbox("Show archived AI hint", value=True)
        if show:
            local = path.parent / "archived-suggestions.csv"
            source = os.getenv("NEWSLENS_ANNOTATION_SUGGESTIONS") or (str(local) if local.is_file() else None)
            if source:
                try:
                    hints = {x["article_id"]: x for x in read_source(source) if x.get("article_id")}
                except (OSError, ValueError, CalledProcessError):
                    st.warning("Archived suggestions unavailable. Manual review is still available.")
        if only_pending:
            pending = pending_batch(corpus, role, hints, len(corpus))
            if role == TRAIN and state["ready"]:
                runs = sorted((path.parent.parent/"runs").glob("*/local_predictions.json"),
                              key=lambda file: file.stat().st_mtime, reverse=True)
                if runs and st.toggle("Prioritize uncertain verified-model predictions", value=True):
                    manifest = json.loads(runs[0].with_name("manifest.json").read_text(encoding="utf-8"))
                    predictions = json.loads(runs[0].read_text(encoding="utf-8"))
                    if manifest["status"] == "human_verified" and manifest["version"] == predictions["model_version"]:
                        pending = uncertainty_order(pending, predictions["predictions"])
            skipped = st.session_state.setdefault(f"skipped_{key}", set())
            pending.sort(key=lambda item: item["article_id"] in skipped)
            rows = pending[:state["training_needed"] or 100] if role == TRAIN else pending
        else:
            rows = review_order(r for r in corpus if r["annotation_role"] in
                                ((HOLDOUT,) if role == HOLDOUT else (None, TRAIN)))
        if not rows:
            st.info("No articles match the current review filter.")
            return
        pos=None
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name='review_position'").fetchone():
            pos=conn.execute("SELECT article_id FROM review_position WHERE reviewer_cohort=?",(key,)).fetchone()
        index=next((i for i,row in enumerate(rows) if pos and row["article_id"]==pos["article_id"]),0)
        row=rows[index]
        article_id=row["article_id"]
        st.progress((index+1)/len(rows),text=f"Article {index+1} of {len(rows)}")
        st.subheader(row["headline"])
        st.write(row["description"] or "No description recorded.")
        st.caption(f"{row['publisher'] or 'Unknown publisher'} · {row['published_at'] or 'Publication date unavailable'}")
        if row["canonical_url"].startswith(("https://","http://")):
            st.link_button("Open source article",row["canonical_url"])
        labels = {"1": "AI relevant", "0": "Not relevant", "uncertain": "Uncertain"}
        hint = hints.get(article_id, {})
        suggested = hint.get("suggested_relevance_label")
        if show:
            st.write(f"Unverified AI suggestion: {labels.get(suggested, 'Unavailable')}")
            reason = hint.get("explanation") or hint.get("reason")
            if reason:
                st.caption(reason)
        prior=[dict(event) for event in conn.execute(
            "SELECT label,annotator_id,notes,created_at FROM annotation_events "
            "WHERE article_id=? ORDER BY annotation_id DESC",(article_id,))]
        if prior:
            with st.expander("Correction history"):
                st.dataframe(prior,hide_index=True)
        notes = st.text_input("Optional review notes", key=f"notes_{role}_{article_id}")
        st.caption("Each decision immediately saves your human review. Use Skip to leave it unanswered.")
        columns = st.columns(3)
        for column, (label, title), shortcut in zip(columns, labels.items(), ("1", "0", "U")):
            action = "Confirm" if suggested == label else "Correct to" if suggested in labels else "Save"
            options = {"shortcut": shortcut} if "shortcut" in signature(st.button).parameters else {}
            if column.button(f"{action} - {title}", key=f"{role}_{article_id}_{label}", **options):
                try:
                    annotate(conn, article_id, label, role, reviewer, verified=True,
                             notes=notes, guideline_version="v1")
                except (ValueError, sqlite3.Error) as error:
                    st.error(str(error))
                else:
                    move(conn, key, rows[(index+1)%len(rows)]["article_id"])
        prev,next_col,skip=st.columns(3)
        if prev.button("Previous",disabled=index==0):
            move(conn,key,rows[index-1]["article_id"])
        if next_col.button("Next",disabled=index==len(rows)-1):
            move(conn,key,rows[index+1]["article_id"])
        if skip.button("Skip"):
            if only_pending and len(pending) > 1:
                skipped.add(article_id)
                if all(item["article_id"] in skipped for item in pending):
                    skipped.clear()
                move(conn, key, pending[(index+1)%len(pending)]["article_id"])
            move(conn,key,rows[(index+1)%len(rows)]["article_id"])


if __name__=="__main__":
    st.set_page_config(page_title="NewsLens annotation", layout="centered")
    render()
