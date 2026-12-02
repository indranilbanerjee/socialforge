#!/usr/bin/env python3
"""calibrate_voice.py: how often do the scorer's voice checks fire on real human posts?

The voice checks in score_outputs.py (significance markers, stacked soft adverbs) were
written from SocialForge's own rule, not measured. A check that fires on ordinary human
writing would mark good copy down, so it is run here on posts that are human by date:
tweets published in 2017, five years before ChatGPT's public release (2022-11-30), from
the public "Customer Support on Twitter" corpus. Both sides of it are used: brand replies
written by support staff (the closest register to a brand caption) and customer messages.

The raw tweets are cached OUTSIDE the repo (--cache) and never committed; only the rates
are kept. Reads the dataset through the Hugging Face datasets-server rows API (plain JSON,
no model in the loop, so the text is the published text).

Usage:
    python evals/output/calibrate_voice.py --cache <dir outside the repo> [--pages 40] [--json out.json]

Exit codes: 0 measured, 1 could not fetch enough rows, 2 bad arguments. Never reads stdin.
"""

import argparse
import datetime
import email.utils
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import score_outputs as so  # noqa: E402

DATASET = "SunidhiSriram/twcs"
ROWS_API = "https://datasets-server.huggingface.co/rows"
TOTAL_ROWS = 2_811_774
CUTOFF = datetime.datetime(2022, 11, 1, tzinfo=datetime.timezone.utc)
_MENTION = re.compile(r"(?<!\w)@\w+")


def fetch_page(offset):
    query = urllib.parse.urlencode({"dataset": DATASET, "config": "default", "split": "train",
                                    "offset": offset, "length": 100})
    request = urllib.request.Request(f"{ROWS_API}?{query}", headers={"User-Agent": "output-eval-calibration"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read().decode("utf-8"))["rows"]


def load_rows(cache, pages):
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / "twcs-sample.jsonl"
    if path.is_file():
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = []
    step = TOTAL_ROWS // pages
    for i in range(pages):
        for attempt in range(3):
            try:
                rows.extend(r["row"] for r in fetch_page(i * step))
                break
            except (OSError, ValueError, KeyError):
                time.sleep(2 * (attempt + 1))
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return rows


def published(row):
    try:
        return email.utils.parsedate_to_datetime(row["created_at"])
    except (TypeError, ValueError):
        return None


def measure(texts, cases):
    markers = cases["global"]["significance_markers"]
    adverbs = re.compile(r"\b(" + "|".join(cases["global"]["soft_adverbs"]) + r")\b")
    hits = {"significance_marker": 0, "soft_adverbs_2plus": 0, "any_soft_adverb": 0}
    marker_examples, adverb_examples = {}, {}
    for text in texts:
        lower = so._norm_quotes(text.lower())
        found = [m for m in markers if m in lower]
        if found:
            hits["significance_marker"] += 1
            for m in found:
                marker_examples[m] = marker_examples.get(m, 0) + 1
        adv = adverbs.findall(lower)
        if adv:
            hits["any_soft_adverb"] += 1
        if len(adv) > 1:
            hits["soft_adverbs_2plus"] += 1
            key = "+".join(sorted(adv))
            adverb_examples[key] = adverb_examples.get(key, 0) + 1
    n = len(texts)
    return {
        "n": n,
        "rates": {k: round(v / n, 4) if n else None for k, v in hits.items()},
        "counts": hits,
        "marker_phrases_seen": marker_examples,
        "adverb_pairs_seen": adverb_examples,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Measure the voice checks on human-written 2017 tweets.")
    parser.add_argument("--cache", required=True, help="folder OUTSIDE the repo for the raw sample")
    parser.add_argument("--pages", type=int, default=40, help="pages of 100 rows, spread across the corpus")
    parser.add_argument("--json", help="write the measurement here")
    args = parser.parse_args(argv)
    cache = Path(args.cache).resolve()
    if HERE.parent.parent in cache.parents or cache == HERE.parent.parent:
        print("error: --cache must be outside the repo; the raw tweets are not committed", file=sys.stderr)
        return 2
    rows = load_rows(cache, args.pages)
    usable = [r for r in rows if published(r) and published(r) < CUTOFF and r.get("text")]
    if len(usable) < 500:
        print(f"error: only {len(usable)} usable rows fetched", file=sys.stderr)
        return 1
    brand = [_MENTION.sub("", r["text"]).strip() for r in usable if not r.get("inbound")]
    customer = [_MENTION.sub("", r["text"]).strip() for r in usable if r.get("inbound")]
    cases = so.load_cases()
    dates = sorted(published(r) for r in usable)
    report = {
        "measured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "corpus": f"{DATASET} (Customer Support on Twitter), via the datasets-server rows API",
        "sample": f"{args.pages} pages of 100 rows spread evenly across {TOTAL_ROWS:,} rows",
        "published_between": [dates[0].date().isoformat(), dates[-1].date().isoformat()],
        "human_by_date": "every row is dated before 2022-11-01",
        "brand_replies": measure(brand, cases),
        "customer_messages": measure(customer, cases),
    }
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
