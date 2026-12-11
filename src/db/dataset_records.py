"""Map validated pipeline envelopes to the PostgreSQL schema without database I/O."""

from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from urllib.parse import urlsplit, urlunsplit

from schemas.models import validate_record


DATASETS = {
    "STARTUP": "startups_resolved.json",
    "PRODUCT": "products.json",
    "RESEARCH_PAPER": "research_papers.json",
    "JOB": "jobs.json",
    "NEWS": "news.json",
}
TABLES = {
    "STARTUP": ("startups", "startup_id"),
    "PRODUCT": ("products", "product_id"),
    "RESEARCH_PAPER": ("research_papers", "paper_id"),
    "JOB": ("jobs", "job_id"),
    "NEWS": ("news_articles", "article_id"),
}
SECRET_FIELD = re.compile(
    r"password|passwd|secret|credential|token|apikey|authorization|cookie|databaseurl|dsn|rawresponse|privatekey",
    re.I,
)
URL_PATTERN = re.compile(r"(?:https?|postgres(?:ql)?(?:\+\w+)?)://[^\s<>\"']+", re.I)
CREDENTIAL_TEXT = re.compile(
    r"\bauthorization\s*[:=]\s*(?:bearer|basic)\s+[^\s,;]+|"
    r"\b(?:bearer|basic)\s+[\w.+/=-]+|"
    r"\b(?:api[_ -]?key|password|token|secret|authorization)\s*[:=]\s*[^\s,;]+|"
    r"\b(?:sk-(?:proj-)?|gsk_|gh[pousr]_|github_pat_|AIza)[\w-]{10,}",
    re.I,
)


class InvalidRecord(ValueError):
    """A safe reason code for a record rejected during preparation."""


def clean_url(value):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if "://" not in value and "." in value.split("/", 1)[0]:
        value = "https://" + value
    try:
        parts = urlsplit(value)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            return None
        if any(char.isspace() for char in parts.netloc):
            return None
        host = parts.hostname.encode("idna").decode("ascii")
        authority = f"[{host}]" if ":" in host else host
        if parts.port and (parts.scheme, parts.port) not in {("http", 80), ("https", 443)}:
            authority = f"{authority}:{parts.port}"
        return urlunsplit((parts.scheme, authority, parts.path.rstrip("/"), "", ""))
    except (UnicodeError, ValueError):
        return None


def hostname(url):
    return (urlsplit(url).hostname or "").removeprefix("www.") if url else None


def _redact_match(match):
    token = match.group()
    # English prose and public company slugs can resemble authentication tokens.
    # Keep the exception narrow. Authorization headers and encoded values stay private.
    if (re.fullmatch(r"[Bb]asic [a-zA-Z]+[.]?", token)
            and not re.search(r"(?i)authorization\s*:\s*$", match.string[:match.start()])
            and token.split()[1].rstrip(".").lower() in {
                "access", "amenities", "automation", "box", "coding", "content", "control",
                "functions", "learning", "math", "premise", "private", "problem", "question",
                "requirement", "technology", "tools", "training", "truth", "visual", "weakness",
            }):
        return token
    if (re.fullmatch(r"sk-(?:hynix|telecom|to-expand-ai)-[a-z0-9-]+", token)
            and re.search(r"https://(?:siliconangle\.com|the-decoder\.com)/[a-z0-9/-]*$",
                          match.string[:match.start()])):
        return token
    return "[redacted]"


def _archive_metadata(value, secrets):
    value = value.replace("\x00", "")
    for secret in secrets:
        value = value.replace(secret, "[redacted]")
    value = URL_PATTERN.sub(lambda match: clean_url(match[0]) or "[redacted]", value)
    return CREDENTIAL_TEXT.sub(_redact_match, value)


def sanitize(value, secrets):
    if isinstance(value, dict):
        return {
            sanitize(key, secrets): sanitize(item, secrets)
            for key, item in value.items()
            if not SECRET_FIELD.search(re.sub(r"[^a-zA-Z0-9]", "", key))
        }
    if isinstance(value, list):
        return [sanitize(item, secrets) for item in value]
    if isinstance(value, str):
        value = value.replace("\x00", "")
        for secret in secrets:
            value = value.replace(secret, "[redacted]")
        value = URL_PATTERN.sub(lambda match: clean_url(match[0]) or "[redacted]", value)
        return CREDENTIAL_TEXT.sub("[redacted]", value)
    return value


def stable_id(prefix, *parts):
    key = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return prefix + "_" + sha256(key.encode("utf-8")).hexdigest()


def timestamp(value, field, *, required=False):
    if not value and not required:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise InvalidRecord(f"invalid_{field}") from None
    # Legacy date-only and naive date strings are treated as UTC.
    return parsed.replace(tzinfo=parsed.tzinfo or timezone.utc).astimezone(timezone.utc)


def required_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise InvalidRecord(f"missing_{field}")
    return value.strip()


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    publisher_domain: str
    category: str
    feed_type: str = "api"

    @property
    def publisher_id(self):
        return stable_id("pub", self.publisher_domain)

    @property
    def feed_id(self):
        return stable_id("feed", self.url)


def source_catalog():
    from signals.crawler import JOB_SOURCES, NEWS_SOURCES
    from scrapers.papers import ARXIV_URL
    from scrapers.products import BASE_URL as PRODUCTS_URL
    from scrapers.startups import BASE_URL as STARTUPS_URL

    sources = [
        Source(item["name"], clean_url(item["url"]), hostname(item["url"]), "tech_media", "rss")
        for item in NEWS_SOURCES
    ] + [
        Source(item["name"], clean_url(item["url"]), hostname(item["url"]), "job_board",
               "api" if item.get("type") == "api_json" else "rss")
        for item in JOB_SOURCES
    ] + [
        Source("Y Combinator", clean_url(STARTUPS_URL), "ycombinator.com", "company_newsroom"),
        Source("AI Tools List", clean_url(PRODUCTS_URL), "github.com", "tech_media"),
        Source("ArXiv", clean_url(ARXIV_URL), "arxiv.org", "research_org", "atom"),
    ]
    return {source.name: source for source in sources}


@dataclass
class PreparedRecord:
    row: dict
    conflict_key: str
    source: Source | None


def prepare_record(record, kind, catalog, secrets):
    if not isinstance(record, dict) or record.get("recordType") != kind:
        raise InvalidRecord("unexpected_record_type")
    validated = validate_record(record)
    # Use the original envelope to preserve optional fields and original value types.
    raw = sanitize({key: record[key] for key in ("source", "content", "collectedAt", "schemaVersion", "recordType")
                    if key in record}, secrets)
    if kind == "NEWS" and isinstance(record.get("historical_provenance"), list):
        raw["historical_provenance"] = sanitize(record["historical_provenance"], secrets)
    safe = sanitize(validated, secrets)
    source = safe["source"] or {}
    origin = catalog.get(source.get("name"))
    if kind == "NEWS" and any(isinstance(entry, dict) and entry.get("method") == "publisher_wp_rest"
                              for entry in raw.get("historical_provenance", [])):
        origin = None  # A publisher archive is not evidence of an RSS feed match.
        if hostname(clean_url((validated.get("source") or {}).get("url"))) in {"siliconangle.com", "the-decoder.com"}:
            for section, field in (("source", "url"), ("content", "title"), ("content", "text")):
                original = validated[section].get(field)
                if isinstance(original, str):
                    raw[section][field] = safe[section][field] = _archive_metadata(original, secrets)
    url = clean_url(source.get("url"))
    content = safe["content"]
    # Reject JSON values PostgreSQL cannot represent.
    json.dumps(raw, allow_nan=False)
    row = {
        "raw_record": raw,
        "record_version": safe["schemaVersion"],
        "collected_at": timestamp(safe["collectedAt"], "collected_at", required=True),
    }
    publisher = origin.publisher_id if origin else None
    if kind == "NEWS":
        from ml.dataset_loader import article_id_for

        canonical = required_text(url, "article_url")
        headline = required_text(content.get("title"), "headline")
        row.update(
            article_id=article_id_for(canonical, headline, source.get("name")),
            canonical_url=canonical, raw_url=url,
            feed_id=origin.feed_id if origin else None, publisher=source.get("name"),
            headline=headline,
            description=content.get("text"), article_text=content.get("article_text"),
            published_at=timestamp(content.get("published_date"), "published_at"),
            event_id=content.get("event_id"), group_id=content.get("group_id"),
            heuristic_ai_hint=content.get("heuristic_ai_hint"),
        )
        return PreparedRecord(row, "canonical_url", origin)
    row["source_publisher_id"] = publisher
    if kind == "STARTUP":
        name = required_text(content.get("entityName"), "startup_name")
        domain = hostname(url)
        if domain == "ycombinator.com":
            domain = None
        count = (content.get("data") or {}).get("employeeCount")
        if count is not None and (type(count) is not int or not 0 <= count <= 2147483647):
            raise InvalidRecord("invalid_employee_count")
        row.update(startup_id=stable_id("st", domain or url or name.casefold()), domain=domain,
                   canonical_name=name, source_url=url, employee_count=count)
        return PreparedRecord(row, "domain" if domain else "startup_id", origin)
    if kind == "PRODUCT":
        name = required_text(content.get("productName"), "product_name")
        startup = content.get("startupName")
        pricing = (content.get("pricingModel") or "UNKNOWN").strip().upper()
        if pricing not in {"FREE", "FREEMIUM", "PAID", "TRIAL", "ENTERPRISE", "UNKNOWN"}:
            raise InvalidRecord("invalid_pricing_model")
        row.update(product_id=stable_id("pr", name.casefold(), (startup or "").strip().casefold(), url),
                   product_name=name, startup_name=startup, product_url=url, pricing_model=pricing)
        return PreparedRecord(row, "product_id", origin)
    if kind == "RESEARCH_PAPER":
        paper_url = required_text(clean_url(content.get("paper_url")), "paper_url")
        stars = content.get("github_stars")
        if stars is not None and not 0 <= stars <= 2147483647:
            raise InvalidRecord("invalid_github_stars")
        row.update(paper_id=stable_id("pp", paper_url), paper_url=paper_url,
                   title=required_text(content.get("title"), "paper_title"), authors=content.get("authors") or [],
                   github_url=clean_url(content.get("github_url")), github_stars=stars, summary=content.get("summary"),
                   published_date=timestamp(content.get("published_date"), "published_date"))
        return PreparedRecord(row, "paper_url", origin)
    company = required_text(content.get("company"), "company")
    role = required_text(content.get("role_family"), "role_family")
    posted = timestamp(content.get("date"), "posted_date", required=True)
    identity = (url,) if url else (company.casefold(), role.casefold(), posted.isoformat())
    row.update(job_id=stable_id("jb", *identity),
               company=company, role_family=role, posted_date=posted, is_remote=content["is_remote"], source_url=url)
    return PreparedRecord(row, "source_url" if url else "job_id", origin)


def prepare_dataset(records, kind, catalog):
    secrets = tuple(sorted(
        {value for key, value in os.environ.items() if len(value) >= 8 and SECRET_FIELD.search(
            re.sub(r"[^a-zA-Z0-9]", "", key))}, key=len, reverse=True
    ))
    prepared, issues = {}, []
    for number, record in enumerate(records, 1):
        try:
            item = prepare_record(record, kind, catalog, secrets)
        except (ValueError, TypeError, OverflowError) as exc:
            reason = str(exc) if isinstance(exc, InvalidRecord) else "schema_or_json_validation"
            issues.append({"row": number, "status": "rejected", "reason": reason})
            continue
        key = item.conflict_key, item.row[item.conflict_key]
        if key in prepared:
            issues.append({"row": number, "status": "duplicate", "reason": "identity_already_seen"})
            if item.row["collected_at"] <= prepared[key].row["collected_at"]:
                continue
        prepared[key] = item
    counts = Counter(issue["status"] for issue in issues)
    return list(prepared.values()), {
        "input": len(records), "ready": len(prepared), "rejected": counts["rejected"],
        "duplicates": counts["duplicate"], "unmapped_sources": sum(item.source is None for item in prepared.values()),
        "issues": issues,
    }
