from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from ml.collect_candidates import merge_candidate_rows
from signals.crawler import parse_news_feed


def test_merge_preserves_human_labels_and_appends_blank_candidates():
    labelled = [
        {
            "article_id": "old-1",
            "headline": "A company releases an AI product",
            "description": "Reviewed by a person",
            "canonical_url": "https://example.com/story?utm_source=feed",
            "publisher": "Publisher",
            "relevance_label": "1",
            "annotation_notes": "Human reviewed",
        }
    ]
    queue = [
        {
            "article_id": "old-1",
            "headline": "A company releases an AI product",
            "canonical_url": "https://example.com/story",
            "relevance_label": "",
        }
    ]
    fresh = [
        {
            "article_id": "new-1",
            "headline": "Football final result",
            "canonical_url": "https://example.com/sports",
            "relevance_label": "",
        },
        {
            "article_id": "new-2",
            "headline": "AI article duplicate",
            "canonical_url": "https://example.com/story?another=tracking",
            "relevance_label": "",
        },
    ]

    rows, conflicts = merge_candidate_rows(fresh, queue, labelled)
    by_url = {row["canonical_url"].split("?")[0]: row for row in rows}
    assert len(rows) == 2
    assert by_url["https://example.com/story"]["relevance_label"] == "1"
    assert by_url["https://example.com/story"]["annotation_notes"] == "Human reviewed"
    assert by_url["https://example.com/sports"]["relevance_label"] == ""
    assert conflicts == []


def test_merge_keeps_existing_human_value_on_conflict():
    labelled = [{"article_id": "a", "canonical_url": "https://example.com/a", "relevance_label": "1"}]
    queue = [{"article_id": "a", "canonical_url": "https://example.com/a", "relevance_label": "0"}]
    rows, conflicts = merge_candidate_rows([], queue, labelled)
    assert rows[0]["relevance_label"] == "1"
    assert conflicts == ["url:https://example.com/a:relevance_label"]


def test_candidate_lookback_filters_old_records_without_changing_default():
    recent = format_datetime(datetime.now(timezone.utc) - timedelta(days=5))
    old = format_datetime(datetime.now(timezone.utc) - timedelta(days=40))
    xml = f"""<rss version="2.0"><channel>
      <item><title>Recent AI story</title><link>https://example.com/recent</link><pubDate>{recent}</pubDate><description>Recent summary</description></item>
      <item><title>Older sports story</title><link>https://example.com/old</link><pubDate>{old}</pubDate><description>Old summary</description></item>
    </channel></rss>"""

    windowed = parse_news_feed("Test", "https://example.com/feed", xml, require_fresh=False, lookback_days=30)
    unbounded = parse_news_feed("Test", "https://example.com/feed", xml, require_fresh=False)
    assert [row["source"]["url"] for row in windowed] == ["https://example.com/recent"]
    assert len(unbounded) == 2
