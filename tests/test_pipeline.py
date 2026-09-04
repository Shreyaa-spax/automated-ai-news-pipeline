import os
import unittest
import pandas as pd
from utils.text_utils import clean_title, clean_html, parse_date
from utils.url_utils import normalize_url, generate_article_id
from processing.relevance import RelevanceEvaluator

class TestPipelineComponents(unittest.TestCase):
    def test_url_normalization(self):
        url = "https://theresanaiforthat.com/news/2026/08/sample-article/?utm_source=test&ref=123"
        expected = "https://theresanaiforthat.com/news/2026/08/sample-article"
        self.assertEqual(normalize_url(url), expected)

    def test_article_id(self):
        url1 = "https://theresanaiforthat.com/news/2026/08/sample-article/?utm_source=test"
        url2 = "https://theresanaiforthat.com/news/2026/08/sample-article"
        self.assertEqual(generate_article_id(url1), generate_article_id(url2))

    def test_text_cleaning(self):
        html_input = "<h1>OpenAI Launches GPT-5 - TechCrunch</h1><p>Some news text here.</p>"
        self.assertIn("OpenAI Launches GPT-5", clean_html(html_input))
        self.assertEqual(clean_title("OpenAI Launches GPT-5 - TechCrunch"), "OpenAI Launches GPT-5")

    def test_relevance_evaluator(self):
        settings = {
            'keywords': {
                'ai': ['ai', 'gpt', 'llm', 'artificial intelligence'],
                'company_signals': ['launches', 'announces', 'funding', 'startup']
            }
        }
        evaluator = RelevanceEvaluator(settings)
        ai_score, comp_score, is_relevant, cat = evaluator.evaluate(
            "OpenAI announces new AI model GPT-5",
            "OpenAI has launched a groundbreaking generative AI model."
        )

        self.assertTrue(is_relevant)
        self.assertGreater(ai_score, 50.0)
        self.assertGreaterEqual(comp_score, 30.0)


if __name__ == "__main__":
    unittest.main()
