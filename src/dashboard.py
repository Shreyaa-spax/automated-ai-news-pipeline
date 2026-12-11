"""Streamlit academic dashboard for the existing NewsLens ML project."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import joblib
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from dashboard_data import (  # noqa: E402
    filter_article_frame,
    evaluation_metric_frame,
    get_model_states,
    label_provenance_frame,
    load_dashboard_data,
    load_evaluation_comparison,
    load_latest_collection_report,
    load_valid_evaluation_report,
    missing_field_frame,
    paginate_frame,
    publication_trend_frame,
    publisher_count_frame,
    safe_predict,
    sort_article_frame,
)
from ml.labels import normalize_label  # noqa: E402
from ml.models import MODEL_CONFIGS, TFIDF_PARAMS  # noqa: E402

st.set_page_config(page_title="NewsLens ML", page_icon="🗞️", layout="wide")
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@500;600;700;800&display=swap');
:root { --ink:#19273c; --muted:#627187; --line:#e4eaf1; --blue:#315f99; --mint:#dff3ed; --panel:#ffffff; }
html, body, [class*="css"] { font-family:'DM Sans',sans-serif; color:var(--ink); }
body { background:#f6f8fb; }
h1,h2,h3 { font-family:'Manrope',sans-serif; letter-spacing:-.025em; }
.hero { padding:2.2rem 2.4rem; border-radius:22px; background:linear-gradient(120deg,#eef4fb,#e3f4ef); border:1px solid #dfe8ef; margin-bottom:1.5rem; box-shadow:0 10px 30px rgba(37,68,104,.05); }
.hero-kicker { text-transform:uppercase; letter-spacing:.14em; font-size:.72rem; font-weight:700; color:#52708e; }
.hero h1 { font-size:2.55rem; margin:.45rem 0; }
.hero p { max-width:850px; color:#52647a; font-size:1.06rem; margin:0; }
.source-note { color:#718096; font-size:.84rem; }
[data-testid="stMetric"] { background:var(--panel); border:1px solid var(--line); padding:16px 18px; border-radius:16px; box-shadow:0 4px 14px rgba(33,54,78,.035); }
div[data-testid="stSidebar"] { border-right:1px solid var(--line); }
.chart-card { background:#fff; border:1px solid var(--line); border-radius:16px; padding:12px 14px; }
.section-note { color:#627187; font-size:.9rem; margin-top:-.4rem; }
@media (max-width: 760px) { .hero { padding:1.4rem; } .hero h1 { font-size:2rem; } }
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=30, show_spinner=False)
def dashboard_data():
    return load_dashboard_data(ROOT)


PLOT_CONFIG = {"displayModeBar": False, "responsive": True}
PLOT_COLORS = ["#4c83d7", "#46a68d", "#e5a744", "#8c6bd6", "#e17878"]


def show_plot(fig, *, height=340, key=None):
    fig.update_layout(
        height=height, margin=dict(l=12, r=14, t=34, b=16),
        font=dict(family="DM Sans, sans-serif", color="#34445b"),
        paper_bgcolor="rgba(255,255,255,0)", plot_bgcolor="rgba(255,255,255,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
    )
    st.plotly_chart(fig, width="stretch", config=PLOT_CONFIG, key=key)


data = dashboard_data()
stats = data["stats"]
from dashboard_operations import DOMAIN_COLUMNS, domain_page, ml_intelligence, overview, render_monitoring

PAGES = ["Home", "Dataset Explorer", "Article Verification", "Evaluation Review", "ML Model Lab", "Article Prediction", "Pipeline Demonstration", "Evaluation"]
PAGES += [*DOMAIN_COLUMNS, "Pipeline Monitoring", "ML Intelligence"]
if st.session_state.get("navigate_to") in PAGES:
    st.session_state["active_page"] = st.session_state.pop("navigate_to")
with st.sidebar:
    st.markdown("## 🗞️ NewsLens ML")
    page = st.radio("Project pages", PAGES, label_visibility="collapsed", key="active_page")
    if st.button("Refresh project data", use_container_width=True):
        dashboard_data.clear()
        st.rerun()
    st.divider()
    st.caption("College project dashboard")
    st.caption("Project data and annotation tools")


def hero(kicker, title, description):
    st.markdown(f'<div class="hero"><div class="hero-kicker">{kicker}</div><h1>{title}</h1><p>{description}</p></div>', unsafe_allow_html=True)


def progress_status():
    st.markdown("### Project progress")
    human_reviewed = stats["training_annotation_counts"]["reviewed"]
    steps = [
        ("Article collection", stats["queue_rows"] > 0, f'{stats["queue_rows"]} candidate articles'),
        ("Human annotation", human_reviewed > 0, f'{human_reviewed} training articles reviewed'),
        ("Held-out evaluation", stats["human_verified_rows"] > 0, f'{stats["human_verified_rows"]} verified labels'),
        ("Model artifacts", any(x["trained"] for x in data["model_states"]), f'{sum(x["trained"] for x in data["model_states"])} trained models'),
    ]
    cols = st.columns(len(steps))
    for col, (label, done, detail) in zip(cols, steps):
        col.metric(label, "Ready" if done else "Pending", detail)
    progress_frame = pd.DataFrame({"milestone": [step[0] for step in steps], "available": [100 if step[1] else 0 for step in steps]})
    fig = px.bar(progress_frame, x="available", y="milestone", orientation="h", range_x=[0, 100],
                 color="available", color_continuous_scale=["#e5a744", "#46a68d"],
                 labels={"available": "Status (0 = pending, 100 = available)", "milestone": "Project milestone"},
                 title="Project milestone availability")
    fig.update_layout(showlegend=False, coloraxis_showscale=False)
    show_plot(fig, height=270, key="home_progress_chart")


if page == "Home":
    hero("AI & business news intelligence", "NewsLens ML", "An academic demonstration of a real news collection pipeline and a carefully separated relevance-classification experiment.")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Candidate articles", f'{stats["queue_rows"]:,}')
    c2.metric("Publishers", stats["publishers"])
    c3.metric("AI suggestions", f'{stats["suggestion_rows"]:,}', "Unverified")
    c4.metric("Provisional training rows", f'{stats["provisional_rows"]:,}', "AI-suggestion-derived")
    c5.metric("Human evaluation labels", stats["human_verified_rows"], "Held out")
    st.markdown("### How the project works")
    st.markdown("**Collect** news from RSS feeds → **normalize and deduplicate** records → optionally apply TF-IDF classification → preserve the existing data and export workflow. Human review supports a separate, held-out evaluation path.")
    overview(ROOT)
    progress_status()
    st.info("AI-generated suggestions and provisional training labels are not human ground truth. This dashboard keeps these sources separate throughout.")
    publisher_data = publisher_count_frame(data["articles"])
    trend = publication_trend_frame(data["articles"])
    provenance = label_provenance_frame(stats)
    left, right = st.columns(2)
    if publisher_data.empty:
        left.info("Publisher chart unavailable: publisher data is missing.")
    else:
        fig = px.bar(publisher_data, x="articles", y="publisher", orientation="h", color="articles",
                     color_continuous_scale="Blues", labels={"articles": "Articles", "publisher": "Publisher"}, title="Articles per publisher")
        fig.update_layout(yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False)
        show_plot(fig, height=max(360, 25 * len(publisher_data)), key="home_publisher_chart")
    if trend.empty:
        right.info("Publication trend unavailable: no usable publication dates are present.")
    else:
        fig = px.line(trend, x="month", y="articles", markers=True, labels={"month": "Publication month", "articles": "Articles"}, title="Publication-date trend")
        show_plot(fig, key="home_publication_trend")
    fig = px.bar(provenance, x="population", y="articles", color="population", color_discrete_sequence=PLOT_COLORS,
                 labels={"population": "Label population", "articles": "Rows"}, title="Label provenance populations")
    fig.update_layout(showlegend=False, xaxis_tickangle=-15)
    show_plot(fig, height=330, key="home_provenance_chart")
    st.caption("These bars count different populations: suggestions, provisional training rows, human training annotations, and held-out human evaluation labels. They are not interchangeable totals.")
    st.markdown("### Explore the dashboard")
    nav_cols = st.columns(4)
    for col, destination in zip(nav_cols, PAGES[1:5]):
        col.button(destination, key=f"home_nav_{destination}", use_container_width=True, on_click=lambda target=destination: st.session_state.update(navigate_to=target))
    nav_cols = st.columns(3)
    for col, destination in zip(nav_cols, PAGES[5:]):
        col.button(destination, key=f"home_nav_{destination}", use_container_width=True, on_click=lambda target=destination: st.session_state.update(navigate_to=target))
    with st.expander("Current data sources"):
        st.write(f'Queue: `data/ml/annotation_queue.csv` · suggestions: `data/ml/annotation_queue_with_suggestions.csv` · audit: `data/ml/label_quality_audit.csv` · provisional rows: `data/ml/provisional_training.csv`')

elif page in DOMAIN_COLUMNS:
    domain_page(ROOT,page)


elif page == "Pipeline Monitoring":
    render_monitoring()


elif page == "ML Intelligence":
    ml_intelligence(ROOT)


elif page == "Dataset Explorer":
    hero("Browse the real project data", "Dataset Explorer", "Inspect the collected article queue, publisher coverage, missing fields, and label provenance.")
    frame = data["articles"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Articles", stats["queue_rows"])
    c2.metric("Unique URLs", stats["unique_urls"])
    c3.metric("Publishers", stats["publishers"])
    c4.metric("Human labels", stats["training_annotation_counts"]["reviewed"])
    tabs = st.tabs(["Articles", "Publishers", "Label provenance", "Data quality"])
    with tabs[0]:
        if frame.empty:
            st.warning("The annotation queue is not present yet.")
        else:
            publishers = sorted(x for x in frame["publisher"].unique() if x)
            selected = st.multiselect("Filter publishers", publishers, default=publishers)
            source_filter = st.multiselect("Label source", sorted(frame["label_source"].unique()), default=sorted(frame["label_source"].unique()))
            search = st.text_input("Search headline, description, publisher, URL, or article ID", key="explorer_search")
            filtered = filter_article_frame(frame, search, selected, source_filter)
            if "published_at" in filtered:
                parsed_dates = pd.to_datetime(filtered["published_at"], errors="coerce", utc=True).dropna()
                if not parsed_dates.empty:
                    low, high = parsed_dates.min().date(), parsed_dates.max().date()
                    selected_dates = st.date_input("Publication date range", value=(low, high), min_value=low, max_value=high, key="explorer_date_range")
                    if isinstance(selected_dates, tuple) and len(selected_dates) == 2:
                        parsed = pd.to_datetime(filtered["published_at"], errors="coerce", utc=True)
                        mask = parsed.dt.date.between(selected_dates[0], selected_dates[1]) | parsed.isna()
                        filtered = filtered[mask]
            sortable = [c for c in ("headline", "publisher", "published_at", "display_human_label", "suggested_relevance_label", "suggestion_confidence") if c in filtered]
            sort_col, sort_direction = st.columns([2, 1])
            sort_by = sort_col.selectbox("Sort by", sortable, key="explorer_sort") if sortable else None
            ascending = sort_direction.selectbox("Order", ["Ascending", "Descending"], key="explorer_order") == "Ascending"
            if sort_by:
                filtered = sort_article_frame(filtered, sort_by, ascending)
            page_size = st.selectbox("Rows per page", [10, 25, 50, 100], index=1, key="explorer_page_size")
            page, last_page = paginate_frame(filtered, st.session_state.get("explorer_page", 0), page_size)
            st.session_state["explorer_page"] = min(st.session_state.get("explorer_page", 0), last_page)
            pleft, pmid, pright = st.columns([1, 3, 1])
            if pleft.button("Previous", disabled=st.session_state["explorer_page"] <= 0, key="explorer_previous"):
                st.session_state["explorer_page"] -= 1
                st.rerun()
            pmid.caption(f"{len(filtered):,} matches · page {st.session_state['explorer_page'] + 1} of {last_page + 1}")
            if pright.button("Next", disabled=st.session_state["explorer_page"] >= last_page, key="explorer_next"):
                st.session_state["explorer_page"] += 1
                st.rerun()
            columns = [c for c in ("headline", "description", "publisher", "published_at", "display_human_label", "suggested_relevance_label", "suggestion_confidence", "label_source", "canonical_url") if c in filtered]
            st.dataframe(page[columns], width="stretch", hide_index=True, height=440)
            st.download_button("Download filtered articles (CSV)", filtered.to_csv(index=False).encode("utf-8-sig"), "newslens_filtered_articles.csv", "text/csv")
            st.caption(f"Showing {len(page):,} of {len(filtered):,} matching {len(frame):,} source articles. A suggested label remains unverified.")
            chart_left, chart_right = st.columns(2)
            filtered_publishers = publisher_count_frame(filtered)
            if filtered_publishers.empty:
                chart_left.info("No publisher counts for the current filters.")
            else:
                fig = px.bar(filtered_publishers, x="articles", y="publisher", orientation="h", color="articles",
                             labels={"articles": "Filtered articles", "publisher": "Publisher"}, title="Publisher coverage (filtered)")
                fig.update_layout(yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False)
                show_plot(fig, height=max(320, 24 * len(filtered_publishers)), key="explorer_publisher_chart")
            filtered_trend = publication_trend_frame(filtered)
            if filtered_trend.empty:
                chart_right.info("No parseable publication dates in the current filtered view.")
            else:
                fig = px.line(filtered_trend, x="month", y="articles", markers=True,
                              labels={"month": "Publication month", "articles": "Filtered articles"}, title="Publication trend (filtered)")
                show_plot(fig, key="explorer_date_chart")
            missing_chart = missing_field_frame(filtered)
            if not missing_chart.empty:
                fig = px.bar(missing_chart, x="field", y="missing", color="missing",
                             labels={"field": "Field", "missing": "Missing articles"}, title="Missing fields (filtered)")
                fig.update_layout(showlegend=False)
                show_plot(fig, height=270, key="explorer_missing_chart")
            if not page.empty:
                article_ids = page["article_id"].astype(str).tolist() if "article_id" in page else []
                if article_ids:
                    chosen_id = st.selectbox("Article details", article_ids, format_func=lambda value: str(page.loc[page["article_id"].astype(str) == value].iloc[0].get("headline", value)))
                    detail = page[page["article_id"].astype(str) == chosen_id].iloc[0]
                    with st.expander("Selected article detail", expanded=True):
                        st.write(detail.get("description", ""))
                        st.caption(f"Publisher: {detail.get('publisher', '')} · Published: {detail.get('published_at', '')}")
                        st.caption(f"Human label: {detail.get('display_human_label', '') or 'Pending'} · AI suggestion (unverified): {detail.get('suggested_relevance_label', '') or 'None'} · source: {detail.get('label_source', '')}")
                        if str(detail.get("canonical_url", "")).startswith(("http://", "https://")):
                            st.link_button("Open article", detail["canonical_url"])
    with tabs[1]:
        if "publisher" in frame and not frame.empty:
            counts = publisher_count_frame(filtered)
            fig = px.bar(counts, x="articles", y="publisher", orientation="h", color="articles", title="Publisher coverage",
                         labels={"articles": "Articles", "publisher": "Publisher"})
            fig.update_layout(yaxis={"categoryorder": "total ascending"}, coloraxis_showscale=False)
            show_plot(fig, height=max(360, 25 * len(counts)), key="explorer_publishers_tab")
    with tabs[2]:
        training_human = stats["training_annotation_counts"]
        rows = pd.DataFrame([
            {"Source": "Human labels in labelled_news.csv", "Rows": stats["labelled_rows"], **stats["labelled"]},
            {"Source": "Human labels in training population (ledger + existing labels)", "Rows": training_human["reviewed"], "relevant": training_human["relevant"], "irrelevant": training_human["irrelevant"], "uncertain": training_human["uncertain"], "blank": training_human["pending"]},
            {"Source": "AI suggestions (unverified)", "Rows": stats["suggestion_rows"], **stats["suggestions"]},
            {"Source": "Provisional training data", "Rows": stats["provisional_rows"], **stats["provisional"]},
            {"Source": "Human evaluation ledger", "Rows": stats["human_verified_rows"], **stats["verified"]},
        ])
        st.dataframe(rows, width="stretch", hide_index=True)
        if not data["suggestions"].empty:
            label_col = "suggested_relevance_label"
            filtered_ids = set(filtered["article_id"].astype(str)) if "article_id" in filtered else set()
            suggestions_plot = data["suggestions"][data["suggestions"].get("article_id", pd.Series(dtype=str)).astype(str).isin(filtered_ids)].copy() if filtered_ids else data["suggestions"].iloc[0:0].copy()
            if suggestions_plot.empty:
                st.info("No AI suggestion rows match the active article filters.")
            else:
                suggestions_plot["Suggested class"] = suggestions_plot[label_col].replace({"1": "Relevant", "0": "Irrelevant", "uncertain": "Uncertain"})
                suggestions_plot = suggestions_plot["Suggested class"].value_counts().rename_axis("Suggested class").reset_index(name="articles")
                fig = px.bar(suggestions_plot, x="Suggested class", y="articles", color="Suggested class", title="AI suggestions (unverified, filtered)", color_discrete_sequence=PLOT_COLORS)
                fig.update_layout(showlegend=False)
                show_plot(fig, height=280, key="explorer_suggestion_provenance")
        st.warning("Suggested labels and provisional labels are distinct from human-verified reference labels.")
    with tabs[3]:
        quality = missing_field_frame(filtered).rename(columns={"field": "Field", "missing": "Missing rows"}) if not frame.empty else pd.DataFrame(columns=["Field", "Missing rows"])
        st.dataframe(quality, width="stretch", hide_index=True)
        fig = px.bar(quality, x="Field", y="Missing rows", color="Missing rows", title="Missing values by field", color_continuous_scale="Oranges")
        fig.update_layout(coloraxis_showscale=False)
        show_plot(fig, height=300, key="explorer_quality_chart")
        st.metric("Rows in historical news export", stats["export_rows"])
        st.caption("Historical export count is shown from data/export_news.csv; the annotation queue is the ML dataset source.")

elif page in {"Article Verification", "Evaluation Review"}:
    from annotation_app import render
    from ml.annotation_workspace import HOLDOUT, TRAIN

    render(TRAIN if page == "Article Verification" else HOLDOUT)


elif page == "ML Model Lab":
    hero("Five shared TF-IDF pipelines", "ML Model Lab", "Each classifier uses a scikit-learn Pipeline so TF-IDF is fitted on training text and applied consistently at prediction time.")
    states = data["model_states"]
    st.markdown("#### Model lifecycle")
    st.dataframe(pd.DataFrame([{"Algorithm": x["display_name"], "Implemented": "Yes", "Trained": "Yes" if x["trained"] else "No", "Saved": "Yes" if x["saved"] else "No", "Evaluated": "Yes" if x["evaluated"] else "No", "Status": x["reason"]} for x in states]), width="stretch", hide_index=True)
    status_frame = pd.DataFrame([{"Model": model["display_name"], "Implemented": 1, "Artifact saved": int(model["saved"]), "Evaluation report": int(model["evaluated"])} for model in states]).melt(id_vars="Model", var_name="Lifecycle state", value_name="Available")
    fig = px.bar(status_frame, x="Model", y="Available", color="Lifecycle state", barmode="group", range_y=[0, 1.15],
                 labels={"Model": "Classifier", "Available": "1 = available", "Lifecycle state": "Project state"}, title="Implementation and artifact status",
                 color_discrete_sequence=PLOT_COLORS)
    fig.update_layout(xaxis_tickangle=-25)
    show_plot(fig, height=340, key="model_status_chart")
    st.markdown("#### What the pipeline does")
    st.markdown("The current vectorizer lowercases text, strips accents, removes English stop words, and creates unigram and bigram TF-IDF features (up to 20,000 features). It learns vocabulary and inverse document frequencies during `fit` on training records only. The classifier then maps the resulting sparse feature vectors to Relevant (1) or Irrelevant (0).")
    selected_model = st.selectbox("Inspect an algorithm", states, format_func=lambda model: model["display_name"], key="model_lab_selection")
    st.markdown(f"### {selected_model['display_name']}")
    st.write(selected_model["notes"])
    st.caption(f'Implemented: yes · Trained: {"yes" if selected_model["trained"] else "no"} · Saved: {"yes" if selected_model["saved"] else "no"} · Evaluated: {"yes" if selected_model["evaluated"] else "no"}')
    if selected_model["trained"]:
        st.code(selected_model["artifact"])
        try:
            payload = joblib.load(selected_model["artifact"])
            fitted_pipeline = payload.get("pipeline") if isinstance(payload, dict) else payload
            with st.expander("Saved pipeline details"):
                st.json({"steps": [name for name, _ in fitted_pipeline.steps], "classifier_parameters": fitted_pipeline.named_steps["clf"].get_params(deep=False), "tfidf_parameters": fitted_pipeline.named_steps["tfidf"].get_params(deep=False)})
        except Exception as exc:
            st.warning(f"Could not inspect this model artifact: {type(exc).__name__}.")
    with st.expander("How the five classifiers differ", expanded=False):
        for model in states:
            st.markdown(f"**{model['display_name']}** — {model['notes']}")
    st.caption(f"Shared TF-IDF parameters: `{TFIDF_PARAMS}`. All training labels are provisional; the saved human evaluation sample contains only 20 examples and is not sufficient to establish broad generalization.")
    report = load_valid_evaluation_report(ROOT)
    if report:
        comparison = load_evaluation_comparison(ROOT)
        if comparison.empty:
            comparison = pd.DataFrame(report.get("comparison", []))
        model_metrics = comparison[comparison["model"] == selected_model["name"]] if "model" in comparison else pd.DataFrame()
        if not model_metrics.empty:
            metric_columns = [(label, key) for label, key in (("Relevant precision", "relevant_precision"), ("Relevant recall", "relevant_recall"), ("Relevant F1", "relevant_f1"), ("Accuracy", "accuracy")) if key in model_metrics]
            metric_cols = st.columns(len(metric_columns))
            for col, (label, key) in zip(metric_cols, metric_columns):
                col.metric(label, f"{float(model_metrics.iloc[0][key]):.3f}")
        if not comparison.empty:
            metric_long = evaluation_metric_frame(comparison)
            if not metric_long.empty:
                fig = px.bar(metric_long, x="model", y="score", color="metric", barmode="group", range_y=[0, 1],
                             labels={"model": "Classifier", "score": "Score", "metric": "Metric"}, title="Human-held-out model comparison",
                             color_discrete_sequence=PLOT_COLORS, hover_data={"score": ":.3f"})
                fig.update_layout(xaxis_tickangle=-20)
                show_plot(fig, height=370, key="model_comparison_chart")
            st.caption("Precision, recall, and F1 refer to the Relevant class. Scores use the saved 20-article human-held-out sample.")
            st.dataframe(comparison, width="stretch", hide_index=True)
        confusion = report.get("models", {}).get(selected_model["name"], {}).get("confusion_matrix", {}).get("matrix")
        if confusion:
            fig = px.imshow(confusion, x=["Predicted irrelevant", "Predicted relevant"], y=["True irrelevant", "True relevant"],
                            text_auto=True, color_continuous_scale="Blues", aspect="auto", title=f"{selected_model['display_name']} confusion matrix")
            fig.update_layout(coloraxis_colorbar_title="Articles")
            show_plot(fig, height=330, key=f"model_confusion_{selected_model['name']}")
    else:
        st.info("No validated human-reference model report is available, so metrics are pending.")
    if not any(x["trained"] for x in states):
        st.info("No valid model artifact is currently available. The project has 293 provisional training rows, but fitting and human evaluation are guarded until the verified evaluation ledger meets its class and leakage requirements. See docs/ANNOTATION_GUIDE.md.")

elif page == "Article Prediction":
    hero("Interactive inference", "Article Prediction", "Enter an article to classify it with a saved project model. This page never trains a model.")
    states = data["model_states"]
    available = [x for x in states if x["trained"]]
    lifecycle = pd.DataFrame([{"Model": item["display_name"], "Saved artifact": "Available" if item["trained"] else "Unavailable", "available": int(item["trained"])} for item in states])
    fig = px.bar(lifecycle, x="Model", y="available", color="Saved artifact", title="Prediction model availability", barmode="group", range_y=[0, 1.15], color_discrete_sequence=["#46a68d", "#d7dee8"], labels={"available": "1 = available"})
    fig.update_layout(showlegend=True, xaxis_tickangle=-20)
    show_plot(fig, height=240, key="prediction_model_availability")
    st.info("This classifier estimates topical relevance to business and AI news. It does not determine whether an article is true or fake.")
    if not available:
        st.warning("Prediction is unavailable because there is no valid trained model artifact in `data/ml/models`. No prediction will be fabricated.")
        st.markdown("To enable this page: complete the blank `human_verified_label` column in `data/ml/label_quality_audit.csv`, merge it with `src/ml/merge_human_audit.py`, then run `src/ml/train_provisional.py` after the guarded workflow confirms at least 10 human-verified labels per class and no group leakage. See the annotation guide.")
    else:
        selected = st.selectbox("Trained model", available, format_func=lambda x: x["display_name"], key="prediction_model")["name"]
        title = st.text_input("Headline", key="prediction_headline")
        description = st.text_area("Description", height=140, key="prediction_description")
        if title.strip() or description.strip():
            word_count = len((title + " " + description).split())
            char_count = len(title) + len(description)
            text_size = pd.DataFrame([{"Measure": "Words", "Count": word_count}, {"Measure": "Characters", "Count": char_count}])
            fig = px.bar(text_size, x="Measure", y="Count", color="Measure", title="Input text size", color_discrete_sequence=PLOT_COLORS)
            fig.update_layout(showlegend=False)
            show_plot(fig, height=230, key="prediction_text_size")
        if st.button("Predict relevance", type="primary"):
            if not title.strip() and not description.strip():
                st.session_state.pop("prediction_result", None)
                result = {"ok": False, "message": "Enter a headline or description first."}
            else:
                result = safe_predict(selected, title, description, ROOT, states)
                agreements = {selected: result} if result.get("ok") else {}
                if result.get("ok"):
                    for model in available:
                        if model["name"] == selected:
                            continue
                        agreements[model["name"]] = safe_predict(model["name"], title, description, ROOT, states)
                st.session_state["prediction_result"] = {"headline": title, "description": description, "selected_model": selected, "predictions": agreements}
            if result.get("ok"):
                st.success(f'Prediction: {result["predicted_class"].title()}')
                st.caption("This is a model prediction from provisional AI-suggestion-derived training labels, not a verified human decision.")
            else:
                st.error(result.get("error", result.get("message", "Prediction failed.")))
        saved_prediction = st.session_state.get("prediction_result", {})
        if saved_prediction.get("headline") == title and saved_prediction.get("description") == description and saved_prediction.get("selected_model") == selected:
            predictions = saved_prediction.get("predictions", {})
            valid_predictions = [(name, value) for name, value in predictions.items() if value.get("ok")]
            failures = [name for name, value in predictions.items() if not value.get("ok")]
            if valid_predictions:
                names = {item["name"]: item["display_name"] for item in states}
                agreement_frame = pd.DataFrame([{"Model": names.get(name, name), "Prediction": result["predicted_class"].title()} for name, result in valid_predictions])
                fig = px.bar(agreement_frame.groupby("Prediction").size().rename("Models").reset_index(), x="Prediction", y="Models", color="Prediction", title="Model agreement on this input", color_discrete_sequence=["#46a68d", "#e17878"])
                fig.update_layout(showlegend=False, yaxis={"dtick": 1})
                show_plot(fig, height=260, key="prediction_agreement_chart")
                st.dataframe(agreement_frame, width="stretch", hide_index=True)
            if failures:
                st.warning(f"Some model predictions were unavailable: {', '.join(failures)}.")

elif page == "Pipeline Demonstration":
    hero("Safe, local walkthrough", "Pipeline Demonstration", "Explore actual collected records through the real processing stages. This demonstration does not call the crawler or write project data.")
    st.success("Safe demonstration mode is active: reads existing CSVs, processes a selected sample in memory, and makes no network requests or file writes.")
    pipeline_nodes = [
        ("RSS collection", .06, .72), ("Parsing", .30, .72), ("Cleaning &\nnormalization", .55, .72), ("Deduplication", .82, .72),
        ("Export", .06, .25), ("Validation", .30, .25), ("Classification", .55, .25), ("TF-IDF", .82, .25),
    ]
    diagram = go.Figure()
    for label, x, y in pipeline_nodes:
        diagram.add_trace(go.Scatter(x=[x], y=[y], mode="markers+text", text=[label], textposition="middle center",
                                     marker=dict(size=45, color="#eaf2fb", line=dict(color="#4c83d7", width=2)),
                                     textfont=dict(size=11, color="#253a55"), hovertemplate=f"{label}<extra>Pipeline stage</extra>", showlegend=False))
    for start, end in [(0,1),(1,2),(2,3),(3,7),(7,6),(6,5),(5,4)]:
        x1,y1=pipeline_nodes[start][1:]; x2,y2=pipeline_nodes[end][1:]
        diagram.add_annotation(x=x2, y=y2, ax=x1, ay=y1, xref="x", yref="y", axref="x", ayref="y", showarrow=True, arrowhead=3, arrowsize=1.1, arrowwidth=1.7, arrowcolor="#7f99b8")
    diagram.update_layout(title="NewsLens article processing workflow", xaxis={"visible":False,"range":[-.08,1]}, yaxis={"visible":False,"range":[.05,.95]}, height=290, showlegend=False)
    show_plot(diagram, height=310, key="pipeline_workflow_diagram")
    source = data["queue"]
    if source.empty:
        st.warning("No collected article queue is available for a walkthrough.")
    else:
        count = st.slider("Articles to demonstrate", 5, min(100, max(5, len(source))), min(25, max(5, len(source))))
        sample = source.head(count).copy()
        stage = st.selectbox("Pipeline stage", ["Article collection", "Cleaning and normalization", "TF-IDF", "Classification", "Deduplication and ranking", "Validation", "Export"], key="pipeline_stage")
        stage_explanations = {
            "Article collection": "RSS feeds are fetched by the opt-in collection tool. This page reads the saved candidate queue only; it does not fetch feeds.",
            "Cleaning and normalization": "Headline and description whitespace is normalized and URL keys are canonicalized in memory for this sample.",
            "TF-IDF": "The shared vectorizer maps headline and description text to weighted unigram and bigram features. The demo fits only an in-memory vectorizer on this unlabeled sample.",
            "Classification": "Saved classifiers can predict topical relevance. This walkthrough does not train or save a classifier.",
            "Deduplication and ranking": "URL deduplication is demonstrated in memory. A relevance ranking stage is not implemented in the current crawler.",
            "Validation": "The ML workflow validates human label values and blocks leakage between training and held-out evaluation groups.",
            "Export": "Historical export files are read-only here. This demo does not invoke export or overwrite a file.",
        }
        with st.expander(f"Selected stage: {stage}", expanded=True):
            st.write(stage_explanations[stage])
        st.markdown("**1 · Article collection** — These records came from the existing saved queue. Live collection is intentionally disabled here.")
        st.write(f"Loaded {len(sample)} saved records.")
        st.markdown("**2 · Cleaning and normalization** — Headlines and descriptions are whitespace-normalized; URL keys are canonicalized by removing query strings and trailing slashes.")
        clean = sample.copy()
        for col in ("headline", "description"):
            if col in clean:
                clean[col] = clean[col].fillna("").astype(str).str.replace(r"\s+", " ", regex=True).str.strip()
        if "canonical_url" in clean:
            clean["url_key"] = clean["canonical_url"].fillna("").astype(str).str.lower().str.replace(r"[?#].*$", "", regex=True).str.rstrip("/")
        st.markdown("**3 · TF-IDF representation** — The project's configured vectorizer transforms this selected, unlabeled sample into weighted unigram/bigram features. No classifier is fitted.")
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from ml.models import TFIDF_PARAMS
            preview_text = (clean.get("headline", pd.Series(dtype=str)).fillna("").astype(str) + " " + clean.get("description", pd.Series(dtype=str)).fillna("").astype(str)).tolist()
            nonempty_text = [text.strip() for text in preview_text if text.strip()]
            if nonempty_text:
                matrix = TfidfVectorizer(**TFIDF_PARAMS).fit_transform(nonempty_text)
                st.caption(f"In-memory demonstration: {matrix.shape[0]} documents × {matrix.shape[1]} observed TF-IDF features. This is not a trained classifier.")
        except ValueError:
            st.caption("The selected text does not contain enough tokens to form TF-IDF features.")
        st.markdown("**4 · Classification** — Existing inference hook modes are disabled, shadow, or enforce. The project default remains `disabled`; current status: `NEWSLENS_ML_MODE=disabled` unless explicitly set in the runtime environment.")
        st.markdown("**5 · Deduplication and ranking** — URL deduplication is implemented in candidate collection and initial RSS parsing. A relevance ranking stage is not implemented; shadow mode does not rank/filter articles.")
        before = len(clean)
        if "url_key" in clean:
            clean = clean[clean["url_key"].ne("")].drop_duplicates("url_key", keep="first")
        st.write(f"In-memory URL deduplication: {before} → {len(clean)} rows in this selected sample.")
        verified_counts = stats["verified"]
        can_evaluate = verified_counts["relevant"] >= 10 and verified_counts["irrelevant"] >= 10
        st.markdown(f'**6 · Validation** — The project validates label values and blocks training/evaluation on missing, uncertain, or leakage-overlapping labels. Human evaluation label counts: {verified_counts["relevant"]} relevant and {verified_counts["irrelevant"]} irrelevant; class threshold: {"met" if can_evaluate else "pending"} (10 each), followed by group-leakage validation.')
        st.markdown("**7 · Export** — The existing project exports collected news to `data/export_news.csv`. This dashboard does not invoke export or overwrite historical exports.")
        st.info(f"Selected stage: {stage}. Demonstration actions operate on this in-memory sample only.")
        st.dataframe(clean[[c for c in ("headline", "publisher", "url_key") if c in clean]], width="stretch", hide_index=True)
    collection_report = data.get("collection_report")
    if collection_report:
        st.markdown("#### Saved collection batch statistics")
        st.caption(f"Source report: `expansion_audit_*.json` · generated {collection_report.get('generated_at', 'date unavailable')} · {collection_report.get('batch_count', 0)} batch(es). Counts below are reported totals from that audit, not results of this page's demo.")
        batch_counts = pd.DataFrame([
            {"Collection stage": label, "Articles": collection_report.get(key)}
            for label, key in (("Raw RSS entries", "raw_feed_entries"), ("Collected rows", "collected_rows"), ("Unique batch articles", "unique_articles_in_batches"), ("Duplicate URLs in batches", "duplicate_urls_within_batches"), ("Parser rejections", "reported_parser_rejections_across_collection_runs"), ("New unique additions", "newly_added_articles"))
            if collection_report.get(key) is not None
        ])
        if not batch_counts.empty:
            batch_counts["Articles"] = pd.to_numeric(batch_counts["Articles"], errors="coerce")
            fig = px.bar(batch_counts, x="Collection stage", y="Articles", color="Collection stage", title="Reported RSS collection counts", color_discrete_sequence=PLOT_COLORS)
            fig.update_layout(showlegend=False, xaxis_tickangle=-25)
            show_plot(fig, height=320, key="pipeline_collection_counts")
        else:
            st.info("The saved collection audit has no stage counts available.")
    else:
        st.info("No saved RSS expansion audit report is available; collection-stage count chart is unavailable.")

elif page == "Evaluation":
    hero("Human-reference results only", "Evaluation", "Metrics and confusion matrices are shown only when the saved report identifies a human-verified evaluation set and a real trained model run.")
    report = load_valid_evaluation_report(ROOT)
    if not report:
        st.warning("Evaluation is pending. No valid human-verified evaluation report is available; fixture metrics are intentionally excluded.")
        st.markdown(f'Current ledger: {stats["human_verified_rows"]} binary/uncertain human-verified rows recorded, including {stats["verified"]["relevant"]} relevant and {stats["verified"]["irrelevant"]} irrelevant. The training workflow requires at least 10 of each class and group-disjoint records before it fits models.')
        st.markdown("Review the fixed sample in the **Evaluation Review** page. It saves only to `data/ml/human_verified_evaluation.csv`; it does not edit the audit sample or training ledger. Once both classes reach the threshold and leakage checks pass, run `src/ml/train_provisional.py`.")
        pending_chart = pd.DataFrame([
            {"Evaluation status": "Human relevant", "Articles": stats["verified"]["relevant"]},
            {"Evaluation status": "Human irrelevant", "Articles": stats["verified"]["irrelevant"]},
            {"Evaluation status": "Human uncertain", "Articles": stats["verified"]["uncertain"]},
            {"Evaluation status": "Pending in audit", "Articles": max(0, stats["audit_rows"] - stats["audit_completed"])},
        ])
        fig = px.bar(pending_chart, x="Evaluation status", y="Articles", color="Evaluation status", title="Human evaluation data availability", color_discrete_sequence=PLOT_COLORS)
        fig.update_layout(showlegend=False)
        show_plot(fig, height=300, key="evaluation_pending_state_chart")
    else:
        st.caption(f'Training labels: {report["training_label_source"]} · evaluation labels: {report["evaluation_label_source"]} · model selection: {report.get("model_selection_performed", "not recorded")}')
        st.info(report.get("generalization_claim", "Metrics describe only this evaluation set."))
        comparison = load_evaluation_comparison(ROOT)
        if comparison.empty:
            comparison = pd.DataFrame(report.get("comparison", []))
        st.metric("Human evaluation articles", report.get("human_evaluation_rows", 0))
        distribution = report.get("human_evaluation_class_distribution", {})
        st.caption(f"Human reference class counts: {distribution.get('relevant', 0)} relevant · {distribution.get('irrelevant', 0)} irrelevant · {report.get('excluded_blank_or_uncertain_human_labels', 0)} blank/uncertain excluded")
        st.warning("Limitations: the human evaluation sample is small and suggestion-stratified; provisional AI-suggestion-derived training labels may contain errors. These scores do not establish reliable population generalization.")
        st.markdown("#### Compare model metrics")
        if not comparison.empty:
            metric_long = evaluation_metric_frame(comparison)
            if not metric_long.empty:
                fig = px.bar(metric_long, x="model", y="score", color="metric", barmode="group", range_y=[0, 1],
                             labels={"model": "Classifier", "score": "Score", "metric": "Metric"}, title="Human-held-out model metrics",
                             color_discrete_sequence=PLOT_COLORS, hover_data={"score": ":.3f"})
                fig.update_layout(xaxis_tickangle=-20)
                show_plot(fig, height=390, key="evaluation_metrics_chart")
        st.dataframe(comparison, width="stretch", hide_index=True)
        class_frame = pd.DataFrame([{"True class": label.title(), "Articles": distribution.get(key, 0)} for key, label in (("irrelevant", "irrelevant"), ("relevant", "relevant"))])
        fig = px.bar(class_frame, x="True class", y="Articles", color="True class", title=f"Human evaluation class distribution (n={report.get('human_evaluation_rows', 0)})", color_discrete_sequence=PLOT_COLORS)
        fig.update_layout(showlegend=False)
        show_plot(fig, height=260, key="evaluation_class_distribution")
        models = report.get("models", {})
        chosen = st.selectbox("Confusion matrix model", list(models), format_func=lambda name: next((r.get("display_name", name) for r in report.get("comparison", []) if r.get("model") == name), name)) if models else None
        if chosen:
            matrix = models[chosen].get("confusion_matrix", {}).get("matrix")
            if matrix:
                st.write("Rows are true classes and columns are predictions; class order is Irrelevant, Relevant.")
                fig = px.imshow(matrix, x=["Predicted irrelevant", "Predicted relevant"], y=["True irrelevant", "True relevant"],
                                text_auto=True, color_continuous_scale="Blues", aspect="auto", title="Confusion matrix")
                fig.update_layout(coloraxis_colorbar_title="Articles")
                show_plot(fig, height=340, key=f"evaluation_confusion_{chosen}")

st.divider()
st.caption("NewsLens ML · dashboard reads existing project files and keeps AI suggestions separate from human reference labels.")
