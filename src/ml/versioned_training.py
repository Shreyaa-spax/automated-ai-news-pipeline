"""Train versioned classifiers from verified workspace labels and a frozen holdout."""

import argparse
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from time import perf_counter
from uuid import uuid4

import joblib

from ml import MODEL_NAMES
from ml.annotation_workspace import HOLDOUT, TRAIN, articles, fingerprint, open_workspace, snapshot, utc_now
from ml.config import RANDOM_SEED
from ml.dataset_loader import assign_related_groups
from ml.evaluate_classifier import evaluate_predictions
from ml.models import MODEL_CONFIGS, TFIDF_PARAMS, build_pipeline
from ml.preprocess import combine_title_description
from ml.split import grouped_train_test_split


MIN_TRAINING = 100
MIN_TRAIN_PER_CLASS = 10
MIN_EVAL_GROUPS = 10


def _usable(rows, role):
    result = []
    for row in rows:
        if row["annotation_role"] != role or row["relevance_label"] not in {"0","1"}:
            continue
        if row.get("label_provenance") != "HUMAN_VERIFIED":
            raise ValueError("The cohort contains a label without verified human provenance.")
        text = combine_title_description(row.get("headline"),row.get("description"))
        if not text:
            raise ValueError("Verified cohort contains an article with no model input.")
        result.append({**row, "model_text":text})
    return result


def prepare_cohorts(train_rows, frozen):
    train = _usable(train_rows,TRAIN)
    held = _usable(frozen["records"],HOLDOUT)
    if len(held)!=len(frozen["records"]) or fingerprint(frozen["records"])!=frozen["fingerprint"]:
        raise ValueError("The frozen evaluation snapshot is invalid.")
    if len({r["article_id"] for r in train+held})!=len(train)+len(held):
        raise ValueError("Training and evaluation contain duplicate or shared article identities.")
    declared = {r.get("group_id") for r in train} & {r.get("group_id") for r in held}
    if declared-{None,""}:
        raise ValueError("Training and evaluation share reserved related-article groups.")
    assign_related_groups(train+held)
    if {r["group_id"] for r in train} & {r["group_id"] for r in held}:
        raise ValueError("Training and held-out evaluation contain related articles.")
    counts=Counter(r["relevance_label"] for r in train)
    if len(train)<MIN_TRAINING or min(counts["0"],counts["1"])<MIN_TRAIN_PER_CLASS:
        raise ValueError(f"Need {MIN_TRAINING} verified training rows and at least {MIN_TRAIN_PER_CLASS} per class.")
    if min(len({r["group_id"] for r in held if r["relevance_label"]==label}) for label in ("0","1"))<MIN_EVAL_GROUPS:
        raise ValueError(f"Need {MIN_EVAL_GROUPS} independent held-out groups per class.")
    return train,held


def readiness(rows):
    verified = [r for r in rows if r.get("label_provenance") == "HUMAN_VERIFIED"
                and r["relevance_label"] in ("0", "1")]
    counts = Counter(r["relevance_label"] for r in verified if r["annotation_role"] == TRAIN)
    held = [r for r in verified if r["annotation_role"] == HOLDOUT]
    groups = {label: len({r["group_id"] for r in held if r["relevance_label"] == label})
              for label in ("1", "0")}
    missing = [max(0, MIN_TRAIN_PER_CLASS - counts[k]) for k in ("1", "0")]
    needed = max(MIN_TRAINING - sum(counts.values()), sum(missing))
    remaining = [max(0, MIN_EVAL_GROUPS - groups[k]) for k in ("1", "0")]
    message = (f"Training needs {needed} more binary decisions including {missing[0]} relevant "
               f"and {missing[1]} irrelevant. Held-out groups still needed: "
               f"{remaining[0]} relevant and {remaining[1]} irrelevant.")
    ready = not (needed or sum(remaining))
    if ready:
        try:
            prepare_cohorts(rows, {"records": held, "fingerprint": fingerprint(held)})
        except ValueError as exc:
            ready, message = False, str(exc)
        else:
            message = "Ready to freeze evaluation and train."
    return {"ready": ready, "message": message, "training_needed": needed, "groups": groups,
            "held_needed": sum(remaining)}


def train_verified(train_rows, frozen, directory, *, review_fingerprint=None):
    train,held=prepare_cohorts(train_rows,frozen)
    x=[row["model_text"] for row in train]
    y=[int(row["relevance_label"]) for row in train]
    groups=[row["group_id"] for row in train]
    development=grouped_train_test_split(x,y,groups,random_state=RANDOM_SEED)
    stamp=utc_now()
    version=uuid4().hex
    models={}
    for name in MODEL_NAMES:
        dev=build_pipeline(name)
        start = perf_counter()
        dev.fit(development["train"]["texts"],development["train"]["labels"])
        models[name]={"development_fit_seconds":perf_counter()-start, "development":evaluate_predictions(
            development["test"]["labels"], dev.predict(development["test"]["texts"]).tolist()
        )}
    selected=max(MODEL_NAMES,key=lambda name:models[name]["development"]["macro_f1"])
    fingerprint_train=fingerprint([
        {k:row[k] for k in ("article_id","model_text","relevance_label","group_id")} for row in train
    ])
    base=Path(directory)
    base.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".training-",dir=base) as temp:
        work=Path(temp)/version
        work.mkdir()
        for name,metrics in models.items():
            fitted=build_pipeline(name)
            start = perf_counter()
            fitted.fit(x,y)
            metrics["refit_seconds"] = perf_counter()-start
            if name==selected:
                metrics["held_out"]=evaluate_predictions(
                    [int(row["relevance_label"]) for row in held],
                    fitted.predict([row["model_text"] for row in held]).tolist(),
                )
            filename=f"{name}.joblib"
            bundle={
                "pipeline":fitted,"model_name":name,
                "metadata":{"status":"human_verified","model_version":version,"model_run_id":f"{version}_{name}"},
            }
            joblib.dump(bundle,work/filename)
            metrics.update({
                "artifact":filename,"artifact_sha256":sha256((work/filename).read_bytes()).hexdigest(),
                "model_run_id":bundle["metadata"]["model_run_id"],"hyperparameters":MODEL_CONFIGS[name]["params"],
            })
        manifest={
            "review_fingerprint":review_fingerprint,
            "status":"human_verified","version":version,"selected_model":selected,
            "selection_metric":"development_macro_f1","started_at":stamp,"completed_at":utc_now(),
            "random_seed":RANDOM_SEED,"training_fingerprint":fingerprint_train,
            "snapshot_version":frozen["version"],"snapshot_fingerprint":frozen["fingerprint"],
            "training_rows":len(train),"held_out_rows":len(held),
            "publication_months": {
                role: dict(Counter((r.get("published_at") or "unknown")[:7] for r in cohort))
                for role, cohort in (("training", train), ("held_out", held))
            },
            "publisher_counts": {
                "development_train": dict(Counter(train[i].get("publisher") or "unknown"
                                                   for i in development["train"]["indices"])),
                "development_test": dict(Counter(train[i].get("publisher") or "unknown"
                                                  for i in development["test"]["indices"])),
                "held_out": dict(Counter(r.get("publisher") or "unknown" for r in held)),
            },
            "training_classes":dict(Counter(row["relevance_label"] for row in train)),
            "held_out_classes":dict(Counter(row["relevance_label"] for row in held)),
            "features":TFIDF_PARAMS,"models":models,
        }
        (work/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
        work.rename(base/version)
    return manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace",type=Path)
    parser.add_argument("--snapshot",type=int,required=True)
    parser.add_argument("--output",type=Path,default=Path("data/ml/runs"))
    args=parser.parse_args()
    try:
        with closing(open_workspace(args.workspace)) as conn:
            conn.execute("BEGIN")
            rows=list(articles(conn))
            frozen=snapshot(conn,args.snapshot)
        result=train_verified(rows,frozen,args.output)
    except ValueError as error:
        parser.exit(1,f"{error}\n")
    print(json.dumps({"version":result["version"],"selected_model":result["selected_model"]}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
