import os
import psycopg2
from typing import Dict, Any, Tuple
from utils.logging_utils import setup_logger
from processing.publisher_mapper import PublisherMapper

class PublisherResolver:
    def __init__(self):
        self.pub_mapper = PublisherMapper()
        self.logger = setup_logger("news.publisher")
        self.db_publisher_map: Dict[str, str] = {}
        self._load_db_publishers()

    def _load_db_publishers(self):
        """Loads Publisher database IDs from PostgreSQL if DATABASE_URL_NEWS or DATABASE_URL is available."""
        db_url = os.getenv("DATABASE_URL_NEWS") or os.getenv("DATABASE_URL")
        if not db_url:
            return


        try:
            conn = psycopg2.connect(db_url)
            cursor = conn.cursor()
            cursor.execute('SELECT id, domain, name FROM "Publisher";')
            for pid, domain, name in cursor.fetchall():
                if domain:
                    self.db_publisher_map[domain.lower().strip()] = pid
                if name:
                    self.db_publisher_map[name.lower().strip()] = pid
            conn.close()
            self.logger.info(f"Loaded {len(self.db_publisher_map)} DB publisher IDs.")
        except Exception as e:
            self.logger.warning(f"Could not load PostgreSQL publishers: {e}")

    def resolve(self, source_name: str, article_url: str) -> Tuple[str, str, str, str]:
        """Resolves source to (publisher_id, publisher_key, publisher_name, publisher_domain)."""
        pkey, pname, pdomain = self.pub_mapper.resolve(source_name, article_url)

        # Check DB publisher ID
        pid = ""
        if pdomain and pdomain.lower() in self.db_publisher_map:
            pid = self.db_publisher_map[pdomain.lower()]
        elif pname and pname.lower() in self.db_publisher_map:
            pid = self.db_publisher_map[pname.lower()]

        return pid, pkey, pname, pdomain
