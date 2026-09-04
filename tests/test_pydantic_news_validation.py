import unittest
from datetime import datetime, timezone, timedelta
from processing.models.news_model import NewsModel, validate_news_record, validate_news_batch

class TestPydanticNewsValidation(unittest.TestCase):

    def setUp(self):
        self.valid_record = {
            "id": "0f2d4b56461bfd91937a86c9470f713d",
            "slug": "nvidia-s-3-5b-mediatek-bet-reveals-its-plan",
            "title": "Nvidia’s $3.5B MediaTek bet reveals its plan for tackling Big Tech’s AI chip buildout",
            "dek": "Nvidia invests $3.5 billion into Taiwanese chipmaker MediaTek to tackle custom silicon competition.",
            "aiSummary": "Nvidia invests $3.5 billion into Taiwanese chipmaker MediaTek. The strategic partnership expands custom AI accelerator production.",
            "articleUrl": "https://techcrunch.com/2026/08/31/nvidias-3-5b-mediatek-bet",
            "publisherId": "cuid_12345",
            "category": "tech_media",
            "filterTags": ["AI", "NVIDIA"],
            "topics": ["Tech Media", "NVIDIA"],
            "publishedAt": "2026-08-31T15:15:25Z",
            "upvotes": 0,
            "downvotes": 0,
            "createdAt": "2026-08-31T15:15:25Z",
            "updatedAt": "2026-08-31T16:49:55Z",
            "source_name": "TechCrunch AI",
            "publisher_name": "TechCrunch",
            "freshness_tier": "latest_24h"
        }


    def test_01_valid_news_record_pass(self):
        is_valid, model, errs = validate_news_record(self.valid_record)
        self.assertTrue(is_valid)
        self.assertIsNotNone(model)
        self.assertEqual(len(errs), 0)

    def test_02_missing_title_fail(self):
        rec = dict(self.valid_record)
        rec["title"] = ""
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_03_invalid_article_url_fail(self):
        rec = dict(self.valid_record)
        rec["articleUrl"] = "not_a_url"
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_04_missing_publisher_id_check_db_fail(self):
        rec = dict(self.valid_record)
        rec["publisherId"] = ""
        is_valid, model, errs = validate_news_record(rec, check_publisher_db=True)
        self.assertFalse(is_valid)
        self.assertTrue(any(e["field"] == "publisherId" for e in errs))

    def test_05_string_instead_of_filter_tags_array_fail(self):
        rec = dict(self.valid_record)
        rec["filterTags"] = "AI, NVIDIA"
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_06_stringified_json_filter_tags_fail(self):
        rec = dict(self.valid_record)
        rec["filterTags"] = '["AI", "NVIDIA"]'
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_07_invalid_topics_type_fail(self):
        rec = dict(self.valid_record)
        rec["topics"] = 12345
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_08_invalid_published_at_fail(self):
        rec = dict(self.valid_record)
        rec["publishedAt"] = "invalid-date-string"
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_09_naive_datetime_normalization_pass(self):
        rec = dict(self.valid_record)
        rec["publishedAt"] = "2026-08-31 15:15:25" # Naive timestamp string
        is_valid, model, errs = validate_news_record(rec)
        self.assertTrue(is_valid)
        self.assertIsNotNone(model.publishedAt.tzinfo)

    def test_10_future_published_at_fail(self):
        rec = dict(self.valid_record)
        future_dt = (datetime.now(timezone.utc) + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rec["publishedAt"] = future_dt
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_11_empty_ai_summary_fail(self):
        rec = dict(self.valid_record)
        rec["aiSummary"] = ""
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_12_ai_summary_equal_to_dek_fail(self):
        rec = dict(self.valid_record)
        rec["aiSummary"] = rec["dek"]
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_13_invalid_category_fail(self):
        rec = dict(self.valid_record)
        rec["category"] = "unauthorized_fake_category"
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

    def test_14_generic_navigation_title_fail(self):
        rec = dict(self.valid_record)
        rec["title"] = "Google DeepMind"
        is_valid, model, errs = validate_news_record(rec)
        self.assertFalse(is_valid)

if __name__ == "__main__":
    unittest.main()
