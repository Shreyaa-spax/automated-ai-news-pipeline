# AI News Pipeline Project — Production Dry-Run Audit Report

**Generated Date**: September 1, 2026  
**Project Workspace**: `c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline`  

---

## Executive Summary

The production **Daily AI News Pipeline** was executed in `--dry-run` mode across all **68 configured enabled sources** with a 24-hour primary window and 48-hour fallback window.

All **25 selected stories** successfully passed Pydantic model validation (`Pydantic valid: 25`, `Pydantic invalid: 0`). Zero database write operations occurred (`dry_run: true`).

---

## 1. Metric Verification & Input Set Explanation

### Metric Breakdown

```text
============================================================
=== DAILY AI NEWS PIPELINE METRIC SUMMARY (24H LOOKBACK) ===
Sources configured: 68
Sources enabled: 68
Sources successfully fetched: 64
Sources failed: 4
Articles discovered: 1447
Articles extracted: 1447
Valid articles: 1136
AI/business relevant: 454
Duplicates removed: 83
Event clusters: 371
Final selected: 25
------------------------------------------------------------
24h candidates: 916
24h valid: 187
24h relevant: 71
24h relevant event clusters: 249
24h selected: 25
Fallback candidates: 531
Fallback selected: 0
Pydantic valid: 25
Pydantic invalid: 0
------------------------------------------------------------
Invalid article pages rejected: 211
Unverified publication dates rejected: 19
Date source distribution: {"jsonld": 326, "html_time": 61, "trafilatura": 966, "unverified": 19, "html_meta": 40, "rss": 35}
============================================================
```

### Input Set Explanation (`24h relevant` vs `24h relevant event clusters`)

- **`24h relevant = 71`**:
  - **Input Set**: Filtered set of individual articles extracted from the discovery stage that strictly passed the quality cleaner and AI/business relevance filter, whose published date falls within the primary 24-hour window.

- **`24h relevant event clusters = 249`**:
  - **Input Set**: Event clusters constructed in Stage 6 (`self.event_clusterer.cluster_articles(unique_articles)`).
  - **Pipeline Flow**: `valid_articles` -> `relevant_articles` -> `unique_articles` (deduplicated) -> `event_clusters`.
  - **Clustering Input**: Event clusters are formed **strictly from relevant AI/business articles**. They are NOT calculated from a broader un-filtered article pool.
  - **24h Classification**: An event cluster is classified as `24h relevant event cluster` if its lead/primary article (`best_article`) or any supporting article within that cluster was published within the 24-hour lookback window.

---

## 2. Output Files & Verification

Generated outputs in `data/daily/final/`:
- [selected_stories.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/selected_stories.json) (25 Pydantic-validated stories)
- [selected_stories.csv](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/selected_stories.csv)
- [selection_audit.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/selection_audit.json)
- [rejected_audit.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/rejected_audit.json)
- [daily_report.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/daily_report.json)
- [validation_report.json](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/data/daily/final/validation_report.json)

No database schema or historical dataset records were modified or deleted.
