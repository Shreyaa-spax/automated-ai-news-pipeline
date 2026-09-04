# GitHub & GitHub Actions Deployment Guide

This guide provides step-by-step instructions for deploying the **AI News Ingestion Pipeline** to GitHub and setting up automated GitHub Actions runs.

---

## 📋 Pre-Flight Checklist

Before initializing Git or pushing to GitHub, verify that your local workspace is clean:

```bash
# 1. Verify compilation
python -m compileall .

# 2. Run unit tests
python -m unittest discover tests

# 3. Run dry-run test mode of daily pipeline
python main.py daily --test --dry-run
```

All three commands should succeed cleanly without errors.

---

## 🔑 GitHub Secrets Configuration

Before running the automated daily workflow, you must set up your environment secrets in your GitHub Repository.

1. Go to your repository on GitHub.
2. Click **Settings** -> **Secrets and variables** -> **Actions**.
3. Click **New repository secret** for each of the following required environment variables:

| Secret Name | Description | Example Value |
| --- | --- | --- |
| `GEMINI_API_KEY` | Google Gemini API key for story summarization & enrichment | `AIzaSy...` |
| `GROQ_API_KEY` | Groq API key for fallback LLM summarization | `gsk_...` |
| `NEWS_API_KEY` | News API key for candidate fetching | `641c96...` |
| `DATABASE_URL_NEWS` | Database 1: News Production PostgreSQL/Neon connection string | `postgresql://user:pass@ep-news-123456.us-east-1.aws.neon.tech/ai_news?sslmode=require` |
| `DATABASE_URL_ANALYTICS` | Database 2: Analytics & Audit PostgreSQL/Neon connection string | `postgresql://user:pass@ep-analytics-123456.us-east-1.aws.neon.tech/ai_news_analytics?sslmode=require` |
| `DATABASE_URL` | *(Optional Fallback)* Single PostgreSQL database connection string | `postgresql://user:pass@ep-sample-123456.us-east-1.aws.neon.tech/ai_news?sslmode=require` |


> [!IMPORTANT]
> Do NOT wrap connection string values or API keys in quotes when saving them in GitHub Secrets.

---

## 🚀 Step-by-Step GitHub Setup & Push

If your workspace is not yet a Git repository, initialize Git and push to GitHub:

### Step 1: Initialize Git & Commit Code

```bash
git init
git branch -M main
git add .
```

Verify that `.env` and large data files are excluded:

```bash
git status
```

*Expected output*: `.env`, `AI_News_Zip.zip`, `data/daily/`, and `data/historical/` should **NOT** appear under untracked files or staged files.

Commit your changes:

```bash
git commit -m "feat: prepare AI news daily pipeline for production deployment to GitHub Actions"
```

### Step 2: Connect to Remote & Push

Create a new private or public repository on GitHub (without initializing it with a README or .gitignore), then link and push:

```bash
git remote add origin https://github.com/YOUR_USERNAME/YOUR_REPOSITORY_NAME.git
git push -u origin main
```

---

## ⚙️ Triggering the GitHub Actions Workflow

Once pushed, your workflow will be available in GitHub:

1. Open your repository on GitHub and click the **Actions** tab.
2. In the left sidebar, select **Daily AI News Ingestion Pipeline**.
3. To test immediately, click **Run workflow**, choose options (e.g. `test_mode: true`), and click **Run workflow**.
4. The pipeline will also execute automatically every day at **06:00 UTC**.

---

## 📊 Viewing Daily Reports & Artifacts

After a workflow run completes:

1. Click on the completed run in the **Actions** tab.
2. Scroll down to the **Artifacts** section.
3. Download `daily-pipeline-reports.zip` to review `daily_report.json`, `validation_report.json`, and audit logs.

---

## ❓ Troubleshooting

### Database Sync Connection Failures
- Ensure your Neon database is active and allows SSL connections (`?sslmode=require`).
- Verify that `DATABASE_URL` secret is correctly formatted without leading/trailing whitespace.

### Pipeline Timeout or Memory Usage
- The workflow has a built-in timeout of 45 minutes and concurrency locking (`cancel-in-progress: false`) to prevent race conditions during database insertions.
