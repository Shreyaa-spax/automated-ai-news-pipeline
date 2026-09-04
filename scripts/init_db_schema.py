import os
import sys
import re
import pandas as pd
import psycopg2
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from dotenv import load_dotenv
load_dotenv('.env')

from utils.logging_utils import setup_logger
from processing.publisher_mapper import KNOWN_PUBLISHERS, extract_domain

logger = setup_logger("scripts.init_db_schema")

def init_news_db(db_url: str):
    """Initializes and seeds Database 1: News Database (Publisher, Topic, News)."""
    logger.info("--- Initializing Database 1: News Database ---")
    try:
        conn = psycopg2.connect(db_url)
        conn.autocommit = False
        cursor = conn.cursor()
    except Exception as e:
        logger.error(f"Failed to connect to Database 1 (News DB): {e}")
        raise

    try:
        # 1. CREATE "Publisher" TABLE
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS "Publisher" (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                domain TEXT UNIQUE NOT NULL,
                website TEXT,
                "createdAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                "updatedAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS "idx_publisher_domain" ON "Publisher"(LOWER(domain));
            CREATE INDEX IF NOT EXISTS "idx_publisher_name" ON "Publisher"(LOWER(name));
        """)

        # 2. CREATE "Topic" TABLE
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS "Topic" (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                slug TEXT UNIQUE NOT NULL,
                description TEXT,
                "createdAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                "updatedAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS "idx_topic_name" ON "Topic"(LOWER(name));
            CREATE INDEX IF NOT EXISTS "idx_topic_slug" ON "Topic"(LOWER(slug));
        """)

        # 3. CREATE "News" TABLE
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS "News" (
                id TEXT PRIMARY KEY,
                slug TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL,
                dek TEXT,
                "aiSummary" TEXT,
                "articleUrl" TEXT UNIQUE NOT NULL,
                "publisherId" TEXT REFERENCES "Publisher"(id) ON DELETE SET NULL,
                category TEXT,
                "filterTags" TEXT[] DEFAULT '{}',
                topics TEXT[] DEFAULT '{}',
                "publishedAt" TIMESTAMPTZ NOT NULL,
                upvotes INTEGER NOT NULL DEFAULT 0,
                downvotes INTEGER NOT NULL DEFAULT 0,
                "createdAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                "updatedAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS "idx_news_published_at" ON "News"("publishedAt" DESC);
            CREATE INDEX IF NOT EXISTS "idx_news_publisher_id" ON "News"("publisherId");
            CREATE INDEX IF NOT EXISTS "idx_news_category" ON "News"(category);
        """)

        conn.commit()
        logger.info("Database 1: Tables ('Publisher', 'Topic', 'News') verified.")

        # 4. SEED PUBLISHERS
        publishers_to_seed = []
        for pkey, info in KNOWN_PUBLISHERS.items():
            pid = f"pub_{pkey.replace('-', '_')}"
            publishers_to_seed.append((pid, info["name"], info["domain"].lower(), info.get("website", f"https://{info['domain']}")))

        csv_sources_path = "config/news_sources.csv"
        if os.path.exists(csv_sources_path):
            try:
                df_src = pd.read_csv(csv_sources_path)
                for _, row in df_src.iterrows():
                    s_name = str(row.get("source_name", "")).strip()
                    b_url = str(row.get("base_url", "")).strip()
                    domain = extract_domain(b_url).lower()
                    if s_name and domain and domain != "unknown.com":
                        pkey = re.sub(r'[^a-z0-9]+', '_', domain.replace('www.', '')).strip('_')
                        pid = f"pub_{pkey}"
                        publishers_to_seed.append((pid, s_name, domain, b_url))
            except Exception as e:
                logger.warning(f"Could not parse news_sources.csv for seeding: {e}")

        extra_pubs = [
            ("pub_cnbc", "CNBC", "cnbc.com", "https://www.cnbc.com"),
            ("pub_arxiv", "arXiv", "arxiv.org", "https://arxiv.org"),
            ("pub_reuters", "Reuters", "reuters.com", "https://www.reuters.com"),
            ("pub_bloomberg", "Bloomberg", "bloomberg.com", "https://www.bloomberg.com"),
            ("pub_wsj", "The Wall Street Journal", "wsj.com", "https://www.wsj.com"),
            ("pub_nytimes", "The New York Times", "nytimes.com", "https://www.nytimes.com"),
            ("pub_theguardian", "The Guardian", "theguardian.com", "https://www.theguardian.com"),
            ("pub_theverge", "The Verge", "theverge.com", "https://www.theverge.com")
        ]
        publishers_to_seed.extend(extra_pubs)

        seeded_pubs_cnt = 0
        seen_pub_domains = set()
        for pid, pname, pdomain, pweb in publishers_to_seed:
            if not pdomain or pdomain in seen_pub_domains:
                continue
            seen_pub_domains.add(pdomain)
            cursor.execute("""
                INSERT INTO "Publisher" (id, name, domain, website)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (domain) DO UPDATE SET name = EXCLUDED.name, website = EXCLUDED.website;
            """, (pid, pname, pdomain, pweb))
            seeded_pubs_cnt += 1

        conn.commit()

        # 5. SEED TOPICS
        topics_to_seed = [
            ("Business Media", "business-media"),
            ("Research Org", "research-org"),
            ("Tech Media", "tech-media"),
            ("Company Newsroom", "company-newsroom"),
            ("Industry News", "industry-news"),
            ("Model Release", "model-release"),
            ("Product Launch", "product-launch"),
            ("Research", "research"),
            ("Funding", "funding"),
            ("Acquisition", "acquisition"),
            ("Partnership", "partnership"),
            ("Regulation", "regulation"),
            ("Investment", "investment"),
            ("Company Announcement", "company-announcement"),
            ("OpenAI", "openai"),
            ("Google", "google"),
            ("Microsoft", "microsoft"),
            ("Anthropic", "anthropic"),
            ("Meta", "meta"),
            ("NVIDIA", "nvidia"),
            ("AWS", "aws"),
            ("Hugging Face", "hugging-face"),
            ("Mistral AI", "mistral-ai"),
            ("Cohere", "cohere"),
            ("Apple", "apple"),
            ("Perplexity", "perplexity"),
            ("Generative AI", "generative-ai"),
            ("AI", "ai")
        ]

        seeded_topics_cnt = 0
        for tname, tslug in topics_to_seed:
            tid = f"topic_{tslug.replace('-', '_')}"
            cursor.execute("""
                INSERT INTO "Topic" (id, name, slug, description)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name;
            """, (tid, tname, tslug, f"Topic for {tname}"))
            seeded_topics_cnt += 1

        conn.commit()
        logger.info(f"Database 1: Seeded/verified {seeded_pubs_cnt} Publishers & {seeded_topics_cnt} Topics.")
        conn.close()
    except Exception as e:
        conn.rollback()
        conn.close()
        logger.error(f"Error during Database 1 schema initialization: {e}")
        raise

def init_analytics_db(db_url: str):
    """Initializes Database 2: Analytics Database (DailyPipelineRun, RejectedArticleAudit)."""
    logger.info("--- Initializing Database 2: Analytics Database ---")
    try:
        conn = psycopg2.connect(db_url)
        conn.autocommit = False
        cursor = conn.cursor()
    except Exception as e:
        logger.error(f"Failed to connect to Database 2 (Analytics DB): {e}")
        raise

    try:
        # 1. CREATE "DailyPipelineRun" TABLE
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS "DailyPipelineRun" (
                id TEXT PRIMARY KEY,
                "runTimestamp" TIMESTAMPTZ NOT NULL,
                "lookbackHours" INTEGER,
                "sourcesConfigured" INTEGER,
                "sourcesSuccessful" INTEGER,
                "sourcesFailed" INTEGER,
                "articlesDiscovered" INTEGER,
                "articlesExtracted" INTEGER,
                "validArticles" INTEGER,
                "articlesRejected" INTEGER,
                "articlesDeduplicated" INTEGER,
                "eventClustersCount" INTEGER,
                "selectedStoryCount" INTEGER,
                "pydanticValid" INTEGER,
                "pydanticInvalid" INTEGER,
                "dbInsertedNews" INTEGER,
                "dbSkippedNews" INTEGER,
                errors TEXT[] DEFAULT '{}',
                "createdAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS "idx_run_timestamp" ON "DailyPipelineRun"("runTimestamp" DESC);
        """)

        # 2. CREATE "RejectedArticleAudit" TABLE
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS "RejectedArticleAudit" (
                id TEXT PRIMARY KEY,
                "runTimestamp" TIMESTAMPTZ NOT NULL,
                title TEXT,
                source TEXT,
                "rejectionReason" TEXT,
                "createdAt" TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS "idx_audit_timestamp" ON "RejectedArticleAudit"("runTimestamp" DESC);
        """)

        conn.commit()
        logger.info("Database 2: Tables ('DailyPipelineRun', 'RejectedArticleAudit') verified.")
        conn.close()
    except Exception as e:
        conn.rollback()
        conn.close()
        logger.error(f"Error during Database 2 schema initialization: {e}")
        raise

def init_db_schema():
    logger.info("============================================================")
    logger.info("DUAL-DATABASE SCHEMA INITIALIZATION & SEEDING")
    logger.info("============================================================")

    db_url_news = os.getenv("DATABASE_URL_NEWS") or os.getenv("DATABASE_URL")
    db_url_analytics = os.getenv("DATABASE_URL_ANALYTICS") or os.getenv("DATABASE_URL")

    if not db_url_news and not db_url_analytics:
        logger.error("FATAL: Neither DATABASE_URL_NEWS/DATABASE_URL nor DATABASE_URL_ANALYTICS is configured!")
        sys.exit(1)

    errors = []

    if db_url_news:
        try:
            init_news_db(db_url_news)
        except Exception as e:
            errors.append(f"Database 1 (News DB) Initialization Failed: {e}")

    if db_url_analytics:
        try:
            init_analytics_db(db_url_analytics)
        except Exception as e:
            errors.append(f"Database 2 (Analytics DB) Initialization Failed: {e}")

    if errors:
        for err in errors:
            logger.error(err)
        sys.exit(1)

    logger.info("============================================================")
    logger.info("DUAL-DATABASE SCHEMA INITIALIZATION COMPLETE (0 ERRORS)")
    logger.info("============================================================")

if __name__ == "__main__":
    init_db_schema()
