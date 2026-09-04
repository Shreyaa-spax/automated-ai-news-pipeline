# Production Daily AI/Business News Ingestion & Crawler Pipeline

## Executive Overview
The **Automated Daily AI/Business News Pipeline** is an autonomous daily crawler and ranking system designed to continuously discover, extract, clean, deduplicate, cluster, rank, and publish the **top 20–30 most important AI/business news stories** from the last 24–48 hours.

---

## Active Codebase Structure

```
ai_news_pipeline/
│
├── config/
│   ├── news_sources.csv       # 68 verified AI/business sources
│   └── news_settings.yaml     # Pipeline parameters & scoring weights
│
├── news/                      # Live daily pipeline package
│   ├── source_registry.py     # Source loader
│   ├── source_fetcher.py      # Date filter & single-source helper
│   ├── article_fetcher.py     # Concurrent HTTP fetcher
│   ├── article_extractor.py   # Deep metadata & text extractor
│   ├── article_cleaner.py     # Quality & bot challenge filter
│   ├── relevance_filter.py    # AI & business relevance filter
│   ├── deduplicator.py        # 6-level deduplication engine
│   ├── event_clusterer.py     # Multi-article event clustering
│   ├── ranking.py             # 8-factor importance ranker (0-100)
│   ├── publisher.py           # PostgreSQL Publisher resolver
│   ├── schema_mapper.py       # Exact 15-field Prisma schema mapper
│   └── daily_pipeline.py      # Master orchestrator CLI
│
├── crawler/                   # Live Multi-Method Daily Discovery Engine
│   ├── crawler_manager.py     # Parallel discovery orchestrator
│   ├── source_runner.py       # Automatic failover cascade executor
│   ├── rss_fetcher.py         # RSS & Google RSS Search fallback fetcher
│   ├── web_fetcher.py         # Web HTML scraper fallback
│   ├── api_fetcher.py         # Source API fetcher
│   └── sitemap_fetcher.py     # XML sitemap fetcher
│
├── processing/                # Shared extraction & validation utilities
│   ├── article_validator.py   # Non-news, op-ed, and security challenge filter
│   ├── company_extractor.py   # Entity & major AI company extractor
│   ├── deep_extractor.py      # Structured JSON-LD / HTML parser
│   ├── publisher_mapper.py    # Publisher CUID mapping dictionary
│   └── relevance.py           # AI relevance evaluator
│
├── enrichment/                # Factual summarization utilities
│   ├── summarizer.py          # 1-3 sentence factual summarizer
│   ├── gemini_client.py       # Gemini API client
│   ├── groq_client.py         # Groq API client
│   └── llm_client.py          # Fallback LLM client
│
├── ingestion/
│   └── fast_fetcher.py        # Fast HTTP client with Chrome impersonation
│
├── utils/                     # Helper utilities
│   ├── logging_utils.py       # Structured logging setup
│   ├── url_utils.py           # URL normalization & domain parsing
│   ├── text_utils.py          # Title cleaning & date parsing
│   └── retry_utils.py         # Retry decorator
│
├── data/
│   ├── daily/                 # Live daily pipeline data layers
│   │   ├── raw_candidates/    # Raw discovered items
│   │   ├── processed/         # Structured extracted articles
│   │   ├── clusters/          # Event clusters
│   │   ├── ranked/            # Ranked event clusters
│   │   └── final/             # Production output files (selected_stories.json/csv, audits, reports)
│   └── historical/            # Canonical historical reference datasets (6,186 articles)
│       ├── NEWS_SCHEMA_READY.json
│       └── NEWS_SCHEMA_READY.csv
│
├── docs/                      # Documentation
│   ├── PROJECT_STATUS.md      # Live system status (this file)
│   ├── POST_CLEANUP_VALIDATION.md # Post-cleanup regression diagnosis & resolution report
│   └── archive/               # Legacy reports archive
│
├── legacy/                    # Preserved bulk pipeline code
│   └── bulk_pipeline/
│
├── main.py                    # Primary CLI runner
├── requirements.txt           # Python dependencies
├── README.md                  # Project documentation
├── .env                       # Local environment variables & API keys
├── .env.example               # Template environment variables
└── .gitignore                 # Git ignore rules
```

---

## Live System Execution Commands

### Test Mode (Fast validation on 8 test sources, 100% fetch success rate):
```bash
python main.py daily --test
```

### Full Production Daily Run (All 68 sources, 48h lookback, top 20–30 selection):
```bash
python main.py daily
```
