"""Path-isolation tests for the NewsLens ML helpers.

These tests prove three properties:

1. Every ML artifact/data location is configurable through its environment
   override (``NEWSLENS_ML_RAW_DIR``, ``NEWSLENS_ML_PROCESSED_DIR``,
   ``NEWSLENS_ML_MODELS_DIR``, ``NEWSLENS_ML_REPORTS_DIR``).
2. ``ensure_ml_dirs`` materialises *only* the configured locations, so with the
   overrides set it writes nothing into the real project ``data/ml`` tree.
3. Importing ``ml.paths`` / ``ml.config`` has no filesystem side effects.

The real ``data/ml`` tree (holding the five provisional joblibs) is snapshotted
byte-for-byte and asserted unchanged. Nothing is written outside ``tmp_path``.
"""

from __future__ import annotations

import hashlib
import os
import pathlib
import subprocess
import sys

from ml import config, paths

PROJECT_ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
REAL_ML_DIR = PROJECT_ROOT / "data" / "ml"

# Env override -> the sub-directory it should map to under the redirect root.
OVERRIDES = {
    "NEWSLENS_ML_RAW_DIR": "raw",
    "NEWSLENS_ML_PROCESSED_DIR": "processed",
    "NEWSLENS_ML_MODELS_DIR": "models",
    "NEWSLENS_ML_REPORTS_DIR": "reports",
}


def _snapshot(root: pathlib.Path) -> dict[str, str]:
    """Map every file under ``root`` to its sha256, plus a marker per directory."""
    snapshot: dict[str, str] = {}
    if not root.exists():
        return snapshot
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            snapshot[f"{path.relative_to(root)}/"] = "<dir>"
        else:
            snapshot[str(path.relative_to(root))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return snapshot


def _set_all_overrides(monkeypatch, root: pathlib.Path) -> None:
    for env_var, subdir in OVERRIDES.items():
        monkeypatch.setenv(env_var, str(root / subdir))


def _clear_all_overrides(monkeypatch) -> None:
    for env_var in OVERRIDES:
        monkeypatch.delenv(env_var, raising=False)


def test_path_helpers_honor_env_overrides(tmp_path, monkeypatch):
    _set_all_overrides(monkeypatch, tmp_path)

    assert paths.raw_dir() == str(tmp_path / "raw")
    assert paths.processed_dir() == str(tmp_path / "processed")
    assert paths.models_dir() == str(tmp_path / "models")
    assert paths.reports_dir() == str(tmp_path / "reports")

    # Derived helpers must follow the overridden reports / raw directories.
    assert paths.classification_reports_dir() == str(tmp_path / "reports" / "classification_reports")
    assert paths.confusion_matrices_dir() == str(tmp_path / "reports" / "confusion_matrices")
    assert paths.candidates_json_path() == str(tmp_path / "raw" / "candidates.json")


def test_defaults_are_unchanged_without_overrides(monkeypatch):
    _clear_all_overrides(monkeypatch)

    default_root = os.path.join(paths.project_root(), "data", "ml")
    assert paths.raw_dir() == os.path.join(default_root, "raw")
    assert paths.processed_dir() == os.path.join(default_root, "processed")
    assert paths.models_dir() == os.path.join(default_root, "models")
    assert paths.reports_dir() == os.path.join(default_root, "reports")


def test_blank_override_falls_back_to_default(tmp_path, monkeypatch):
    # An explicitly empty / whitespace-only override must behave as unset.
    monkeypatch.setenv("NEWSLENS_ML_RAW_DIR", "   ")
    assert paths.raw_dir() == os.path.join(paths.project_root(), "data", "ml", "raw")


def test_config_and_paths_share_the_same_model_directory(tmp_path, monkeypatch):
    _clear_all_overrides(monkeypatch)
    assert config.models_directory() == paths.models_dir()

    override = tmp_path / "custom_models"
    monkeypatch.setenv("NEWSLENS_ML_MODELS_DIR", str(override))
    assert config.models_directory() == str(override)
    assert paths.models_dir() == str(override)
    assert config.models_directory() == paths.models_dir()


def test_ensure_ml_dirs_creates_only_configured_directories(tmp_path, monkeypatch):
    _set_all_overrides(monkeypatch, tmp_path)
    paths.ensure_ml_dirs()

    for subdir in ("raw", "processed", "models", "reports"):
        assert (tmp_path / subdir).is_dir()
    assert (tmp_path / "reports" / "classification_reports").is_dir()
    assert (tmp_path / "reports" / "confusion_matrices").is_dir()


def test_ensure_ml_dirs_writes_nothing_to_project_data_ml(tmp_path, monkeypatch):
    real_before = _snapshot(REAL_ML_DIR)

    _set_all_overrides(monkeypatch, tmp_path)
    paths.ensure_ml_dirs()
    paths.ensure_ml_dirs()  # idempotent; second call must also write nothing

    assert _snapshot(REAL_ML_DIR) == real_before


def test_import_has_no_filesystem_side_effects(tmp_path):
    real_before = _snapshot(REAL_ML_DIR)
    redirect = tmp_path / "redirected"

    env = dict(os.environ)
    for env_var in OVERRIDES:
        env.pop(env_var, None)
    for env_var, subdir in OVERRIDES.items():
        env[env_var] = str(redirect / subdir)
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(SRC_DIR), env.get("PYTHONPATH", "")) if part
    )

    completed = subprocess.run(
        [sys.executable, "-c", "import ml.paths, ml.config"],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr

    # Importing the modules must not create any directory, anywhere.
    assert not redirect.exists()
    assert _snapshot(REAL_ML_DIR) == real_before
