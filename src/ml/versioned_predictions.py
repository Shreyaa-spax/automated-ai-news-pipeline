"""Load explicitly selected validated bundles and persist predictions separately."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert

from db.repository import batches, columns_for
from ml import MODEL_NAMES
from ml.predict import load_pipeline, predict_texts
from ml.preprocess import combine_title_description


def active_bundle(path=None):
    configured=path or os.getenv("NEWSLENS_VALIDATED_MANIFEST")
    if not configured:
        return None
    path=Path(configured)
    manifest=json.loads(path.read_text(encoding="utf-8"))
    name=manifest["selected_model"]
    if manifest.get("status")!="human_verified" or name not in MODEL_NAMES:
        raise ValueError("Selected manifest is not a human-verified model run.")
    model=manifest["models"][name]
    root=path.parent.resolve()
    artifact=(root/model["artifact"]).resolve()
    if artifact.parent!=root or artifact.suffix!=".joblib":
        raise ValueError("Selected model path is outside its run directory.")
    if sha256(artifact.read_bytes()).hexdigest()!=model["artifact_sha256"]:
        raise ValueError("Selected model artifact does not match its manifest.")
    payload=load_pipeline(path=str(artifact))
    expected={"status":"human_verified","model_version":manifest["version"],"model_run_id":model["model_run_id"]}
    if payload.get("model_name")!=name or payload.get("metadata")!=expected:
        raise ValueError("Model metadata does not match the verified run.")
    return manifest,model,payload["pipeline"]


def prediction_batch(pipeline, block, cached):
    from ml.annotation_workspace import fingerprint

    results, missing = {}, []
    for key, query in block:
        entry = cached.get(key, {})
        probability = entry.get("relevant_probability")
        if (entry.get("input_fingerprint") == fingerprint(query)
                and entry.get("predicted_label") in (0, 1)
                and (probability is None or (hasattr(pipeline, "predict_proba")
                     and isinstance(probability, (int, float)) and 0 <= probability <= 1))):
            results[key] = entry
        else:
            missing.append((key, query))
    if missing:
        inferred = predict_texts(pipeline, [query for _, query in missing])
        results.update((key, item) for (key, _), item in zip(missing, inferred, strict=True))
    return [results[key] for key, _ in block]


def persist_predictions(repository,bundle,records, *, cached=None):
    manifest,model,pipeline=bundle
    pairs={}
    for record,article_id in records:
        query=combine_title_description(record.row["headline"],record.row.get("description"))
        if query:
            pairs.setdefault(article_id,query)
    if not pairs:
        return 0
    existing = columns_for("article_predictions", ("article_id", "model_run_id"))
    for ids in batches(list(pairs)):
        statement = select(existing.c.article_id).where(
            existing.c.model_run_id == model["model_run_id"],
            existing.c.article_id.in_(ids),
        )
        for article_id in repository.session.execute(statement).scalars():
            pairs.pop(article_id, None)
    if not pairs:
        return 0
    run={
        "model_run_id":model["model_run_id"],"model_name":manifest["selected_model"],
        "model_version":manifest["version"],"dataset_fingerprint":manifest["training_fingerprint"],
        "training_sample_count":manifest["training_rows"],"evaluation_sample_count":manifest["held_out_rows"],
        "random_seed":manifest["random_seed"],"hyperparameters":model["hyperparameters"],
        "metrics":{"development":model["development"],"held_out":model["held_out"],
                   "snapshot_fingerprint":manifest["snapshot_fingerprint"],
                   "snapshot_version":manifest.get("snapshot_version"),
                   "artifact_sha256":model.get("artifact_sha256")},
        "artifact_path":model["artifact"],"run_status":"success",
        "started_at":datetime.fromisoformat(manifest["started_at"]),
        "completed_at":datetime.fromisoformat(manifest["completed_at"]),
    }
    repository.session.execute(insert(columns_for("model_runs",run)).values(run).on_conflict_do_nothing(
        index_elements=["model_run_id"]
    ))
    count=0
    now=datetime.now(timezone.utc)
    for block in batches(pairs.items()):
        predictions=[]
        for (article_id,_),result in zip(block,prediction_batch(pipeline, block, cached or {}),strict=True):
            score=result.get("relevant_probability")
            predictions.append({
                "article_id":article_id,"model_run_id":run["model_run_id"],"predicted_label":result["predicted_label"],
                "confidence":None,"class_probabilities":{"0":1-score,"1":score} if score is not None else None,
                "predicted_at":now,
            })
        target=columns_for("article_predictions",[*predictions[0], "prediction_id"])
        inserted=(
            insert(target).values(predictions)
            .on_conflict_do_nothing(index_elements=["article_id","model_run_id"])
            .returning(target.c.prediction_id).cte("inserted_predictions")
        )
        count+=repository.session.execute(select(func.count()).select_from(inserted)).scalar_one()
    return count
