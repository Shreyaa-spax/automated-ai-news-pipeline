"""Make `src/` and the project root importable when scripts are run directly."""

from __future__ import annotations

import os
import sys


def project_root() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def src_dir() -> str:
    return os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def ensure_import_paths() -> str:
    root = project_root()
    src = src_dir()
    for path in (src, root):
        if path not in sys.path:
            sys.path.insert(0, path)
    return root
