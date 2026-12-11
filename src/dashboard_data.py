"""Read-only data helpers for the NewsLens Streamlit dashboard."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from ml import MODEL_NAMES  # noqa: E402
from ml.dataset_loader import canonical_url  # noqa: E402
from ml.models import MODEL_CONFIGS  # noqa: E402
from ml.human_annotation import annotation_counts, build_training_review_corpus  # noqa: E402

DATA = ROOT / "data"
ML = DATA / "ml"


def read_csv(path: Path) -> pd.DataFrame:
    """Read a project CSV, treating a missing file as an empty dataset."""
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except (OSError, UnicodeError, pd.errors.ParserError):
        return pd.DataFrame()


def filter_article_frame(
    frame: pd.DataFrame,
    query: str = "",
    publishers: list[str] | None = None,
    label_sources: list[str] | None = None,
) -> pd.DataFrame:
    """Filter dashboard article rows without changing the source frame."""
    filtered = frame.copy()
    if publishers is not None and "publisher" in filtered:
        filtered = filtered[filtered["publisher"].astype(str).isin(publishers)]
    if label_sources is not None and "label_source" in filtered:
        filtered = filtered[filtered["label_source"].astype(str).isin(label_sources)]
    query = str(query or "").strip().casefold()
    if query:
        searchable = [column for column in ("headline", "description", "publisher", "canonical_url", "article_id") if column in filtered]
        mask = filtered[searchable].astype(str).apply(
            lambda column: column.str.casefold().str.contains(query, regex=False)
        ).any(axis=1) if searchable else pd.Series(False, index=filtered.index)
        filtered = filtered[mask]
    return filtered


def sort_article_frame(frame: pd.DataFrame, column: str, ascending: bool = True) -> pd.DataFrame:
    """Sort by an existing column, keeping empty values at the end."""
    if column not in frame:
        return frame.copy()
    return frame.sort_values(column, ascending=ascending, na_position="last", kind="stable").reset_index(drop=True)


def paginate_frame(frame: pd.DataFrame, page: int, page_size: int) -> tuple[pd.DataFrame, int]:
    """Return a clamped page of rows and the last valid zero-based page."""
    page_size = max(1, int(page_size))
    last_page = max(0, (len(frame) - 1) // page_size)
    page = min(max(0, int(page)), last_page)
    return frame.iloc[page * page_size:(page + 1) * page_size].copy(), last_page


def publisher_count_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Actual article counts by publisher for charting."""
    if frame.empty or "publisher" not in frame:
        return pd.DataFrame(columns=["publisher", "articles"])
    return (frame.assign(publisher=frame["publisher"].replace("", "Unknown"))
            .groupby("publisher", dropna=False).size().rename("articles")
            .sort_values(ascending=True).reset_index())


def publication_trend_frame(frame: pd.DataFrame, date_column: str = "published_at") -> pd.DataFrame:
    """Monthly article counts for rows with parseable publication dates."""
    if frame.empty or date_column not in frame:
        return pd.DataFrame(columns=["month", "articles"])
    dates = pd.to_datetime(frame[date_column], errors="coerce", utc=True).dropna()
    if dates.empty:
        return pd.DataFrame(columns=["month", "articles"])
    return dates.dt.tz_convert(None).dt.to_period("M").value_counts().sort_index().rename_axis("month").rename("articles").reset_index().assign(month=lambda df: df["month"].astype(str))


def missing_field_frame(frame: pd.DataFrame, columns: tuple[str, ...] = ("headline", "description", "published_at", "canonical_url")) -> pd.DataFrame:
    """Missing-value counts only for fields available in this dataset."""
    return pd.DataFrame([
        {"field": column.replace("_", " ").title(), "missing": int(frame[column].astype(str).str.strip().isin(["", "nan", "None"]).sum())}
        for column in columns if column in frame
    ], columns=["field", "missing"])


def label_provenance_frame(stats: dict[str, Any]) -> pd.DataFrame:
    """Keep suggestion, provisional, training-human and evaluation populations distinct."""
    return pd.DataFrame([
        {"population": "AI suggestions (unverified)", "articles": int(stats.get("suggestion_rows", 0))},
        {"population": "Provisional training rows", "articles": int(stats.get("provisional_rows", 0))},
        {"population": "Human training annotations", "articles": int(stats.get("training_annotation_counts", {}).get("reviewed", 0))},
        {"population": "Held-out human evaluation labels", "articles": int(stats.get("human_verified_rows", 0))},
    ])


def evaluation_metric_frame(comparison: pd.DataFrame) -> pd.DataFrame:
    """Convert saved comparison metrics into long format for grouped charts."""
    metrics = {"accuracy": "Accuracy", "relevant_precision": "Precision", "relevant_recall": "Recall", "relevant_f1": "F1"}
    if comparison.empty:
        return pd.DataFrame(columns=["model", "metric", "score"])
    available = [column for column in metrics if column in comparison]
    if not available or "display_name" not in comparison:
        return pd.DataFrame(columns=["model", "metric", "score"])
    long = comparison.melt(id_vars=["display_name"], value_vars=available, var_name="metric", value_name="score")
    long["score"] = pd.to_numeric(long["score"], errors="coerce")
    long["metric"] = long["metric"].map(metrics)
    return long.dropna(subset=["score"]).rename(columns={"display_name": "model"})


def load_latest_collection_report(root: Path | str = ROOT) -> dict[str, Any] | None:
    """Load the newest saved expansion audit, if present."""
    reports = sorted((Path(root) / "data" / "ml" / "reports").glob("expansion_audit_*.json"), key=lambda path: path.name, reverse=True)
    if not reports:
        return None
    try:
        return json.loads(reports[0].read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def load_evaluation_comparison(root: Path | str = ROOT) -> pd.DataFrame:
    """Read the saved comparison CSV; no metric values are embedded in UI code."""
    path = Path(root) / "data" / "ml" / "reports" / "human_verified_provisional_model_comparison.csv"
    return read_csv(path) if path.is_file() else pd.DataFrame()


def load_review_population(ml: Path, queue: pd.DataFrame) -> tuple[pd.DataFrame, Path | None]:
    """Add valid consolidated expansion rows to the original queue in memory.

    The source queue stays authoritative for existing identities and labels.
    Expansion rows are admitted only when they have a stable ID and URL.
    """
    candidates = sorted(ml.glob("expansion_consolidated_*.csv"), reverse=True)
    latest = candidates[0] if candidates else None
    consolidated = read_csv(latest) if latest else pd.DataFrame()
    if consolidated.empty or not {"article_id", "canonical_url"}.issubset(consolidated.columns):
        return queue.copy(), latest
    base = queue.copy()
    columns = list(dict.fromkeys(list(base.columns) + list(consolidated.columns)))
    for column in columns:
        if column not in base:
            base[column] = ""
    for column in columns:
        if column not in consolidated:
            consolidated[column] = ""
    rows = base.to_dict("records")
    seen_ids = {str(row.get("article_id", "")).strip() for row in rows if str(row.get("article_id", "")).strip()}
    seen_urls = {canonical_url(row.get("canonical_url")) for row in rows if canonical_url(row.get("canonical_url"))}
    for row in consolidated.to_dict("records"):
        article_id = str(row.get("article_id", "")).strip()
        url = canonical_url(row.get("canonical_url"))
        if not article_id or not url or article_id in seen_ids or url in seen_urls:
            continue
        rows.append(row)
        seen_ids.add(article_id)
        seen_urls.add(url)
    return pd.DataFrame(rows, columns=columns).fillna(""), latest


def load_dashboard_data(root: Path | str = ROOT) -> dict[str, Any]:
    """Load existing project sources without writing or synthesizing records."""
    root = Path(root)
    ml = root / "data" / "ml"
    queue = read_csv(ml / "annotation_queue.csv")
    review_population, consolidated_path = load_review_population(ml, queue)
    suggestions = read_csv(ml / "annotation_queue_with_suggestions.csv")
    training = read_csv(ml / "provisional_training.csv")
    audit = read_csv(ml / "label_quality_audit.csv")
    verified = read_csv(ml / "human_verified_evaluation.csv")
    human_ledger = read_csv(ml / "human_annotation_ledger.csv")
    labelled = read_csv(ml / "labelled_news.csv")
    exports = read_csv(root / "data" / "export_news.csv")

    suggestion_map = {}
    if not suggestions.empty and "article_id" in suggestions:
        suggestion_map = suggestions.drop_duplicates("article_id").set_index("article_id").to_dict("index")
    records = review_population.copy()
    if not records.empty:
        for col in ("article_id", "headline", "description", "canonical_url", "publisher", "relevance_label"):
            if col not in records:
                records[col] = ""
        records["suggested_relevance_label"] = records["article_id"].map(
            lambda key: suggestion_map.get(key, {}).get("suggested_relevance_label", "")
        )
        records["suggestion_confidence"] = records["article_id"].map(
            lambda key: suggestion_map.get(key, {}).get("suggestion_confidence", "")
        )
        human_map = {}
        if not labelled.empty and {"article_id", "relevance_label"}.issubset(labelled.columns):
            human_map = {
                str(row["article_id"]): str(row["relevance_label"])
                for _, row in labelled.iterrows()
                if str(row["relevance_label"]).strip()
            }
        if not human_ledger.empty and {"article_id", "human_verified_label"}.issubset(human_ledger.columns):
            human_map.update({
                str(row["article_id"]): str(row["human_verified_label"])
                for _, row in human_ledger.iterrows()
                if str(row["human_verified_label"]).strip()
            })
        records["human_label_from_labelled_news"] = records["article_id"].map(human_map).fillna("")
        records["display_human_label"] = records.apply(
            lambda row: row["relevance_label"] if str(row["relevance_label"]).strip()
            else row["human_label_from_labelled_news"], axis=1
        )
        records["label_source"] = records.apply(
            lambda row: "Human label" if str(row["display_human_label"]).strip() else (
                "AI suggestion (unverified)" if row["suggested_relevance_label"].strip() else "Unlabelled"
            ), axis=1
        )

    model_states = get_model_states(root)
    audit_counts = _label_counts(audit, "human_verified_label")
    verified_counts = _label_counts(verified, "human_verified_label")
    labels = _label_counts(labelled, "relevance_label")
    suggestion_counts = _label_counts(suggestions, "suggested_relevance_label")
    training_counts = _label_counts(training, "provisional_training_label")
    missing = {}
    for column in ("headline", "description", "canonical_url", "publisher"):
        missing[column] = int((review_population[column].astype(str).str.strip() == "").sum()) if column in review_population else len(review_population)
    evaluation_rows = audit.to_dict("records") + verified.to_dict("records")
    review_corpus, held_out_corpus = build_training_review_corpus(
        review_population.to_dict("records"), evaluation_rows
    )
    legacy_human_labels = {}
    for source in (labelled, queue, review_population):
        if {"article_id", "relevance_label"}.issubset(source.columns):
            for _, row in source.iterrows():
                value = str(row.get("relevance_label") or "").strip()
                if value:
                    legacy_human_labels.setdefault(str(row.get("article_id") or "").strip(), value)
    training_annotation_counts = annotation_counts(
        review_corpus, human_ledger.to_dict("records"), legacy_human_labels
    )

    return {
        "root": root,
        "articles": records,
        "queue": queue,
        "review_population": review_population,
        "consolidated_path": consolidated_path,
        "suggestions": suggestions,
        "training": training,
        "audit": audit,
        "verified": verified,
        "human_ledger": human_ledger,
        "annotation_ledger_path": ml / "human_annotation_ledger.csv",
        "evaluation_ledger_path": ml / "human_verified_evaluation.csv",
        "review_corpus": review_corpus,
        "held_out_corpus": held_out_corpus,
        "evaluation_rows": evaluation_rows,
        "labelled": labelled,
        "exports": exports,
        "missing": missing,
        "model_states": model_states,
        "collection_report": load_latest_collection_report(root),
        "stats": {
            "queue_rows": len(review_population),
            "unique_urls": review_population["canonical_url"].nunique() if "canonical_url" in review_population else 0,
            "publishers": review_population["publisher"].nunique() if "publisher" in review_population else 0,
            "suggestion_rows": len(suggestions),
            "suggestions": suggestion_counts,
            "provisional_rows": len(training),
            "provisional": training_counts,
            "human_verified_rows": sum(verified_counts.values()),
            "verified": verified_counts,
            "audit_rows": len(audit),
            "audit_completed": sum(audit_counts[key] for key in ("relevant", "irrelevant", "uncertain")),
            "labelled_rows": sum(labels[key] for key in ("relevant", "irrelevant", "uncertain")),
            "labelled": labels,
            "annotation_ledger_rows": len(human_ledger),
            "training_annotation_counts": training_annotation_counts,
            "training_annotation_articles": len(review_corpus),
            "held_out_candidate_articles": len(held_out_corpus),
            "export_rows": len(exports),
            "missing": missing,
        },
    }


def _label_counts(frame: pd.DataFrame, column: str) -> dict[str, int]:
    counts = {"relevant": 0, "irrelevant": 0, "uncertain": 0, "blank": 0}
    if column not in frame:
        return counts
    for value in frame[column].astype(str).str.strip().str.lower():
        if value in {"1", "relevant", "true", "yes"}:
            counts["relevant"] += 1
        elif value in {"0", "irrelevant", "false", "no"}:
            counts["irrelevant"] += 1
        elif value in {"uncertain", "unsure", "?"}:
            counts["uncertain"] += 1
        else:
            counts["blank"] += 1
    return counts


def get_model_states(root: Path | str = ROOT) -> list[dict[str, Any]]:
    """Report implementation/training/save/evaluation from actual artifacts."""
    root = Path(root)
    models_path = root / "data" / "ml" / "models"
    report_path = root / "data" / "ml" / "reports" / "human_verified_provisional_model_report.json"
    report = {}
    if report_path.is_file():
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            report = {}
    valid_report = report.get("evaluation_label_source") == "HUMAN_VERIFIED" and report.get("training_label_source") == "AI_GENERATED_PROVISIONAL"
    states = []
    for name in MODEL_NAMES:
        artifact = models_path / f"provisional_{name}.joblib"
        legacy_artifact = models_path / f"{name}.joblib"
        saved_path = artifact if artifact.is_file() else legacy_artifact
        trained = False
        reason = "No saved model artifact is present."
        if saved_path.is_file():
            try:
                import joblib
                payload = joblib.load(saved_path)
                pipeline = payload.get("pipeline") if isinstance(payload, dict) else payload
                trained = hasattr(pipeline, "predict") and hasattr(pipeline, "steps")
                reason = "Saved pipeline is loadable." if trained else "Artifact is not a compatible sklearn pipeline."
            except Exception as exc:  # corrupt or incompatible artifacts are unavailable
                reason = f"Saved artifact could not be loaded ({type(exc).__name__})."
        row = next((item for item in report.get("comparison", []) if item.get("model") == name), {}) if valid_report else {}
        states.append({
            "name": name,
            "display_name": MODEL_CONFIGS[name]["display_name"],
            "notes": MODEL_CONFIGS[name]["notes"],
            "implemented": True,
            "trained": trained,
            "saved": saved_path.is_file() and trained,
            "evaluated": bool(row),
            "artifact": str(saved_path) if saved_path.is_file() else "",
            "reason": reason,
            "metrics": row,
        })
    return states


def safe_predict(model_name: str, headline: str, description: str = "", root: Path | str = ROOT, model_states: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Predict only using a real loadable artifact; missing models are normal state."""
    state = next((item for item in (model_states if model_states is not None else get_model_states(root)) if item["name"] == model_name), None)
    if state is None:
        return {"ok": False, "message": "Select one of the five implemented models."}
    if not state["trained"]:
        return {"ok": False, "message": "No valid trained model is available. Complete human labels, then run the guarded training workflow."}
    sys.path.insert(0, str(Path(root) / "src"))
    from ml.predict import ModelLoadError, predict_article
    try:
        result = predict_article(headline, description, model_name=model_name, path=state["artifact"])
    except ModelLoadError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:
        return {"ok": False, "message": f"Prediction failed ({type(exc).__name__})."}
    return result


def load_valid_evaluation_report(root: Path | str = ROOT) -> dict[str, Any] | None:
    """Never surface fixture results or reports lacking human label provenance."""
    root = Path(root)
    path = root / "data" / "ml" / "reports" / "human_verified_provisional_model_report.json"
    if not path.is_file():
        return None
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if report.get("evaluation_label_source") != "HUMAN_VERIFIED":
        return None
    if report.get("training_label_source") != "AI_GENERATED_PROVISIONAL":
        return None
    expected = set(MODEL_NAMES)
    compared = {row.get("model") for row in report.get("comparison", [])}
    if compared != expected:
        return None
    available = {state["name"] for state in get_model_states(root) if state["trained"]}
    if available != expected:
        return None
    return report

