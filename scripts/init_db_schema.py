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

def init_db_schema():
    logger.info("============================================================")
    logger.info("POSTGRESQL SCHEMA INITIALIZATION & SEEDING")
    logger.info("============================================================")

    db_url = os.getenv("DATABASE_URL")
    if not db_url:
        logger.error("FATAL: DATABASE_URL is not configured in .env or environment!")
        sys.exit(1)

    try:
        conn = psycopg2.connect(db_url)
        conn.autocommit = False
        cursor = conn.cursor()
        logger.info("Connected to PostgreSQL successfully.")
    except Exception as e:
        logger.error(f"Failed to connect to PostgreSQL: {e}")
        sys.exit(1)

    try:
        # 1. CREATE "Publisher" TABLE
        logger.info("Creating 'Publisher' table if not exists...")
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
        logger.info("Creating 'Topic' table if not exists...")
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
        logger.info("Creating 'News' table if not exists...")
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
        logger.info("All 3 tables ('Publisher', 'Topic', 'News') and indexes verified.")

        # 4. SEED PUBLISHERS
        logger.info("Seeding initial Publishers...")
        publishers_to_seed = []

        # From KNOWN_PUBLISHERS
        for pkey, info in KNOWN_PUBLISHERS.items():
            pid = f"pub_{pkey.replace('-', '_')}"
            publishers_to_seed.append((pid, info["name"], info["domain"].lower(), info.get("website", f"https://{info['domain']}")))

        # From config/news_sources.csv if present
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

        # Also add common domains seen in daily pipeline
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
        logger.info(f"Seeded/verified {seeded_pubs_cnt} Publisher records.")

        # 5. SEED TOPICS
        logger.info("Seeding initial Topics...")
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
        logger.info(f"Seeded/verified {seeded_topics_cnt} Topic records.")

        # 6. VERIFY FINAL DATABASE COUNTS
        cursor.execute('SELECT COUNT(*) FROM "Publisher";')
        pub_cnt = cursor.fetchone()[0]
        cursor.execute('SELECT COUNT(*) FROM "Topic";')
        top_cnt = cursor.fetchone()[0]
        cursor.execute('SELECT COUNT(*) FROM "News";')
        news_cnt = cursor.fetchone()[0]

        logger.info("============================================================")
        logger.info("POSTGRESQL SCHEMA INITIALIZATION COMPLETE")
        logger.info(f"Table 'Publisher': {pub_cnt} rows")
        logger.info(f"Table 'Topic'    : {top_cnt} rows")
        logger.info(f"Table 'News'     : {news_cnt} rows")
        logger.info("============================================================")

    except Exception as e:
        conn.rollback()
        logger.error(f"Error during schema initialization: {e}")
        sys.exit(1)
    finally:
        conn.close()

if __name__ == "__main__":
    init_db_schema()
