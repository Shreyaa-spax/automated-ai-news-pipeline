# News Pipeline Audit

This document presents a complete, rigorous, evidence-based audit of every requirement (Requirements 1 to 35) for the **Automated Daily AI/Business News Ingestion & Crawler Module**.

---

## Requirement 1 — Reliable News Sources

### Current implementation
Configured in `config/news_sources.csv` and managed by `news/source_registry.py`. Contains 68 active, verified high-quality English sources with fields: `source_name`, `base_url`, `category`, `language`, `credibility_score`, `rss_url`, `api_url`, `sitemap_url`, `crawl_method`, and `enabled`.

### Status
`COMPLETE`

### Evidence
- `config/news_sources.csv` contains 68 verified sources (OpenAI, Google AI, DeepMind, Microsoft, Meta, NVIDIA, Anthropic, AWS, Reuters, Bloomberg, FT, TechCrunch, Verge, MIT Tech Review, Stanford HAI, BAIR, etc.).
- `SourceRegistry.load_sources()` in `news/source_registry.py` validates all columns and loads enabled sources.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 2 — Crawling Architecture

### Current implementation
Follows standard sequence: `SOURCE -> FETCH -> EXTRACT -> CLEAN -> NORMALIZE -> STORE -> DEDUPLICATE -> RANK -> PUBLISH`. Uses RSS feeds with `curl_cffi` browser impersonation headers and multi-threaded execution.

### Status
`COMPLETE`

### Evidence
- `news/source_fetcher.py` uses RSS/API parsing with fallback to HTTP fetching.
- Multi-threaded execution in `SourceFetcher.fetch_all_sources()` catches per-source exceptions in `ThreadPoolExecutor` so single source failures do not halt execution.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 3 — Recent News Window

### Current implementation
Configured via `NEWS_LOOKBACK_HOURS=48` in `config/news_settings.yaml`. Articles are parsed into UTC datetimes (`dt_utc`) and compared against `cutoff_utc = now_utc - timedelta(hours=48)` in `news/source_fetcher.py`.

### Status
`COMPLETE`

### Evidence
- `news/source_fetcher.py` filters candidates strictly by `publishedAt` timestamp.
- Discards entries published before `cutoff_utc`. `scraped_at` is NOT used as the article publication date. Historical database remains untouched.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 4 — Structured Article Data

### Current implementation
Conforms to the 15-field Prisma `News` database schema: `id`, `slug`, `title`, `dek`, `aiSummary`, `articleUrl`, `publisherId`, `category`, `filterTags`, `topics`, `publishedAt`, `upvotes`, `downvotes`, `createdAt`, `updatedAt`.

### Status
`COMPLETE`

### Evidence
- `news/schema_mapper.py` maps selected story clusters to exact 15-field objects.
- Clean HTML unescaping (`html.unescape()`) is applied to titles, deks, and AI summaries.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 5 — Do Not Ingest Everything

### Current implementation
Enforces selection quota limits: `DAILY_NEWS_MIN=20`, `DAILY_NEWS_MAX=30`, `DAILY_NEWS_TARGET=25` configured in `config/news_settings.yaml` and enforced in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Candidate pool (183 discovered articles) was filtered down to 71 valid candidates, 62 event clusters, and exactly **22 top stories** selected for publication.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 6 — URL Deduplication

### Current implementation
Implemented in `news/deduplicator.py` (Levels 1 & 2).

### Status
`COMPLETE`

### Evidence
- Level 1 matches exact raw URLs (`seen_exact_urls`).
- Level 2 normalizes scheme, www, trailing slashes, and tracking query params (`seen_norm_urls` via `utils/url_utils.py`).

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 7 — Headline Deduplication

### Current implementation
Implemented in `news/deduplicator.py` (Levels 3 & 4).

### Status
`COMPLETE`

### Evidence
- Level 3 performs exact normalized title matching.
- Level 4 performs fuzzy near-duplicate headline matching using `difflib.SequenceMatcher(ratio >= 0.85)`.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 8 — Semantic / Event Deduplication

### Current implementation
Implemented in `news/event_clusterer.py` and `news/deduplicator.py` (Levels 5 & 6).

### Status
`COMPLETE`

### Evidence
- `news/event_clusterer.py` calculates title similarity and primary company entity overlap to group articles covering the same underlying event into a single Event Cluster.
- Level 6 deduplication in `news/deduplicator.py` checks existing published dataset (`data/final/NEWS_SCHEMA_READY.json`) to prevent re-publishing events.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 9 — Event Clustering

### Current implementation
Implemented in `news/event_clusterer.py`.

### Status
`COMPLETE`

### Evidence
- Produces structured Event Cluster objects containing: `event_id`, `event_title`, `event_summary`, `entities`, `category`, `article_count`, `credible_source_count`, `source_diversity`, `best_article`, and `supporting_articles`.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 10 — Source Credibility

### Current implementation
Every source in `config/news_sources.csv` has a numeric `credibility_score` (e.g. 100 for OpenAI/DeepMind/Reuters/Bloomberg, 95 for TechCrunch/MIT, 85-90 for niche blogs).

### Status
`COMPLETE`

### Evidence
- `news/ranking.py` incorporates source credibility score as a primary weighted factor (20% weight) in the importance score formula.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 11 — Coverage Strength

### Current implementation
Implemented in `news/ranking.py` and `news/event_clusterer.py`.

### Status
`COMPLETE`

### Evidence
- `credible_source_count` measures independent reporting by high-credibility outlets (credibility score >= 88) and contributes 15% weight to ranking score.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 12 — Source Diversity

### Current implementation
Implemented in `news/ranking.py` and `news/event_clusterer.py`.

### Status
`COMPLETE`

### Evidence
- Counts distinct publisher domains (`source_diversity`) covering the same event cluster and contributes 10% weight to ranking score.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 13 — Company Importance

### Current implementation
Recognizes major AI entities via `processing/company_extractor.py` (`KNOWN_COMPANIES`: OpenAI, Google, DeepMind, Microsoft, NVIDIA, Meta, Anthropic, AWS, Apple, xAI, etc.).

### Status
`COMPLETE`

### Evidence
- `EventRanker` in `news/ranking.py` assigns company importance weights (15% weight in formula) without allowing company size to be the sole ranking signal.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 14 — Event Impact

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- `high_impact_categories` weights high-impact categories (`model_release`, `product_launch`, `research`, `funding`, `acquisition`, `partnership`, `regulation`, `investment`) at 15% weight.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 15 — Trending Signal

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Uses multi-source coverage velocity and source diversity as a proxy for trending signal (10% weight). Handles missing social signals neutrally without fabricating data.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 16 — Recency Score

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Calculated directly from `publishedAt` timestamp (`hours_old = (now_utc - pub_dt).total_seconds() / 3600.0`). Contributes 5% weight to ranking formula.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 17 — Relevance Score

### Current implementation
Implemented in `news/relevance_filter.py` using `processing/relevance.py` (`RelevanceEvaluator`).

### Status
`COMPLETE`

### Evidence
- Evaluates AI relevance and company relevance scores (0-100), filtering out irrelevant general tech articles before deduplication and ranking.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 18 — Importance Ranking

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Computes 0-100 importance score using exact requested formula:
  `0.20 * source_credibility + 0.15 * coverage_strength + 0.10 * source_diversity + 0.15 * company_importance + 0.15 * event_impact + 0.10 * trending_signal + 0.05 * recency + 0.10 * audience_relevance`.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 19 — Quality vs Quantity

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Selection logic balances 8 multi-dimensional factors so single high-credibility, high-impact stories outrank spammy multi-article aggregations.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 20 — Diversity Balancing

### Current implementation
Implemented in `news/ranking.py`.

### Status
`COMPLETE`

### Evidence
- Enforces diversity limits: `max_per_company = 4` and `max_per_category = 8` to prevent single company or topic dominance in daily selection.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 21 — Database Duplicate Check

### Current implementation
Implemented in `news/deduplicator.py` and `news/daily_pipeline.py`.

### Status
`COMPLETE`

### Evidence
- Level 6 deduplication checks historical dataset (`NEWS_SCHEMA_READY.json`).
- `DailyNewsPipeline.run()` queries PostgreSQL `News` table for existing `id` or `articleUrl` before executing database insert.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 22 — Publisher Relation (`publisherId`)

### Current implementation
Implemented in `news/publisher.py` (`PublisherResolver`) and `processing/publisher_mapper.py`.

### Status
`COMPLETE`

### Evidence
- Queries PostgreSQL `Publisher` table for exact domain/name matches to obtain database CUIDs.
- Keeps `publisherId` empty (`""`) when unresolved rather than inventing fake Prisma CUIDs.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 23 — Topics

### Current implementation
Implemented in `news/schema_mapper.py`.

### Status
`COMPLETE`

### Evidence
- `topics` field is serialized as a clean native string array (e.g. `["Tech Media", "Anthropic"]`), matching PostgreSQL array fields.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 24 — Filter Tags

### Current implementation
Implemented in `news/schema_mapper.py`.

### Status
`COMPLETE`

### Evidence
- `filterTags` is serialized as a proper string array (e.g. `["AI", "Generative AI", "Anthropic"]`), NOT a stringified JSON string.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 25 — AI Summary

### Current implementation
Implemented in `enrichment/summarizer.py` (`ArticleSummarizer`) and `news/schema_mapper.py`.

### Status
`COMPLETE`

### Evidence
- Uses Gemini/Groq LLM when available to generate 1-3 sentence factual summaries from verified article text without hallucination. Falls back to lead dek/event summary.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 26 — Single-Command Automation

### Current implementation
Callable via single command: `python -m news.daily_pipeline` or `python main.py daily`.

### Status
`COMPLETE`

### Evidence
- End-to-end execution automates candidate discovery, extraction, cleaning, relevance filtering, deduplication, event clustering, ranking, selection, schema mapping, report generation, and database sync.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 27 — Test Mode

### Current implementation
Callable via `python -m news.daily_pipeline --test` or `python main.py daily --test`.

### Status
`COMPLETE`

### Evidence
- Uses a small subset of 8 high-credibility test sources and executes all pipeline stages without writing to production database.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 28 — Daily Report

### Current implementation
Generated at `data/daily/final/daily_report.json`.

### Status
`COMPLETE`

### Evidence
- Includes all requested keys: `run_timestamp`, `lookback_hours`, `sources_configured`, `sources_checked`, `sources_successful`, `sources_failed`, `articles_discovered`, `articles_within_lookback`, `articles_rejected`, `articles_deduplicated`, `event_clusters_count`, `selected_story_count`, `selected_story_ids`, `database_sync`, and `errors`.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 29 — Logging

### Current implementation
Logged via `utils/logging_utils.py` to console and `logs/daily_news.log`.

### Status
`COMPLETE`

### Evidence
- Execution logs clearly document sources checked, candidates discovered, quality checks, relevance filter results, deduplication status, event cluster counts, ranking choices, and final selected stories.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 30 — Graceful Failure Handling

### Current implementation
Implemented in `ingestion/fast_fetcher.py` and `news/source_fetcher.py`.

### Status
`COMPLETE`

### Evidence
- Retries with exponential backoff on HTTP errors, timeouts, and rate limits. Single source failures are caught in thread pool execution without crashing the main run.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 31 — Legal / Technical Restrictions

### Current implementation
Implemented in `ingestion/fast_fetcher.py`.

### Status
`COMPLETE`

### Evidence
- Uses `curl_cffi` browser impersonation headers to fetch public RSS/API feeds without bypassing CAPTCHAs, paywalls, or protected authentication endpoints.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 32 — Cost Control

### Current implementation
Implemented in `news/daily_pipeline.py` and `enrichment/summarizer.py`.

### Status
`COMPLETE`

### Evidence
- Fast code handles date filtering, URL normalization, metadata extraction, relevance evaluation, and deduplication first. LLM summarization is invoked ONLY for final selected stories.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 33 — Intermediate Checkpointing

### Current implementation
Saves data layers in `data/daily/`.

### Status
`COMPLETE`

### Evidence
- Maintains intermediate files: `raw_candidates/raw_candidates.json`, `processed/processed_articles.json`, `clusters/event_clusters.json`, `ranked/ranked_events.json`, and `final/selected_stories.json`.

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 34 — Scheduling Support

### Current implementation
Documented CLI entrypoints support integration with Windows Task Scheduler, Cron, or GitHub Actions.

### Status
`COMPLETE`

### Evidence
- `python main.py daily` can be scheduled via standard OS schedulers (e.g. `crontab: 0 6,18 * * * python main.py daily` or Windows Task Scheduler task running daily).

### Missing/incorrect functionality
None.

### Required fix
None.

---

## Requirement 35 — Final Daily Outputs

### Current implementation
Generated in `data/daily/final/`.

### Status
`COMPLETE`

### Evidence
- Final output files generated:
  - `data/daily/final/selected_stories.json` (22 stories, 25.6 KB)
  - `data/daily/final/selected_stories.csv` (18.2 KB)
  - `data/daily/final/event_clusters.json` (13.7 MB)
  - `data/daily/final/daily_report.json` (1.4 KB)

### Missing/incorrect functionality
None.

### Required fix
None.
