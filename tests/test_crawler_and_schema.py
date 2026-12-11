from datetime import datetime, timezone
from email.utils import format_datetime

from schemas.records import job_record, paper_record, product_record, startup_record
from signals.crawler import parse_news_feed


def _sample_rss():
    fresh = format_datetime(datetime.now(timezone.utc))
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Feed</title>
    <item>
      <title>OpenAI launches a new model</title>
      <link>https://example.com/ai-story</link>
      <pubDate>{fresh}</pubDate>
      <description>An artificial intelligence product update.</description>
    </item>
    <item>
      <title>Local weather update</title>
      <link>https://example.com/weather</link>
      <pubDate>Mon, 01 Jan 2001 12:00:00 GMT</pubDate>
      <description>Rain is expected tomorrow.</description>
    </item>
  </channel>
</rss>
"""


def test_parse_news_feed_freshness_default_keeps_existing_behaviour():
    records = parse_news_feed("Test", "https://example.com/feed", _sample_rss(), require_fresh=True)
    urls = {row["source"]["url"] for row in records}
    assert "https://example.com/weather" not in urls
    for row in records:
        assert row["schemaVersion"] == "1.0"
        assert row["recordType"] == "NEWS"
        assert "title" in row["content"]
        assert "published_date" in row["content"]


def test_parse_news_feed_candidate_mode_keeps_historical_articles():
    records = parse_news_feed("Test", "https://example.com/feed", _sample_rss(), require_fresh=False)
    urls = {row["source"]["url"] for row in records}
    assert "https://example.com/ai-story" in urls
    assert "https://example.com/weather" in urls


def test_robust_expansion_parser_recovers_permalink_and_alternate_links_with_rejection_reasons():
    xml = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom" xmlns:content="http://purl.org/rss/1.0/modules/content/">
      <entry><title>Recovered headline</title><id>https://news.test/recovered</id>
        <content type="html">&lt;p&gt;AI story&amp;amp; details&lt;/p&gt;</content></entry>
      <entry><title>Linked headline</title><links><link rel="alternate" href="https://news.test/linked"/></links>
        <summary>Summary</summary></entry>
      <entry><title>Same normalized link</title><link href="https://news.test/linked/?utm_source=rss"/>
        <summary>Duplicate summary</summary></entry>
      <entry><title>Missing article URL</title></entry>
      <entry><id>urn:opaque:empty</id></entry>
      <entry><description>Content but no article permalink</description><id>urn:opaque:record</id></entry>
    </feed>"""
    records, diagnostics = parse_news_feed(
        "Test", "https://news.test/feed", xml, require_fresh=False,
        fallback_to_feed_url=False, robust_fields=True, return_diagnostics=True,
    )
    assert {record["source"]["url"] for record in records} == {
        "https://news.test/recovered", "https://news.test/linked"
    }
    assert diagnostics["missing_content"] == 1
    assert diagnostics["missing_article_url"] == 2
    assert diagnostics["duplicate_url"] == 1
    assert diagnostics["accepted"] == 2


def test_existing_record_factories_still_work():
    startup = startup_record("YC", "https://example.com", "OpenAI", 300)
    product = product_record("Tools", "https://example.com", "OpenAI", "PAID")
    paper = paper_record("Paper", ["A"], "https://arxiv.org/x")
    job = job_record("OpenAI", "2026-01-01T00:00:00Z", True, "Engineering")
    assert startup["recordType"] == "STARTUP"
    assert product["recordType"] == "PRODUCT"
    assert paper["recordType"] == "RESEARCH_PAPER"
    assert job["recordType"] == "JOB"


def test_no_database_writes_in_ml_hook():
    from ml.integrate import apply_news_ml

    records = [
        {
            "schemaVersion": "1.0",
            "recordType": "NEWS",
            "source": {"name": "Test", "url": "https://example.com/x"},
            "content": {"title": "Hello", "text": "World", "published_date": ""},
        }
    ]
    out, report = apply_news_ml(records, mode="disabled")
    assert out == records
    assert "database" not in str(report).lower()
