"""Train five provisional models only when a human-verified holdout is ready."""

from __future__ import annotations

import argparse
import json
import os
import sys

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.paths import human_verified_evaluation_path, provisional_training_path
from ml.provisional_workflow import (
    load_human_evaluation_rows,
    load_provisional_rows,
    train_and_evaluate_provisional,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", default=provisional_training_path())
    parser.add_argument("--evaluation", default=human_verified_evaluation_path())
    parser.add_argument("--no-save", action="store_true")
    parser.add_argument("--min-eval-per-class", type=int, default=10)
    args = parser.parse_args()
    if not os.path.exists(args.training):
        print(json.dumps({"ok": False, "status": "missing_provisional_data", "message": f"Create {args.training} first."}, indent=2))
        return 2
    result = train_and_evaluate_provisional(
        load_provisional_rows(args.training),
        load_human_evaluation_rows(args.evaluation),
        persist=not args.no_save,
        min_eval_per_class=args.min_eval_per_class,
    )
    print(json.dumps({key: value for key, value in result.items() if key != "models"}, indent=2, default=str))
    if not result.get("ok"):
        print("No models were fit and no evaluation report was written.")
        return 2
    print("Metrics use only human-verified evaluation labels; model selection was not performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
