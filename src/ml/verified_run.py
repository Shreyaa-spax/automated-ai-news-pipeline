"""Freeze a ready workspace, train once and store local inference separately."""

import argparse
from contextlib import closing
import json
from pathlib import Path

from ml.annotation_workspace import HOLDOUT, articles, fingerprint, freeze, open_workspace, snapshot
from ml.predict import predict_texts
from ml.preprocess import combine_title_description
from ml.versioned_predictions import active_bundle
from ml.versioned_training import readiness, train_verified


def local_predictions(manifest_path, rows):
    destination = manifest_path.with_name("local_predictions.json")
    manifest, model, pipeline = active_bundle(manifest_path)
    inputs = {r["article_id"]: combine_title_description(r["headline"], r.get("description"))
              for r in rows}
    hashes = {key: fingerprint(text) for key, text in inputs.items()}
    saved = {}
    if destination.is_file():
        try:
            previous = json.loads(destination.read_text(encoding="utf-8"))
        except (ValueError, UnicodeError):
            previous = {}
        if (isinstance(previous, dict) and previous.get("model_version") == manifest["version"]
                and previous.get("model_run_id") == model["model_run_id"]
                and isinstance(previous.get("predictions"), list)):
            for item in previous["predictions"]:
                if not isinstance(item, dict):
                    continue
                key = item.get("article_id")
                prob = item.get("relevant_probability")
                if (key in inputs and inputs[key] and hashes[key] == item.get("input_fingerprint")
                        and item.get("predicted_label") in (0, 1)
                        and (prob is None or isinstance(prob, (float, int)) and 0 <= prob <= 1)):
                    saved[key] = item
    failures = [{"article_id": k, "reason": "empty_input"} for k, v in inputs.items() if not v]
    pending = [k for k, v in inputs.items() if v and k not in saved]

    def infer(keys):
        try:
            results = predict_texts(pipeline, [inputs[key] for key in keys])
            if len(results) != len(keys):
                raise ValueError("Prediction count mismatch")
        except (ValueError, RuntimeError, TypeError, ArithmeticError) as exc:
            if len(keys) == 1:
                failures.append({"article_id": keys[0], "reason": type(exc).__name__})
                return
            middle = len(keys) // 2
            infer(keys[:middle])
            infer(keys[middle:])
            return
        for key, result in zip(keys, results, strict=True):
            saved[key] = {"article_id": key, "input_fingerprint": hashes[key], **result}

    for offset in range(0, len(pending), 256):
        infer(pending[offset:offset + 256])
    if len(saved) + len(failures) != len(inputs):
        raise ValueError("Incomplete prediction accounting")
    output = {"model_version": manifest["version"], "model_run_id": model["model_run_id"],
              "predictions": [saved[key] for key in inputs if key in saved],
              "failures": failures, "corpus_size": len(inputs)}
    temporary = destination.with_suffix(".tmp")
    temporary.write_text(json.dumps(output, indent=2), encoding="utf-8")
    temporary.replace(destination)
    return destination


def run(workspace, output):
    if not workspace.is_file():
        raise ValueError("Missing annotation workspace.")
    with closing(open_workspace(workspace)) as conn:
        rows = list(articles(conn))
        status = readiness(rows)
        if not status["ready"]:
            raise ValueError(status["message"])
        held = [r for r in rows if r["annotation_role"] == HOLDOUT and r["relevance_label"] in ("0","1")]
        version = freeze(conn, expected_digest=fingerprint(held))
        frozen = snapshot(conn, version)
    # The corpus is immutable. Annotation IDs change on every explicit correction.
    identity = fingerprint([(r["article_id"], r["annotation_id"], r["relevance_label"],
                             r["headline"], r.get("description"), r["annotation_role"]) for r in rows])
    for path in output.glob("*/manifest.json"):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if (manifest.get("status") == "human_verified" and manifest.get("review_fingerprint") == identity
                and manifest["snapshot_fingerprint"] == frozen["fingerprint"]):
            return local_predictions(path, rows)
    report = train_verified(rows, frozen, output, review_fingerprint=identity)
    return local_predictions(output / report["version"] / "manifest.json", rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path, nargs="?", default=Path("data/ml/workspace/annotations.sqlite"))
    parser.add_argument("--output", type=Path, default=Path("data/ml/runs"))
    args = parser.parse_args()
    try:
        print(run(args.workspace, args.output))
    except ValueError as error:
        parser.exit(1, f"{error}\n")
