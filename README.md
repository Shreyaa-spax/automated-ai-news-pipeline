# Automated Daily AI/Business News Ingestion & Processing Pipeline

An end-to-end production AI & Business News ingestion, processing, enrichment, event clustering, scoring, and storage pipeline. Built with Python, Pydantic data validation, PostgreSQL (Neon), and GitHub Actions.

---

## 🏗️ Architecture Overview

```text
       [ Configured Sources ]
          (config/news_sources.csv)
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 1: Discovery & Date Lookback  │  (crawler/ & source_fetcher.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 2: Fetching & Extraction      │  (article_fetcher.py & article_extractor.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 3: Quality & Challenge Filter │  (article_cleaner.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 4: AI & Business Relevance   │  (relevance_filter.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 5: Multi-Level Deduplication  │  (deduplicator.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 6: Event Clustering           │  (event_clusterer.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 7: Scoring & Ranking          │  (ranking.py — Top 20-30 stories)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 8 & 9: Schema & Pydantic Val  │  (schema_mapper.py & models/news_model.py)
   └──────────────────┬──────────────────┘
                      │
                      ▼
   ┌─────────────────────────────────────┐
   │ STAGE 10: PostgreSQL Sync & Reports │  (DailyNewsPipeline & init_db_schema.py)
   └─────────────────────────────────────┘
```

---

## 🚀 Production Entry Point

The primary production pipeline entry point is:

```bash
python main.py daily
```

### Supported CLI Flags

| Flag | Description |
| --- | --- |
| `python main.py daily` | Runs full daily pipeline and syncs to PostgreSQL if `DATABASE_URL` is set |
| `python main.py daily --test` | Runs test mode with a small subset of sources (8 sources) |
| `python main.py daily --dry-run` | Runs full pipeline and Pydantic validation without database write |
| `python main.py daily --config config/news_settings.yaml` | Specifies custom configuration YAML |

---

## 🛠️ Local Environment Setup

### 1. Requirements

- **Python Version**: Python 3.11 or 3.12 recommended.
- **PostgreSQL**: Local PostgreSQL or [Neon Serverless PostgreSQL](https://neon.tech/).

### 2. Installation

Clone the repository and install dependencies:

```bash
pip install -r requirements.txt
```

### 3. Environment Configuration

Copy `.env.example` to `.env` and configure your API keys:

```bash
cp .env.example .env
```

Set the required environment variables inside `.env`:

```env
GEMINI_API_KEY=your_gemini_api_key_here
GROQ_API_KEY=your_groq_api_key_here
NEWS_API_KEY=your_news_api_key_here
DATABASE_URL_NEWS=postgresql://user:password@ep-news-123456.us-east-1.aws.neon.tech/ai_news?sslmode=require
DATABASE_URL_ANALYTICS=postgresql://user:password@ep-analytics-123456.us-east-1.aws.neon.tech/ai_news_analytics?sslmode=require
LLM_PROVIDER=gemini
```

---

## 🗄️ Database Schema & Dual-DB Architecture

The daily pipeline connects to two independent PostgreSQL/Neon databases:
1. **Database 1 (News Production DB - `DATABASE_URL_NEWS`)**:
   - `"Publisher"`: Publisher domains, names, and identifiers.
   - `"Topic"`: Topic tags and categories.
   - `"News"`: Primary daily validated AI news stories.
2. **Database 2 (Analytics & Audit DB - `DATABASE_URL_ANALYTICS`)**:
   - `"DailyPipelineRun"`: Daily run metadata, KPI counts, and crawler statistics.
   - `"RejectedArticleAudit"`: Audit records for rejected or deduplicated candidates.


To initialize or verify the PostgreSQL database schema non-destructively:

```bash
python scripts/init_db_schema.py
```

---

## 🧪 Testing

Run the full test suite using Python `unittest` or `pytest`:

```bash
# Using pytest
pytest -q

# Or using unittest
python -m unittest discover tests
```

To compile all Python files and verify syntax integrity:

```bash
python -m compileall .
```

---

## ⚡ GitHub Actions Automated Ingestion

The repository includes an automated daily workflow configured in `.github/workflows/daily-news.yml`.

### Workflow Capabilities
- **Scheduled Trigger**: Runs automatically every day at 06:00 UTC.
- **Manual Trigger**: Can be dispatched manually via the GitHub Actions UI with custom options (`test_mode`, `dry_run`).
- **Concurrency Control**: Prevents duplicate parallel pipeline executions.
- **Report Artifacts**: Uploads `daily_report.json`, `validation_report.json`, `selection_audit.json`, and `rejected_audit.json` as job artifacts.

### Required GitHub Secrets

Configure the following Repository Secrets in GitHub (`Settings` -> `Secrets and variables` -> `Actions`):

- `GEMINI_API_KEY`
- `GROQ_API_KEY`
- `NEWS_API_KEY`
- `DATABASE_URL`

See [DEPLOYMENT.md](file:///c:/Users/shrey/.gemini/antigravity/scratch/ai_news_pipeline/DEPLOYMENT.md) for step-by-step deployment instructions.

---

## 📁 Output Artifacts & Directories

Generated daily outputs are written locally to `data/daily/final/`:
- `daily_report.json`: High-level metrics report for the run.
- `validation_report.json`: Pydantic data validation pass/fail details.
- `selected_stories.json` / `selected_stories.csv`: Final selected 20-30 top stories.
- `selection_audit.json`: Detailed scoring breakdown for selected stories.
- `rejected_audit.json`: Audited reasons for rejected or deduplicated candidates.

*(Note: Data output folders and log files are excluded from Git repository tracking via `.gitignore`.)*

---

## 📄 License

MIT License.
