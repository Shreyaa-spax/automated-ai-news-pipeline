"""Recover local news files and Git snapshots without modifying source data."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import subprocess

from db.dataset_records import clean_url, prepare_dataset, source_catalog
from ml.dataset_loader import read_csv
from ml.preprocess import normalize_whitespace


def record_array(payload):
    if isinstance(payload, dict) and isinstance(payload.get("records"), list):
        return payload["records"]
    return payload


def read_source(spec):
    if spec.startswith("git:"):
        ref = spec[4:]
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}:[^\r\n]+", ref):
            raise ValueError("Git sources require a commit hash and path.")
        body = subprocess.check_output(["git", "show", ref], stderr=subprocess.DEVNULL)
        if ref.lower().endswith(".csv"):
            import csv
            import io
            return list(csv.DictReader(io.StringIO(body.decode("utf-8-sig"))))
        return record_array(json.loads(body.decode("utf-8-sig")))
    if Path(spec).suffix.lower() == ".csv":
        return read_csv(spec)
    return record_array(json.loads(Path(spec).read_text(encoding="utf-8-sig")))


def observed_date(value):
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return datetime.fromisoformat(value).date().isoformat()
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
    return parsed.astimezone(timezone.utc).isoformat() if parsed and parsed.tzinfo else parsed.isoformat() if parsed else None


def extract(row):
    content = row.get("content")
    content = content if isinstance(content, dict) else {}
    source = row.get("source")
    source_name = source.get("name") if isinstance(source, dict) else source
    source_url = source.get("url") if isinstance(source, dict) else None
    text_fields = {
        "title": content.get("title") or content.get("headline") or row.get("content.title")
                 or row.get("headline") or row.get("title"),
        "text": content.get("text") or content.get("description") or row.get("content.text")
                or row.get("description") or row.get("summary") or row.get("text"),
        "article_text": content.get("article_text") or row.get("article_text"),
        "event_id": content.get("event_id") or row.get("event_id"),
    }
    normalized = {key: normalize_whitespace(value) for key, value in text_fields.items() if isinstance(value, str)}
    normalized["published_date"] = observed_date(
        content.get("published_date") or row.get("content.published_date") or row.get("published_at")
        or row.get("published_date") or row.get("published")
    )
    return {
        "schemaVersion": "1.0",
        "recordType": "NEWS",
        "source": {
            "name": normalize_whitespace(source_name or row.get("source.name") or row.get("publisher")) or None,
            "url": clean_url(source_url or row.get("source.url") or row.get("canonical_url") or row.get("url")),
        },
        "content": normalized,
        "collectedAt": observed_date(row.get("collectedAt") or row.get("collected_at")),
    }


def inventory(rows):
    if not isinstance(rows, list):
        raise ValueError("Expected an array of records.")
    records = [row for row in rows if isinstance(row, dict)]
    extracted = [extract(row) for row in records]
    urls = Counter(row["source"]["url"] for row in extracted if row["source"]["url"])
    dates = sorted(row["content"]["published_date"] for row in extracted if row["content"]["published_date"])
    collected = sorted(row["collectedAt"] for row in extracted if row["collectedAt"])
    label_fields = (
        "relevance_label", "human_verified_label", "provisional_training_label",
        "suggested_relevance_label", "label_provenance", "annotation_role", "evaluation_role", "audit_label",
    )
    return {
        "rows": len(rows), "unique_urls": len(urls), "duplicates": sum(n-1 for n in urls.values()),
        "published_range": [dates[0], dates[-1]] if dates else None,
        "collected_range": [collected[0], collected[-1]] if collected else None,
        "fields": sorted({key for row in records for key in row}),
        "content_fields": sorted({key for row in records if isinstance(row.get("content"), dict) for key in row["content"]}),
        "sources": dict(Counter(row["source"]["name"] or "(unknown)" for row in extracted)),
        "missing": {**{field:sum(not row["content"].get(field) for row in extracted)
                       for field in ("title","text","published_date")},
                    **{field:sum(not row["source"].get(field) for row in extracted) for field in ("name","url")},
                    "collectedAt":sum(not row["collectedAt"] for row in extracted),
                    "invalid_objects":len(rows)-len(records)},
        "labels": {field:dict(Counter(str(row[field]) if row.get(field) not in (None, "") else "blank" for row in records))
                   for field in label_fields if any(field in row for row in records)},
    }


def recover(sources, existing_urls=()):
    records, issues, report = {}, [], {}
    baseline = set(existing_urls)
    catalog = source_catalog()
    for name, rows in sources:
        report[name] = inventory(rows)
        report[name]["overlap"] = 0
        for index, raw in enumerate(rows, 1):
            location = {"source_file": name, "source_row": index}
            if not isinstance(raw, dict) or raw.get("recordType", "NEWS") != "NEWS":
                issues.append({**location, "reason": "not_news_record"})
                continue
            row = extract(raw)
            url = row["source"]["url"]
            if not url or not row["content"].get("title"):
                issues.append({**location, "reason": "missing_title_or_url"})
                continue
            if url in baseline:
                report[name]["overlap"] += 1
            if url in records:
                records[url]["historical_provenance"].append(location)
                issues.append({**location, "reason": "duplicate_url"})
                continue
            source = catalog.get(row["source"]["name"])
            row["historical_provenance"] = [location]
            if source:
                row["historical_source_feed"] = source.url
            records[url] = row
    output = list(records.values())
    _, import_stats = prepare_dataset(output, "NEWS", catalog)
    return output, {"sources":report,"issues":issues,"valid_unique":len(output),
                    "additional_unique":len(records.keys()-baseline),
                    "import_ready":import_stats["ready"],"import_issues":import_stats["issues"]}


def write_new_json(path, data):
    with Path(path).open("x", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2, allow_nan=False)
        file.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+")
    parser.add_argument("--compare", help="Canonical source used only to count historical overlap.")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args(argv)
    sources = [(name,read_source(name)) for name in args.sources]
    baseline = {
        extract(row)["source"]["url"] for row in read_source(args.compare) if isinstance(row,dict)
    } if args.compare else set()
    output, report = recover(sources, baseline)
    if args.output:
        write_new_json(args.output, output)
    if args.report:
        write_new_json(args.report, report)
    else:
        print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
