"""Bounded local domain views and opt-in read-only database monitoring."""

from contextlib import closing
import json
import os
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy import text

from annotation_app import workspace_path
from dashboard_data import read_csv
from ml.annotation_workspace import articles, open_workspace, progress
from ml.versioned_training import readiness


DOMAIN_COLUMNS = {
    "Startup Intelligence": ("startups","content.entityName",("content.data.industry","content.data.country",
                            "content.data.location","content.data.funding","source.name")),
    "Product Intelligence": ("products","content.productName",("content.category","content.pricingModel","content.startupName","content.launch_date","collectedAt")),
    "Research Intelligence": ("research_papers","content.title",("content.topic","content.authors","content.published_date")),
    "Job Intelligence": ("jobs","content.company",("content.role_family","content.location","content.skills","content.date")),
}


@st.cache_data(ttl=60,show_spinner=False)
def domains(root):
    return {name:read_csv(Path(root)/"data"/f"export_{name}.csv")
            for name in ("news","startups","products","research_papers","jobs")}


def overview(root):
    frames=domains(root)
    summary = Path(root)/"data/ml/backfill/summary.json"
    if summary.is_file():
        report = json.loads(summary.read_text(encoding="utf-8"))
        with st.expander("Historical news collection", expanded=True):
            snapshot = summary.with_name("production_inventory.json")
            if snapshot.is_file():
                inventory = json.loads(snapshot.read_text(encoding="utf-8"))
                counts = inventory["domain_counts"]
                st.progress(min(1.0, inventory["local_articles"]/report["target"]),
                            text=f'Local annotation corpus: {inventory["local_articles"]:,} / {report["target"]:,}')
                st.write(f'Production snapshot: {counts["news_articles"]:,} news articles '
                         f'and {sum(counts.values()):,} domain records.')
                st.caption(f'As of {inventory["as_of"]} | Production human annotation events: '
                           f'{inventory["annotations"]:,} | Prediction rows: {inventory["predictions"]:,}')
                st.write("Production news by publisher and publication month")
            else:
                inventory = report
                st.progress(min(1.0, report["total"]/report["target"]),
                            text=f'{report["total"]:,} / {report["target"]:,} including staging')
                st.write("Staged news by publisher and publication month")
            st.bar_chart(pd.Series(inventory["publishers"], name="Articles"))
            st.line_chart(pd.Series(inventory["months"], name="Articles").sort_index())
            st.caption(f'{report["new"]:,} selected from {report["collected"]:,} archive posts')
            st.write("Exclusions and quality checks", report["issues"])
    columns=st.columns(5)
    for col,(name,frame) in zip(columns,frames.items()):
        col.metric(name.replace("_"," ").title(),len(frame))
    st.metric("Total rows in original local exports",sum(len(f) for f in frames.values()))
    if os.getenv("NEWSLENS_DASHBOARD_DB") == "1":
        report = monitoring()
        if report is not None:
            counts = report["inventory"]
            st.caption(f"Connected database: {sum(counts.values()):,} domain rows, "
                       f"including {counts['news_articles']:,} news articles. "
                       "Local exports reflect their last pipeline run.")
        else:
            st.info("Database counts are unavailable. Local export counts are shown.")
    freshness={}
    for name,frame in frames.items():
        if "collectedAt" in frame:
            dates=pd.to_datetime(frame["collectedAt"],errors="coerce",utc=True)
            if dates.notna().any():
                freshness[name]=dates.max().strftime("%Y-%m-%d %H:%M UTC")
    if freshness:
        st.write("Latest recorded collection by domain")
        st.dataframe([{"Domain":name,"Collected":stamp} for name,stamp in freshness.items()],hide_index=True)


def domain_page(root,page):
    name,identity,dimensions=DOMAIN_COLUMNS[page]
    frame=domains(root)[name]
    st.header(page)
    if frame.empty:
        st.info("No local export is available for this domain.")
        return
    query=st.text_input("Search exported fields").strip()
    if query:
        frame=frame[frame.apply(lambda col: col.str.contains(query,case=False,regex=False)).any(axis=1)]
    cats=[field for field in dimensions if field in frame and frame[field].ne("").any()]
    if cats:
        field=st.selectbox("Distribution or trend",cats,format_func=lambda value:value.split(".")[-1])
        values=frame[field].replace("",pd.NA).dropna()
        label=field.split(".")[-1]
        if label in {"collectedAt","published_date","date","launch_date"}:
            months=pd.to_datetime(values,errors="coerce",utc=True).dropna().dt.strftime("%Y-%m")
            st.bar_chart(months.value_counts().sort_index())
            if label=="collectedAt":
                st.caption("Collection dates are available. Product launch dates are absent from this export.")
        else:
            st.bar_chart(values.value_counts().head(15))
        if values.empty:
            st.info("No values are present for this field in the filtered export.")
    if not cats:
        st.info("No category, geography, or time fields are present in this export.")
    fields=[field for field in (identity,*dimensions,"source.name","source.url") if field in frame]
    st.caption(f"{len(frame):,} matching records")
    page_num=st.number_input("Page",min_value=1,max_value=max(1,(len(frame)+49)//50),step=1)
    st.dataframe(frame.loc[:,list(dict.fromkeys(fields))].iloc[(page_num-1)*50:page_num*50],hide_index=True)


@st.cache_data(ttl=180,show_spinner=False)
def monitoring():
    from db.connection import get_engine
    from db.repository import CollectionRepository
    from main import load_local_storage_config

    try:
        load_local_storage_config(Path(__file__).resolve().parents[1]/".env")
        with get_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            runs=conn.execute(text("""
                SELECT started_at,finished_at,status,feeds_successful,feeds_failed,articles_new,duplicates_removed,errors
                FROM collection_runs ORDER BY started_at DESC LIMIT 20
            """)).mappings().all()
            feeds=conn.execute(text("""
                SELECT feed_id,attempt_count,successful_attempts,partial_attempts,failed_attempts,
                       records_collected,last_collection_at,success_rate
                FROM v_source_collection_performance ORDER BY last_collection_at DESC NULLS LAST LIMIT 50
            """)).mappings().all()
            inventory = CollectionRepository(conn).record_counts()
        return {"runs":[dict(x) for x in runs],"feeds":[dict(x) for x in feeds],"inventory":inventory}
    except Exception:
        return None


def render_monitoring():
    st.header("Pipeline monitoring")
    if os.getenv("NEWSLENS_DASHBOARD_DB")!="1":
        st.info("Database monitoring is off. Set NEWSLENS_DASHBOARD_DB=1 for cached read-only telemetry.")
        return
    report=monitoring()
    if report is None:
        st.warning("Database telemetry is unavailable. Check the local connection settings.")
        return
    st.success("Database connection verified. Results cache for 3 minutes.")
    for key,title in (("runs","Recent collection runs"),("feeds","Source performance")):
        st.subheader(title)
        if report[key]:
            st.dataframe(report[key],hide_index=True)
        else:
            st.info(f"No {title.lower()} have been recorded.")



@st.cache_data(ttl=180,show_spinner=False)
def recent_predictions(run_id):
    from db.connection import get_engine
    from main import load_local_storage_config

    try:
        load_local_storage_config(Path(__file__).resolve().parents[1]/".env")
        with get_engine().connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            result=conn.execute(text("""
                SELECT a.headline, p.predicted_label, p.predicted_at, p.confidence
                FROM article_predictions p JOIN news_articles a USING (article_id)
                WHERE p.model_run_id=:run_id AND NOT a.is_deleted
                ORDER BY p.predicted_at DESC, p.prediction_id DESC LIMIT 200
            """), {"run_id":run_id})
            rows = [dict(row) for row in result.mappings()]
            eligible, predicted = conn.execute(text("""
                SELECT count(*), count(p.article_id)
                FROM news_articles a
                LEFT JOIN article_predictions p
                  ON p.article_id=a.article_id AND p.model_run_id=:run_id
                WHERE NOT a.is_deleted
            """), {"run_id":run_id}).one()
            return {"rows":rows, "eligible":eligible, "predicted":predicted}
    except Exception:
        return None


def render_prediction_sample(run_id):
    if os.getenv("NEWSLENS_DASHBOARD_PREDICTIONS")!="1":
        return
    st.subheader("Recent validated predictions")
    sample=recent_predictions(run_id)
    if sample is None:
        st.info("Prediction rows are unavailable to the configured reader.")
    else:
        st.metric("Prediction coverage", f"{sample['predicted']:,} / {sample['eligible']:,} active articles")
        if not sample["rows"]:
            st.info("This model has no stored predictions.")
            return
        frame=pd.DataFrame(sample["rows"])
        st.caption("Up to 200 recent predictions from the selected model run.")
        st.bar_chart(frame["predicted_label"].map({0:"Not Relevant",1:"AI Relevant"}).value_counts())
        st.dataframe(frame,hide_index=True)


def ml_intelligence(root):
    st.header("ML intelligence")
    path=workspace_path()
    if path.is_file():
        with closing(open_workspace(path)) as conn:
            stats=progress(conn)
            state=readiness(list(articles(conn)))
        st.write(f"{stats['unlabeled']} unreviewed · {stats['uncertain']} uncertain · {stats['reserved_held_out']} reserved for held-out review")
        st.write({"Verified training":stats["training"],"Verified held-out":stats["held_out"]})
        st.info(state["message"])
        st.caption(f"Reviewed {stats['total']-stats['unlabeled']:,} of {stats['total']:,}. "
                   f"Optional extended targets: {sum(stats['training'].values()):,} / 1,000 training rows "
                   f"and {sum(state['groups'].values())} / 200 independent held-out groups. "
                   "Aim for both classes across publishers and dates.")
    else:
        st.info("The annotation workspace has not been initialized.")
    manifests=sorted((Path(root)/"data/ml/runs").glob("*/manifest.json"),key=lambda p:p.stat().st_mtime,reverse=True)
    if not manifests:
        st.caption("Verified prediction coverage is unavailable until a verified run exists.")
        st.info("No validated model run is available. Provisional artifacts remain available in the model lab.")
        return
    selected=st.selectbox("Verified model version",manifests,format_func=lambda p:p.parent.name)
    run=json.loads(selected.read_text(encoding="utf-8"))
    if run.get("status")!="human_verified":
        st.warning("The selected manifest is not a verified run.")
        return
    st.write(f"Selected model: {run['selected_model']} · held-out snapshot {run['snapshot_version']}")
    st.caption(f"Version {run['version']} · {run['training_rows']} training rows · "
               f"{run['held_out_rows']} held-out rows · completed {run['completed_at']}")
    st.subheader("Development comparison")
    fields=("accuracy","relevant_precision","relevant_recall","relevant_f1","macro_f1")
    st.dataframe([{"model":name,"development_fit_seconds":result.get("development_fit_seconds"),
                   "refit_seconds":result.get("refit_seconds"),**{k:result["development"][k] for k in fields}}
                  for name,result in run["models"].items()],hide_index=True)
    with st.expander("Development confusion matrices"):
        for name, entry in run["models"].items():
            matrix = entry["development"]["confusion_matrix"]
            st.caption(name)
            st.dataframe(pd.DataFrame(matrix["matrix"], index=matrix["labels"], columns=matrix["labels"]))
    st.subheader("Frozen held-out evaluation - selected model only")
    result=run["models"][run["selected_model"]]["held_out"]
    st.write({k:result[k] for k in fields})
    matrix=result["confusion_matrix"]
    st.dataframe(pd.DataFrame(matrix["matrix"],index=matrix["labels"],columns=matrix["labels"]))
    local = selected.with_name("local_predictions.json")
    if local.is_file():
        payload = json.loads(local.read_text(encoding="utf-8"))
        if payload["model_version"] == run["version"] and payload.get("failures"):
            st.warning(f"{len(payload['failures']):,} articles lack predictions. See the run's failure list.")
        if payload["model_version"] == run["version"] and payload["predictions"]:
            st.subheader("Local predictions across the corpus")
            if path.is_file():
                st.caption(f"Predicted {len(payload['predictions']):,} articles in this run. Current workspace size {stats['total']:,}.")
            st.caption("Includes training articles. This distribution does not measure accuracy.")
            st.bar_chart(pd.DataFrame(payload["predictions"])["predicted_label"].map(
                {0: "Not relevant", 1: "AI relevant"}).value_counts())
    render_prediction_sample(run["models"][run["selected_model"]]["model_run_id"])
