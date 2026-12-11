from __future__ import annotations

import ast
import asyncio
import csv
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path

import pytest

import export as export_module
from llm import orchestrator
from resolver import entity_resolver
from signals import crawler

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# 1. LLM orchestrator retry & fallback tests (mocked, no live API calls)
# ---------------------------------------------------------------------------


def test_call_with_retry_retries_transient_errors_and_succeeds(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(delay: float):
        sleeps.append(delay)

    monkeypatch.setattr(orchestrator.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(orchestrator.random, "uniform", lambda a, b: 0.5)

    attempts = 0

    async def flaky_provider(text: str) -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RuntimeError("HTTP 429 Too Many Requests")
        return f"ok:{text}"

    result = asyncio.run(orchestrator.call_with_retry(flaky_provider, "hello", retries=3))
    assert result == "ok:hello"
    assert attempts == 3
    assert sleeps == [1.5, 2.5]


def test_call_with_retry_does_not_retry_non_transient_errors(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(delay: float):
        sleeps.append(delay)

    monkeypatch.setattr(orchestrator.asyncio, "sleep", fake_sleep)

    attempts = 0

    async def bad_provider(text: str) -> str:
        nonlocal attempts
        attempts += 1
        raise ValueError("Malformed prompt")

    with pytest.raises(ValueError, match="Malformed prompt"):
        asyncio.run(orchestrator.call_with_retry(bad_provider, "hello", retries=3))
    assert attempts == 1
    assert sleeps == []


def test_call_with_fallback_uses_retry_then_falls_back_to_next_provider(monkeypatch):
    sleeps: list[float] = []

    async def fake_sleep(delay: float):
        sleeps.append(delay)

    monkeypatch.setattr(orchestrator.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(orchestrator.random, "uniform", lambda a, b: 0.25)
    monkeypatch.setattr(orchestrator, "GEMINI_API_KEY", "fake-gemini")
    monkeypatch.setattr(orchestrator, "GROQ_API_KEY", "fake-groq")
    monkeypatch.setattr(orchestrator, "DEEPSEEK_API_KEY", None)

    gemini_calls = 0

    async def failing_gemini(text: str) -> str:
        nonlocal gemini_calls
        gemini_calls += 1
        raise RuntimeError("503 service unavailable")

    async def working_groq(text: str) -> str:
        return f"groq:{text}"

    monkeypatch.setattr(orchestrator, "call_gemini", failing_gemini)
    monkeypatch.setattr(orchestrator, "call_groq", working_groq)

    result = asyncio.run(orchestrator.call_with_fallback("payload"))
    assert gemini_calls == 4  # initial attempt + 3 retries
    assert len(sleeps) == 3
    assert result == {"provider": "Groq", "text": "groq:payload"}


def test_call_with_fallback_returns_mock_when_no_keys(monkeypatch):
    monkeypatch.setattr(orchestrator, "GEMINI_API_KEY", None)
    monkeypatch.setattr(orchestrator, "GROQ_API_KEY", None)
    monkeypatch.setattr(orchestrator, "DEEPSEEK_API_KEY", None)

    result = asyncio.run(orchestrator.call_with_fallback("payload"))
    assert result["provider"] == "MOCK"
    assert "text" in result


# ---------------------------------------------------------------------------
# 2. Entity resolver tests (expanded seed dict, no duplicate keys)
# ---------------------------------------------------------------------------


def test_entity_resolver_canonical_entities_has_no_duplicate_keys_and_over_50_entries():
    source_path = ROOT / "src" / "resolver" / "entity_resolver.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    dict_node = None
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "CANONICAL_ENTITIES":
                    dict_node = node.value
                    break
    assert isinstance(dict_node, ast.Dict)
    keys = [ast.literal_eval(k) for k in dict_node.keys]
    assert len(keys) == len(set(keys)), "Duplicate keys detected in CANONICAL_ENTITIES"
    assert len(entity_resolver.CANONICAL_ENTITIES) > 50


def test_entity_resolver_handles_suffixes_aliases_and_ampersands():
    assert entity_resolver.normalize_name("Together AI Co.") == "together ai"
    assert entity_resolver.normalize_name("OpenAI Company") == "openai"
    assert entity_resolver.resolve_entity("AWS") == "Amazon Web Services"
    assert entity_resolver.resolve_entity("Together Co.") == "Together AI"
    assert entity_resolver.resolve_entity("01.AI") == "01.AI"
    assert entity_resolver.resolve_entity("Weights & Biases Inc.") == "Weights & Biases"
    assert entity_resolver.resolve_entity("Weights and Biases") == "Weights & Biases"
    assert entity_resolver.resolve_entity("HuggingFace") == "Hugging Face"
    assert entity_resolver.resolve_entity("  Some New Startup  ") == "Some New Startup"
    assert entity_resolver.resolve_entity("") is None


# ---------------------------------------------------------------------------
# 3. Signals crawler selective ports & schema preservation tests
# ---------------------------------------------------------------------------


def test_crawler_does_not_introduce_fetch_article_text():
    assert not hasattr(crawler, "fetch_article_text")


def test_crawler_ai_keywords_include_expanded_terms_with_word_boundaries():
    assert crawler.is_ai_job("Senior MLOps Engineer", "Deploy models")
    assert crawler.is_ai_job("Robotics Software Engineer", "Autonomous navigation")
    assert crawler.is_ai_job("Founding Engineer", "Building agentic workflows with GenAI")
    assert crawler.is_ai_job("Staff AI Engineer", "")
    assert not crawler.is_ai_job("Senior Mailroom Coordinator", "Handle html mail")


def test_crawler_is_fresh_enforces_strict_24_hour_window():
    now = datetime.now(timezone.utc)
    assert crawler.is_fresh((now - timedelta(hours=23)).isoformat()) is True
    assert crawler.is_fresh((now - timedelta(hours=25)).isoformat()) is False
    assert crawler.is_fresh((now + timedelta(hours=1)).isoformat()) is False
    assert crawler.is_fresh("not-a-date") is False


def test_job_fingerprint_and_normalization_helpers():
    fp1 = crawler.job_fingerprint("OpenAI", "ML Engineer", "https://Example.com/jobs/1/")
    fp2 = crawler.job_fingerprint("OpenAI", "ML Engineer", "https://example.com/jobs/1")
    assert fp1 == fp2 == "url:https://example.com/jobs/1"

    fp_fallback = crawler.job_fingerprint("OpenAI", "ML Engineer!", "")
    assert fp_fallback == "job:openai ml engineer"

    remotive_source = {"name": "Remotive", "type": "api_json"}
    remotive_payload = json.dumps({
        "jobs": [{
            "title": "GenAI Engineer",
            "company_name": "Acme AI",
            "url": "https://remotive.com/jobs/1",
            "description": "Build generative ai tools",
            "publication_date": datetime.now(timezone.utc).isoformat(),
            "candidate_required_location": "Worldwide",
        }]
    })
    extracted = crawler.extract_jobs_for_source(remotive_source, remotive_payload)
    assert len(extracted) == 1
    title, company, url, desc, date_str, is_remote = crawler.normalize_job(remotive_source, extracted[0])
    assert title == "GenAI Engineer"
    assert company == "Acme AI"
    assert url == "https://remotive.com/jobs/1"
    assert is_remote is True

    rss_source = {"name": "We Work Remotely", "type": "rss"}
    title_rss, company_rss, _, _, _, remote_rss = crawler.normalize_job(
        rss_source,
        {"title": None, "link": None, "summary": None, "published": None},
    )
    assert title_rss == ""
    assert company_rss == "We Work Remotely"
    assert remote_rss is True


def test_crawl_news_and_jobs_backward_compatibility_and_report_and_schema(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    fresh_rfc = format_datetime(now - timedelta(hours=1))
    fresh_iso = (now - timedelta(hours=2)).isoformat()
    stale_iso = (now - timedelta(hours=30)).isoformat()
    created_ts = int((now - timedelta(hours=1)).timestamp())

    news_sources = [
        {"name": "Feed A", "url": "https://news.test/a.xml"},
        {"name": "Feed B", "url": "https://news.test/b.xml"},
        {"name": "Feed C", "url": "https://news.test/c.xml"},
    ]
    job_sources = [
        {"name": "Arbeitnow", "url": "https://jobs.test/arbeitnow.json", "type": "api_json"},
        {"name": "Remotive", "url": "https://jobs.test/remotive.json", "type": "api_json"},
        {"name": "We Work Remotely", "url": "https://jobs.test/wwr.rss", "type": "rss"},
    ]
    monkeypatch.setattr(crawler, "NEWS_SOURCES", news_sources)
    monkeypatch.setattr(crawler, "JOB_SOURCES", job_sources)

    rss_a = f"""<rss version="2.0"><channel>
      <item><title>AI Launch</title><link>https://news.test/story-1/</link><pubDate>{fresh_rfc}</pubDate><description>Summary 1</description></item>
      <item><title>AI Launch Dup</title><link>https://news.test/story-1/</link><pubDate>{fresh_rfc}</pubDate><description>Summary 1</description></item>
    </channel></rss>"""
    rss_b = f"""<rss version="2.0"><channel>
      <item><title>AI Launch Cross Dup</title><link>https://news.test/story-1</link><pubDate>{fresh_rfc}</pubDate><description>Summary 1</description></item>
      <item><title>Second Story</title><link>https://news.test/story-2</link><pubDate>{fresh_rfc}</pubDate><description>Summary 2</description></item>
    </channel></rss>"""

    arbeitnow_json = json.dumps({
        "data": [
            {
                "title": "MLOps Engineer",
                "company_name": "Alpha AI",
                "url": "https://jobs.test/1/",
                "description": "Kubernetes and MLOps",
                "created_at": created_ts,
                "remote": False,
            },
            {
                "title": "Accountant",
                "company_name": "Ledger Corp",
                "url": "https://jobs.test/2",
                "description": "Tax preparation",
                "created_at": created_ts,
                "remote": False,
            },
        ]
    })
    remotive_json = json.dumps({
        "jobs": [
            {
                "title": "MLOps Engineer",
                "company_name": "Alpha AI",
                "url": "https://jobs.test/1",  # duplicate of Arbeitnow ignoring trailing slash
                "description": "MLOps",
                "publication_date": fresh_iso,
                "candidate_required_location": "Anywhere",
            },
            {
                "title": "Old AI Role",
                "company_name": "Old Co",
                "url": "https://jobs.test/old",
                "description": "AI",
                "publication_date": stale_iso,
                "candidate_required_location": "Remote",
            },
        ]
    })
    wwr_rss = f"""<rss version="2.0"><channel>
      <item><title>Agentic AI Engineer at Beta Labs</title><link>https://jobs.test/3</link><pubDate>{fresh_rfc}</pubDate><description>Build agentic systems</description></item>
    </channel></rss>"""

    responses = {
        "https://news.test/a.xml": rss_a,
        "https://news.test/b.xml": rss_b,
        "https://news.test/c.xml": None,
        "https://jobs.test/arbeitnow.json": arbeitnow_json,
        "https://jobs.test/remotive.json": remotive_json,
        "https://jobs.test/wwr.rss": wwr_rss,
    }

    async def fake_fetch(session, url, timeout=30):
        return responses.get(url)

    monkeypatch.setattr(crawler, "fetch", fake_fetch)

    # Default return signatures remain plain lists for backward compatibility
    news_list = asyncio.run(crawler.crawl_news())
    jobs_list = asyncio.run(crawler.crawl_jobs())
    assert isinstance(news_list, list) and len(news_list) == 2
    assert isinstance(jobs_list, list) and len(jobs_list) == 2

    # Report mode and run_signal_pipeline inside isolated tmp_path
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("NEWSLENS_ML_MODE", "disabled")
    news_out, jobs_out = asyncio.run(crawler.run_signal_pipeline())

    assert len(news_out) == 2
    assert len(jobs_out) == 2

    # Condition 3 & 4: JOB records must NOT have content.title and must preserve schema
    for job in jobs_out:
        assert job["recordType"] == "JOB"
        assert "title" not in job["content"]
        assert set(job["content"].keys()) == {"company", "date", "is_remote", "role_family"}

    # Condition 4: export_jobs.csv columns must match existing contract
    export_module.export_dataset("Jobs", str(tmp_path / "data" / "jobs.json"))
    with open(tmp_path / "data" / "export_jobs.csv", "r", encoding="utf-8-sig") as f:
        header = next(csv.reader(f))
    assert header == [
        "collectedAt",
        "content.company",
        "content.date",
        "content.is_remote",
        "content.role_family",
        "recordType",
        "schemaVersion",
        "source.name",
        "source.url",
    ]

    report_path = tmp_path / "data" / "signal_source_report.json"
    assert report_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["freshnessWindowHours"] == 24
    assert report["news"]["total_unique"] == 2
    assert report["news"]["sources_with_fresh_records"] == 2
    assert report["news"]["sources"]["Feed C"]["status"] == "FETCH_FAILED"
    assert report["news"]["sources"]["Feed A"]["duplicates_removed"] == 1
    assert report["news"]["sources"]["Feed B"]["duplicates_removed"] == 1
    assert report["jobs"]["total_unique"] == 2
    assert report["jobs"]["sources"]["Arbeitnow"]["fresh"] == 2
    assert report["jobs"]["sources"]["Arbeitnow"]["ai"] == 1
    assert report["jobs"]["sources"]["Remotive"]["duplicates_removed"] == 1
    assert report["validation"]["strict_24_hour_filter"] is True


# ---------------------------------------------------------------------------
# 4. Architecture PDF generator tests
# ---------------------------------------------------------------------------


def test_generate_pdf_source_documents_implemented_architecture():
    source_path = ROOT / "src" / "utils" / "generate_pdf.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    top_defs = {node.name for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))}
    assert {"NumberedCanvas", "build_pdf"}.issubset(top_defs)
    for artifact in (
        "export_startups.csv",
        "export_products.csv",
        "export_research_papers.csv",
        "export_jobs.csv",
        "export_news.csv",
        "export_entity_mapping_log.csv",
        "signal_source_report.json",
    ):
        assert artifact in source
    assert "synced Google Sheets" not in source
    assert "Redis Bloom Filters" not in source


def test_generate_pdf_creates_valid_pdf(tmp_path):
    pytest.importorskip("reportlab")
    from utils.generate_pdf import build_pdf

    pdf_path = tmp_path / "architecture.pdf"
    build_pdf(str(pdf_path))
    assert pdf_path.is_file()
    content = pdf_path.read_bytes()
    assert content.startswith(b"%PDF-")
    assert len(content) > 2000
