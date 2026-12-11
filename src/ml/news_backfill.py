"""Private, resumable metadata collection from English-language publisher APIs."""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import time
from urllib.robotparser import RobotFileParser

import requests

ROOT = Path(__file__).resolve().parents[2]
STAGE = ROOT / "data/ml/backfill"
SOURCES = {"the-decoder.com": "The Decoder", "siliconangle.com": "SiliconANGLE"}
AGENT = "NewsLensResearch/1.0 (private metadata study)"


def save(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def fetch(session, url, params=None, delay=3):
    for attempt in range(3):
        time.sleep(max(3, delay) * (2**attempt))
        try:
            response = session.get(url, params=params, timeout=30, allow_redirects=False)
            if response.status_code in (500, 502, 503, 504) and attempt < 2 and "Retry-After" not in response.headers:
                continue
            if response.status_code != 200:
                raise ValueError(f"HTTP {response.status_code}")
            return response
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 2:
                raise


def collect(folder, host, start, end, delay=3):
    base = f"https://{host}"
    url = base + "/wp-json/wp/v2/posts"
    folder.mkdir(parents=True, exist_ok=True)
    with requests.Session() as session:
        session.headers["User-Agent"] = AGENT
        robots = RobotFileParser()
        robots.parse(fetch(session, base + "/robots.txt").text.splitlines())
        if not robots.can_fetch(AGENT, url):
            raise ValueError("Blocked by robots policy")
        delay = max(delay, robots.crawl_delay(AGENT) or 0)
        page = pages = 1
        while page <= pages:
            path = folder / f"{host}_{start}_{end}_{page:04}.json"
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
            else:
                params = {"after": start+"T00:00:00Z", "before": end+"T00:00:00Z",
                          "per_page": 100, "page": page, "orderby": "date", "order": "desc",
                          "_fields": "id,link,date_gmt,title,excerpt"}
                response = fetch(session, url, params, delay)
                posts = response.json()
                if not isinstance(posts, list):
                    raise ValueError("Expected post list")
                data = {"host": host, "params": params, "pages": int(response.headers["X-WP-TotalPages"]),
                        "fetched": datetime.now(timezone.utc).isoformat(), "posts": posts}
                save(path, data)
            pages = data["pages"]
            if page == 1 or page % 10 == 0 or page == pages:
                print(host, start, page, "/", pages, flush=True)
            page += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=date.fromisoformat)
    parser.add_argument("--end", required=True, type=date.fromisoformat)
    parser.add_argument("--hosts", nargs="+", choices=SOURCES, default=list(SOURCES))
    parser.add_argument("--delay", type=float, default=3)
    parser.add_argument("--stage", type=Path, default=STAGE)
    args = parser.parse_args()
    if args.start >= args.end or not args.stage.resolve().is_relative_to(ROOT):
        parser.error("Use an increasing date range and project-local staging directory")
    errors = {}
    for host in args.hosts:
        try:
            collect(args.stage/"pages", host, str(args.start), str(args.end), args.delay)
        except (requests.RequestException, ValueError, KeyError) as exc:
            errors[host] = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            print(host, errors[host], flush=True)
    save(args.stage / f"errors_{args.start}_{args.end}_{'-'.join(args.hosts)}.json", errors)
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
