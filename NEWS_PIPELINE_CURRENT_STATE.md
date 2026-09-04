# AI News Pipeline Project — Current State Audit

**Generated Date**: August 30, 2026  
**Project Workspace**: `c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline`  

---

## Executive Summary

A comprehensive code and architecture inspection was performed across the entire **AI News Pipeline** codebase. The project contains a fully operational, production-grade daily ingestion, event clustering, ranking, deduplication, schema mapping, and PostgreSQL sync pipeline (`news/daily_pipeline.py`), as well as a bulk historical processing pipeline (`main.py`).

No existing files were modified or deleted during this inspection phase.

---

## 1. Existing System Components Identification

### 1. Existing Scraper Modules
- [base_scraper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/base_scraper.py): Abstract base class `BaseScraper` providing state tracking (`scrape_progress.json`), failed URL logging (`failed_urls.csv`), raw CSV appending (`data/raw/raw_news.csv`), and coverage reporting (`data/source_coverage_report.csv`).
- [generic_scraper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/generic_scraper.py): `GenericScraper` for HTML listing and article scraping via `BeautifulSoup` using CSS selectors configured per source.
- [rss_scraper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/rss_scraper.py): `RSSScraper` parsing feeds via `feedparser` with text cleaning and quality checks. *(Note: Contains line 98 `category` undefined variable bug)*.
- [theresanaiforthat_scraper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/theresanaiforthat_scraper.py): `TheresAnAIForThatScraper` specialized scraper for the AI tool directory portal.
- [scraper_runner.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/scraper_runner.py): `ScraperRunner` orchestrating multi-source scraping defined in [sources.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/sources.csv).
- [health_checker.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/scraper/health_checker.py): `SourceHealthChecker` testing source reachability and logging metrics to [source_health_report.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/source_health_report.csv).
- [source_fetcher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/source_fetcher.py): `SourceFetcher` used in the daily pipeline for concurrent RSS discovery across 68 sources with a 48-hour UTC lookback window.
- [source_registry.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/source_registry.py): `SourceRegistry` loading and filtering active news sources from [news_sources.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/news_sources.csv).
- [article_fetcher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/article_fetcher.py): `ArticleFetcher` downloading candidate article HTML concurrently in the daily pipeline.

### 2. Existing RSS / API Ingestion Modules
- [news_api_ingestor.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/ingestion/news_api_ingestor.py): `NewsAPIIngestor` querying `https://newsapi.org/v2/everything` using terms from [news_api_queries.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/news_api_queries.csv).
- [fast_fetcher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/ingestion/fast_fetcher.py): `FastArticleFetcher` leveraging `curl_cffi` Chrome impersonation for TLS fingerprinting and Cloudflare bypass.
- [consolidator.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/ingestion/consolidator.py): `DataConsolidator` merging web, RSS, and NewsAPI raw data into `data/raw/all_articles.csv`.
- [source_fetcher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/source_fetcher.py): Direct RSS parser and candidate fetcher for the daily pipeline.

### 3. Existing Article Extraction Code
- [article_extractor.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/article_extractor.py): `ArticleExtractor` extracting title, dek, author, raw content, and canonical URL.
- [deep_extractor.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/deep_extractor.py): `DeepArticleExtractor` implementing extraction fallback hierarchy (JSON-LD -> OpenGraph -> microdata -> `trafilatura` full text -> `BeautifulSoup`).
- [fast_fetcher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/ingestion/fast_fetcher.py): HTML downloader component.

### 4. Existing Cleaning / Normalization Code
- [cleaner.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/cleaner.py): `DataCleaner` for bulk dataset cleaning (URL normalization, HTML unescaping, dek mapping, date formatting, publisher mapping).
- [article_cleaner.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/article_cleaner.py): `ArticleCleaner` filtering bot challenge pages, Cloudflare blocks, navigation pages, and short content (<50 words).
- [article_validator.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/article_validator.py): `ArticleValidator` detecting non-article pages, login/cookie consent walls.
- [text_utils.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/utils/text_utils.py): Core text cleaning (`clean_title`, `clean_html`, `normalize_whitespace`, `parse_date`).
- [url_utils.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/utils/url_utils.py): Core URL utilities (`normalize_url`, `extract_domain`, `is_valid_url`, `generate_article_id`).

### 5. Existing Deduplication Code
- [deduplicator.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/deduplicator.py): `DataDeduplicator` performing Pandas-based URL and clean title exact deduplication for bulk datasets.
- [deduplicator.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/deduplicator.py): `MultiLevelDeduplicator` implementing 6-level deduplication for the daily pipeline:
  - **Level 1**: Exact URL Match
  - **Level 2**: Normalized URL Match
  - **Level 3**: Exact Clean Title Match
  - **Level 4**: Near-Duplicate Headline Similarity (`difflib.SequenceMatcher` >= 0.85)
  - **Level 5**: Event Cluster Deduplication
  - **Level 6**: Historical Database / Published Dataset Match
- [event_clusterer.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/event_clusterer.py): `EventClusterer` grouping articles covering the same real-world event based on entity overlap and headline similarity.

### 6. Existing Enrichment / LLM Code
- [llm_client.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/enrichment/llm_client.py): `BaseLLMClient` defining structured JSON prompts (`EXTRACTION_PROMPT`) and response parsing.
- [gemini_client.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/enrichment/gemini_client.py): `GeminiClient` wrapping Google Gemini API (`google-genai` SDK using `GEMINI_API_KEY`).
- [groq_client.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/enrichment/groq_client.py): `GroqClient` wrapping Groq API (`groq` SDK using `GROQ_API_KEY`).
- [summarizer.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/enrichment/summarizer.py): `ArticleSummarizer` producing 1–3 sentence factual summaries using LLMs or rule-based lead sentence extraction.
- [enrich_articles.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/enrichment/enrich_articles.py): `ArticleEnricher` executing batch enrichment for LLM category classification, summary generation, tag extraction, score calculation.

### 7. Existing PostgreSQL / Database Connection
- [upload_to_postgres.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/final/upload_to_postgres.py): Script utilizing `psycopg2` and `execute_values` to create the `ai_news` table and upsert records into PostgreSQL via `DATABASE_URL`.
- [publisher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/publisher.py): `PublisherResolver` querying PostgreSQL `"Publisher"` table to fetch live publisher CUIDs.
- [daily_pipeline.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/daily_pipeline.py): Stage 9 of `DailyNewsPipeline` syncing selected stories directly into PostgreSQL `"News"` table if `DATABASE_URL` is set.
- [news_schema_converter.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/news_schema_converter.py): Database lookup for `"Publisher"` and `"Topic"` tables to fetch live IDs during batch schema conversion.

### 8. Existing News Schema Mapping
- [schema_mapper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/schema_mapper.py): `DailySchemaMapper` mapping event clusters into exact 15-field Prisma `News` objects (`id`, `slug`, `title`, `dek`, `aiSummary`, `articleUrl`, `publisherId`, `category`, `filterTags`, `topics`, `publishedAt`, `upvotes`, `downvotes`, `createdAt`, `updatedAt`).
- [news_schema_converter.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/news_schema_converter.py): `NewsSchemaConverter` converting historical dataset [AI_NEWS_6200_COMPLETED.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/final/AI_NEWS_6200_COMPLETED.json) into Prisma-compliant [NEWS_SCHEMA_READY.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/final/NEWS_SCHEMA_READY.json).
- [schema_validator.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/schema_validator.py): `SchemaValidator` checking field types, non-null constraints, array structures, and CUID/UUID formats.

### 9. Existing Publisher / Topic Handling
- [publisher_mapper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/publisher_mapper.py): `PublisherMapper` containing static dictionary (`KNOWN_PUBLISHERS` with 25 key publishers) and domain fallback resolution.
- [publisher.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/publisher.py): `PublisherResolver` resolving source names and URLs against PostgreSQL or static fallback.
- [topic_mapper.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/processing/topic_mapper.py): `TopicMapper` inferring categories (`product_launch`, `model_release`, `funding`, `acquisition`, `partnership`, `research`, `investment`, `company_announcement`, `industry_news`, `regulation`) and matching controlled filter tags and topics via regular expressions.

### 10. Existing Configuration Files
- [news_settings.yaml](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/news_settings.yaml): Configures daily lookback window (48h), quota limits (min 20, target 25, max 30), directory paths, and event scoring weights.
- [settings.yaml](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/settings.yaml): Bulk pipeline settings (timeouts, rate limits, user-agents, paths).
- [news_sources.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/news_sources.csv): 68 verified, active AI news sources with credibility scores, RSS URLs, API URLs, crawl methods.
- [sources.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/sources.csv): 18 sources for bulk scraper runner.
- [news_api_queries.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/config/news_api_queries.csv): Search terms for NewsAPI ingestion.
- [.env](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/.env) & [.env.example](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/.env.example): Environment configuration (`GEMINI_API_KEY`, `GROQ_API_KEY`, `NEWS_API_KEY`, `DATABASE_URL`).

### 11. Existing Logging
- [logging_utils.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/utils/logging_utils.py): `setup_logger` function configuring Python logging with console stream and file handlers.
- `logs/`: Directory housing log files (`scraper.log`, `cleaning.log`, `daily_pipeline.log`).

### 12. Existing Scheduling / Automation
- [daily_pipeline.py](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/news/daily_pipeline.py): Automated `DailyNewsPipeline` runnable via CLI (`python main.py daily`).
- *(Note: Triggering is currently CLI-based; no Windows Task Scheduler script or OS cron file is committed to the repo yet)*.

### 13. Existing Historical News Data
- `data/final/AI_NEWS_6200.csv` & `AI_NEWS_6200.json`: 6,200 raw historical news records.
- `data/final/AI_NEWS_6200_COMPLETED.csv`, `AI_NEWS_6200_COMPLETED.json`, `AI_NEWS_6200_COMPLETED.jsonl`: Completed full text historical dataset (6,200 records).
- `data/final/AI_NEWS_6200_VERIFICATION_REPORT.json`: Verification report.
- `data/final/publishers.csv`: Publisher mapping metadata.
- `data/historical/`: Reserved directory for daily pipeline execution history.

### 14. Existing Final CSV / JSON Output
- `data/final/NEWS_SCHEMA_READY.csv` & `NEWS_SCHEMA_READY.json`: Prisma News schema-compliant output.
- `data/final/news_prisma_import.csv`: Formatted dataset for Prisma import.
- `data/daily/final/selected_stories.json` & `selected_stories.csv`: Final outputs generated by the daily pipeline.

---

## 2. Detailed Pipeline Status Assessment

| Area | Status | Notes / Evidence |
| :--- | :---: | :--- |
| **Source Discovery & Ingestion** | **COMPLETE** | 68 active sources in `news_sources.csv`; RSS candidate discovery uses `curl_cffi` Cloudflare bypass and 48-hour UTC lookback filtering. |
| **Article Extraction** | **COMPLETE** | Full text extraction via `DeepArticleExtractor` (`trafilatura` + microdata + fallback). |
| **Cleaning & Validation** | **COMPLETE** | `ArticleCleaner` and `ArticleValidator` filter out bot challenges, cookie consent pages, and short/junk content. |
| **Deduplication** | **COMPLETE** | 6-Level Deduplication handles exact URLs, normalized URLs, clean titles, near-duplicate headlines (SequenceMatcher >= 0.85), event clusters, and historical published dataset checks. |
| **Event Clustering & Ranking** | **COMPLETE** | `EventClusterer` groups candidate articles into real-world story events; `EventRanker` ranks events and selects top 20–30 stories based on quota constraints and domain diversity. |
| **LLM Summarization & Tagging** | **COMPLETE** | `ArticleSummarizer` generates 1–3 sentence summaries using Gemini/Groq LLMs or rule-based fallback. |
| **News Schema Mapping** | **COMPLETE** | `DailySchemaMapper` formats selections to exact 15-field Prisma `News` objects (`id`, `slug`, `title`, `dek`, `aiSummary`, `articleUrl`, `publisherId`, `category`, `filterTags`, `topics`, `publishedAt`, `upvotes`, `downvotes`, `createdAt`, `updatedAt`). |
| **PostgreSQL Integration** | **COMPLETE** | Direct database sync in daily pipeline (Stage 9) and bulk script `upload_to_postgres.py` for Neon PostgreSQL. |
| **Automated Scheduler** | **PARTIAL** | Pipeline is fully executable via CLI (`python main.py daily`), but lacks a committed PowerShell / Windows Task Scheduler wrapper file for automatic daily cron execution. |
| **Legacy Scraper Bug** | **PARTIAL** | `scraper/rss_scraper.py` line 98 references an unassigned `category` variable (`'category': category`), which will crash if invoked via bulk scraper mode (`python main.py scrape`). |

---

## 3. Action Plan & Module Reusability Matrix

### What Already Works
- The daily news pipeline (`news/daily_pipeline.py`) works end-to-end.
- Candidate discovery, Cloudflare bypass fetching, deep extraction, cleaning, 6-level deduplication, event clustering, ranking, Prisma schema mapping, and PostgreSQL syncing are fully functional.

### What Partially Works
- `scraper/rss_scraper.py` needs a 1-line syntax fix (assigning `category` from source config).
- Daily execution relies on manual CLI invocation (`python main.py daily`).

### What Is Missing
- **Automation Scheduler Script**: A PowerShell script (`scripts/schedule_daily.ps1`) to register or execute `python main.py daily` automatically via Windows Task Scheduler.
- **Daily Archival Script**: A helper (`scripts/archive_daily_run.py`) to archive daily `selected_stories.json` into `data/historical/YYYY-MM-DD/` and append to the master historical dataset.

### Reusability Analysis

#### 1. Files to Reuse As-Is (DO NOT DUPLICATE)
- `config/news_sources.csv`
- `config/news_settings.yaml`
- `ingestion/fast_fetcher.py`
- `news/source_registry.py`
- `news/source_fetcher.py`
- `news/article_fetcher.py`
- `news/article_extractor.py`
- `news/article_cleaner.py`
- `news/relevance_filter.py`
- `news/deduplicator.py`
- `news/event_clusterer.py`
- `news/ranking.py`
- `news/schema_mapper.py`
- `news/daily_pipeline.py`
- `processing/deep_extractor.py`
- `processing/article_validator.py`
- `processing/publisher_mapper.py`
- `processing/topic_mapper.py`
- `processing/news_schema_converter.py`
- `enrichment/summarizer.py`
- `enrichment/gemini_client.py`
- `enrichment/groq_client.py`
- `utils/logging_utils.py`
- `utils/url_utils.py`
- `utils/text_utils.py`
- `data/final/upload_to_postgres.py`

#### 2. Files Needing Modification
- `scraper/rss_scraper.py`: Fix line 98 `NameError: name 'category' is not defined` by setting `category = self.source_config.get('category', 'AI')`.

#### 3. New Files Required
- `NEWS_PIPELINE_CURRENT_STATE.md`: *(This current file)*.
- `scripts/schedule_daily.ps1`: PowerShell automation wrapper for Windows Task Scheduler / Cron execution.
- `scripts/archive_daily_run.py`: Historical archival utility script.
