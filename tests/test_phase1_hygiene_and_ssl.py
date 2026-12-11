from __future__ import annotations

import logging
import ssl
from pathlib import Path

from scrapers.papers import create_ssl_context
from utils.logger import get_logger

ROOT = Path(__file__).resolve().parents[1]


def test_papers_ssl_context_enforces_certificate_and_hostname_verification():
    ctx = create_ssl_context()
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_get_logger_is_idempotent_and_respects_log_level(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    logger_a = get_logger("phase1.test")
    logger_b = get_logger("phase1.test")
    parent = logging.getLogger("ai_pipeline")

    assert logger_a is logger_b
    assert len(parent.handlers) == 1
    assert logger_a.level == logging.DEBUG

    monkeypatch.setenv("LOG_LEVEL", "INVALID_LEVEL")
    logger_c = get_logger("phase1.test")
    assert logger_c.level == logging.INFO


def test_root_env_example_has_expected_keys_and_no_secret_values():
    env_example = ROOT / ".env.example"
    assert env_example.is_file()
    entries = {}
    for raw_line in env_example.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        entries[key.strip()] = value.strip()

    for secret_key in ("GEMINI_API_KEY", "GROQ_API_KEY", "DEEPSEEK_API_KEY", "GITHUB_TOKEN"):
        assert secret_key in entries
        assert entries[secret_key] == ""
    assert entries.get("NEWSLENS_ML_MODE") == "disabled"
