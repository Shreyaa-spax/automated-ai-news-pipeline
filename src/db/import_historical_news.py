"""Review or import only new canonical URLs from the recovered news corpus."""

import argparse
import json
from pathlib import Path

from sqlalchemy import column, select, table, text

from db.connection import get_database_url
from db.dataset_records import prepare_dataset, source_catalog
from db.import_datasets import execute_import
from db.repository import repository_scope
from ml.historical_news import read_source


def plan(path, repository):
    records = read_source(str(path))
    prepared, stats = prepare_dataset(records, "NEWS", source_catalog())
    target = table("news_articles", column("canonical_url"))
    seen = set(repository.session.execute(select(target.c.canonical_url)).scalars())
    remaining = [row for row in prepared if row.row["canonical_url"] not in seen]
    return remaining, {**stats, "existing_news":len(seen),"new":len(remaining),
                       "expected_news":len(seen)+len(remaining),
                       "mapped_sources":sum(row.source is not None for row in remaining)}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus",type=Path)
    parser.add_argument("--endpoint",required=True,help="Confirmed direct production hostname.")
    parser.add_argument("--apply",type=int,metavar="APPROVED_COUNT")
    args=parser.parse_args(argv)
    url=get_database_url()
    if (url.host!=args.endpoint or not url.host.endswith(".neon.tech") or "-pooler" in url.host
        or url.database!="ai_intelligence" or url.username!="ai_intelligence_writer"
        or url.query.get("sslmode") not in {"require","verify-ca","verify-full"}
        or {"host","hostaddr","port","dbname","service","options"} & url.query.keys()):
        parser.error("The configured writer URL does not match the confirmed direct production target.")
    with repository_scope() as repo:
        repo.session.execute(text("SET TRANSACTION READ ONLY"))
        pending,report=plan(args.corpus,repo)
    print(json.dumps(report,indent=2))
    if args.apply is not None:
        if args.apply != len(pending) or report["rejected"] or report["duplicates"]:
            parser.error("The current dry run differs from the approved import.")
        committed={"news.json":0}
        execute_import({"NEWS":pending},500,committed)
        with repository_scope() as repo:
            print(json.dumps({"committed":committed,"counts":repo.record_counts()}))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
