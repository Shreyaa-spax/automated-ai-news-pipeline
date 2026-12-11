"""Build explicitly marked provisional training rows outside the human audit groups."""

from __future__ import annotations

import argparse
import os
import sys

_SRC_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _SRC_DIR not in sys.path:
    sys.path.insert(0, _SRC_DIR)

from ml.paths import label_quality_audit_path, provisional_training_path, suggestion_queue_path
from ml.provisional_workflow import build_provisional_from_files


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suggestions", default=suggestion_queue_path())
    parser.add_argument("--audit", default=label_quality_audit_path())
    parser.add_argument("--output", default=provisional_training_path())
    args = parser.parse_args()
    if os.path.exists(args.output):
        parser.error(f"refusing to overwrite existing provisional file: {args.output}")
    if os.path.abspath(args.output) in {os.path.abspath(args.suggestions), os.path.abspath(args.audit), os.path.abspath(suggestion_queue_path())}:
        parser.error("provisional output must be separate from suggestions and audit sources")
    report = build_provisional_from_files(args.suggestions, args.audit, args.output)
    print("Created provisional data; no model was trained.")
    print(report)
    print(f"Output: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
