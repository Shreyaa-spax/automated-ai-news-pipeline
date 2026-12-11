"""Create a publisher-balanced daily summary from existing local news exports."""

import argparse
from collections import defaultdict, deque
import json
from pathlib import Path

from ml.dataset_loader import assign_related_groups, news_record_to_row
from ml.historical_news import observed_date
from utils.storage import save_json


def create_brief(records, limit=25):
    rows=[news_record_to_row(record) for record in records]
    rows=[row for row in rows if row["canonical_url"] and row["headline"]]
    assign_related_groups(rows)
    groups=set()
    by_source=defaultdict(deque)
    for row in sorted(rows,key=lambda r:(
        observed_date(r["published_at"]) or "", r["canonical_url"]
    ),reverse=True):
        if row["group_id"] not in groups:
            groups.add(row["group_id"])
            by_source[row["publisher"]].append(row)
    output=[]
    while by_source and len(output)<limit:
        for publisher in list(by_source):
            row=by_source[publisher].popleft()
            output.append({key:row[key] for key in ("headline","canonical_url","publisher","published_at","group_id")})
            if not by_source[publisher]:
                del by_source[publisher]
            if len(output)==limit:
                break
    return output


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--news",type=Path,default=Path("data/news.json"))
    parser.add_argument("--output",type=Path,default=Path("data/daily/brief.json"))
    args=parser.parse_args(argv)
    with args.news.open(encoding="utf-8-sig") as file:
        report=create_brief(json.load(file))
    save_json(report,str(args.output))
    print("Brief records:",len(report))
    return 0


if __name__=="__main__":
    raise SystemExit(main())
