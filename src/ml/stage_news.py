"""Validate private API checkpoints and select a reproducible incremental NEWS batch."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from db.dataset_records import clean_url, prepare_dataset
from ml.dataset_loader import canonical_url, news_record_to_row, assign_related_groups
from ml.news_backfill import SOURCES, STAGE, ROOT, save
from schemas.models import NewsRecord

AI = re.compile(r"\b(ai|artificial intelligence|llms?|machine learning|deep learning|openai|anthropic|"
                r"chatgpt|gpt|gemini|copilot|deepmind|claude|agents?|robotics?|neural|inference|"
                r"language models?|generative|computer vision|deepseek|transformers?|diffusion)\b", re.I)
STOP = set("the and for with that this from are into its how new has what why about their have not".split())


def plain(value):
    return " ".join(unescape(re.sub(r"<[^>]*>", " ", value or "")).split())


def normalize(post, page):
    host = page["host"]
    link = clean_url(post["link"])
    if not link or urlsplit(link).netloc != host or not link.startswith("https://") or not urlsplit(link).path:
        raise ValueError("publisher_or_url")
    title = plain(post["title"]["rendered"])
    excerpt = plain((post.get("excerpt") or {}).get("rendered"))[:500]
    if len(title.split()) < 3 or not excerpt:
        raise ValueError("insufficient_metadata")
    # Both allowlisted sites are English editions. Reject non-Latin or non-English boilerplate.
    letters = [c for c in title + excerpt if c.isalpha()]
    if not letters or sum(c.isascii() for c in letters) < len(letters)*.9 or not re.search(
            r"\b(the|a|in|at|is|are|and|to|of|or|on|for|its|has|with|from|by|that|an|as|will|it)\b",
            title+" "+excerpt, re.I):
        raise ValueError("language_screen")
    published = datetime.fromisoformat(post["date_gmt"]+"+00:00")
    params = page["params"]
    if not (datetime.fromisoformat(params["after"].replace("Z","+00:00")) <= published
            < datetime.fromisoformat(params["before"].replace("Z","+00:00"))
            and published <= datetime.fromisoformat(page["fetched"])):
        raise ValueError("date_range")
    record = {"schemaVersion":"1.0", "recordType":"NEWS", "collectedAt":page["fetched"],
              "source":{"name":SOURCES[host],"url":link},
              "content":{"title":title,"text":excerpt,"published_date":published.isoformat()},
              "historical_provenance":[{"method":"publisher_wp_rest","post_id":post["id"],
                                        "endpoint":f"https://{host}/wp-json/wp/v2/posts"}]}
    NewsRecord.model_validate(record)
    return record


class Index:
    def __init__(self):
        self.urls, self.titles, self.tokens = set(), set(), []
        self.postings = defaultdict(list)

    def check(self, url, title):
        url = canonical_url(url)
        key = " ".join(re.findall(r"[a-z0-9]+", title.lower()))[:160]
        if url in self.urls:
            return "url", None
        if key in self.titles:
            return "headline", None
        tokens = set(key.split()) - STOP
        matches = Counter(i for word in tokens for i in self.postings[word])
        related = None
        for i, common in matches.most_common():
            if common < 4 or common < .55*len(tokens):
                break
            score = common / len(tokens | self.tokens[i])
            if score >= .82:
                return "near", None
            if score >= .55 and related is None:
                related = i
        self.urls.add(url)
        self.titles.add(key)
        for word in tokens:
            self.postings[word].append(len(self.tokens))
        self.tokens.append(tokens)
        return None, related


def build(folder, target=10000):
    existing = json.loads((folder/"inventory.json").read_text(encoding="utf-8"))
    index = Index()
    for url, title in existing:
        # Retain every existing URL even when several titles are similar.
        index.check(url, title)
        index.urls.add(canonical_url(url))
    boundary = len(index.tokens)
    reasons, sources, issues, candidates = Counter(), Counter(), [], []
    for path in sorted((folder/"pages").glob("*.json")):
        page = json.loads(path.read_text(encoding="utf-8"))
        host = page["host"]
        for post in page["posts"]:
            sources[host] += 1
            try:
                candidates.append(normalize(post, page))
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                reason = str(exc) if type(exc) == ValueError else "invalid_metadata"
                reasons[reason] += 1
                issues.append([path.name, post.get("id") if isinstance(post,dict) else None, reason])
    known = set(index.urls)
    groups = {}
    pools = [[], []]
    for item in sorted(candidates, key=lambda r:r["content"]["published_date"], reverse=True):
        source, content = item["source"], item["content"]
        url = canonical_url(source["url"])
        reason, related = index.check(url, content["title"])
        if url in known:
            reason = "production_url"
        if reason:
            reasons[reason] += 1
            issues.append([source["name"], url, reason])
            continue
        position = len(index.tokens)-1
        if related is not None and (related < boundary or groups.get(related) == "protected"):
            groups[position] = "protected"
            reasons["related_existing"] += 1
            issues.append([source["name"], url, "related_existing"])
            continue
        groups[position] = groups[related] if related is not None else news_record_to_row(item)["article_id"]
        content["event_id"] = "backfill:" + groups[position]
        focus = bool(AI.search(content["title"]+" "+content["text"]))
        pools[int(focus)].append(item)
    n = max(0, target - len(existing))
    positive = min(len(pools[1]), max(round(n*.8), n-len(pools[0])))
    records = pools[1][:positive] + pools[0][:n-positive]
    rows = [news_record_to_row(r) for r in records]
    assign_related_groups(rows)
    for record,row in zip(records,rows):
        record["content"]["group_id"] = row["group_id"]
    prepared, stats = prepare_dataset(records, "NEWS", {})
    if stats["issues"] or len({r.row["article_id"] for r in prepared}) != len(records):
        raise ValueError("Batch failed importer identity checks")
    dates = sorted(row["published_at"][:10] for row in rows)
    report = {"collected":sum(sources.values()),"by_host":sources,"production":len(existing),
              "issues":reasons,"eligible":sum(map(len,pools)),"new":len(rows),"ai_candidates":positive,
              "publishers":Counter(r["publisher"] for r in rows),"months":Counter(d[:7] for d in dates),
              "range":[dates[0],dates[-1]] if dates else [],"distinct_groups":len({r["group_id"] for r in rows}),
              "target":target,"total":len(existing)+len(rows)}
    save(folder/"issues.json", issues)
    save(folder/"increment.json", records)
    save(folder/"summary.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, default=STAGE)
    parser.add_argument("--target", type=int, default=10000)
    args = parser.parse_args()
    if not args.stage.resolve().is_relative_to(ROOT):
        parser.error("Choose a project-local staging folder")
    print({k:v for k,v in build(args.stage,args.target).items() if k!="months"})
