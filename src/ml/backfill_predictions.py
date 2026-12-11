"""Preview and optionally persist missing predictions for an approved verified model."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text

from db.connection import get_database_url
from db.repository import repository_scope
from ml.versioned_predictions import active_bundle, persist_predictions


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("--expected-host",required=True)
    parser.add_argument("--apply",action="store_true",help="Requires separate production approval.")
    parser.add_argument("--limit",type=int,default=500)
    args=parser.parse_args(argv)
    if not 1 <= args.limit <= 5000:
        parser.error("--limit must be from 1 to 5000")
    url=get_database_url()
    if (url.host!=args.expected_host or not url.host or "-pooler" in url.host
        or {"host","hostaddr","port","dbname","service","options"} & url.query.keys()):
        parser.error("The connection does not match the confirmed direct endpoint.")
    manifest, model, _ = bundle = active_bundle(args.manifest)
    params={"run":model["model_run_id"],"limit":args.limit}
    eligible="""FROM news_articles a
        WHERE NOT a.is_deleted AND NOT EXISTS (
            SELECT 1 FROM article_predictions p
            WHERE p.article_id=a.article_id AND p.model_run_id=:run
        )"""
    with repository_scope() as repo:
        if not args.apply:
            repo.session.execute(text("SET TRANSACTION READ ONLY"))
            pending=repo.session.execute(text("SELECT count(*) "+eligible),params).scalar_one()
            print("Eligible articles without predictions:",pending)
            return 0
        rows=repo.session.execute(text(
            "SELECT a.article_id,a.headline,a.description "+eligible+" ORDER BY a.article_id LIMIT :limit"
        ),params).mappings()
        records=[(SimpleNamespace(row=dict(row)),row["article_id"]) for row in rows]
        created=persist_predictions(repo,bundle,records)
    print("Predictions committed:",created)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
