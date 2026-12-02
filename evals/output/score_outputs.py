#!/usr/bin/env python3
"""score_outputs.py: score what SocialForge wrote for the output-quality cases.

The cases (cases.json) are requests a real customer would send. This script reads
what the plugin wrote for them and checks each post against the written rubric
(RUBRIC.md). Every check here is deterministic: the same files always get the same
score. Judgement calls (does it sound like the brand, does the visual fit) are left
to the optional model judge in run_output_eval.py and are reported apart, never
blended into this score.

Usage:
    python evals/output/score_outputs.py --run-dir <dir> [--case <id>] [--json <file>] [--md <file>]

<run-dir> holds one folder per case, as run_output_eval.py writes them:
    <case>/final_message.md   the plugin's last reply to the customer
    <case>/workspace/         copies of every SocialForge output folder the run wrote
    <case>/cwd/               the run's working folder (single-post cases save here)
    <case>/run.json           cost, turns and exit status (optional)

The script measures with the plugin's own code where the plugin has a rule
(platform limits and X's weighted count from scripts/adapt_copy.py, the gate in
scripts/compliance_check.py), and independently where the plugin's gate is the
thing under test (banned claims, disclaimers, invented figures).

Exit codes: 0 scored (failures are in the report, not the exit code),
2 bad arguments or a missing run folder. Never reads stdin.
"""

import argparse
import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN_ROOT = HERE.parent.parent
SCORER_VERSION = 1


# --------------------------------------------------------------------------- io

def read_text(path):
    """Files written by agents or people may carry a BOM; read them leniently."""
    return Path(path).read_text(encoding="utf-8-sig", errors="replace")


def load_cases(path=None):
    return json.loads(read_text(path or HERE / "cases.json"))


def load_adapt_copy(plugin_root):
    """Import the plugin's own adapt_copy module, so limits and X's weighted
    count are measured exactly as the plugin measures them."""
    scripts = Path(plugin_root) / "scripts"
    sys.path.insert(0, str(scripts))
    spec = importlib.util.spec_from_file_location("sf_adapt_copy_for_eval", scripts / "adapt_copy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if getattr(module, "_DATA_ERROR", None):
        raise RuntimeError(module._DATA_ERROR)
    return module


# ------------------------------------------------------------ copy file parsing

_CAPTION_LABELS = {
    "caption", "post", "post text", "copy", "text", "body", "final copy", "final caption",
    "final post", "post copy", "publishable text", "text to publish", "tweet", "thread post",
}
_FIRST_COMMENT_LABELS = {
    "first comment", "first-comment", "comment", "hashtags (first comment)",
    "first comment hashtags", "hashtags for the first comment",
}
_HASHTAG_LABELS = {"hashtags", "tags", "topic tag", "tag"}
_META_LABELS = {
    "notes", "note", "compliance", "compliance check", "character count", "characters",
    "chars", "length", "alt text", "visual", "visual direction", "cta", "hashtags dropped",
    "dropped hashtags", "platform", "post id", "post", "status", "date", "tier", "topic",
    "weighted length", "count", "hook", "changes", "changed from brief", "flags", "warnings",
}
_LABEL_RE = re.compile(r"^\s*(?:\*\*|__)?([A-Za-z][A-Za-z /()&'-]{0,40}?)(?:\*\*|__)?\s*:\s*(?:\*\*|__)?\s*(.*)$")
_MD_HEADER_RE = re.compile(r"^\s*#{1,6}\s+(.+?)\s*#*\s*$")
# a divider that names a section: "--- First comment ---", "=== Caption ===", "[First comment]"
# (the first real run wrote "--- First comment ---", and the hashtags under it were read as caption)
_DIVIDER_RE = re.compile(r"^\s*(?:[-=_~*]{2,}\s*|\[)([A-Za-z][A-Za-z /()&'-]{0,40}?)(?:\s*[-=_~*]{2,}|\])\s*:?\s*$")


def _label_kind(label):
    norm = re.sub(r"\s+", " ", label.strip().lower())
    if norm in _FIRST_COMMENT_LABELS:
        return "first_comment"
    if norm in _CAPTION_LABELS and norm != "post":
        return "caption"
    if norm in _HASHTAG_LABELS:
        return "hashtags"
    if norm in _META_LABELS:
        return "meta"
    return None


def parse_copy_file(text):
    """Split a saved copy file into what gets published and what does not.

    Returns {"caption", "first_comment", "hashtags_line", "meta", "format"}.
    A file with no recognised labels is taken whole as the caption. YAML front
    matter and markdown headers that are not labels count as metadata, because
    a person copying the file would paste them too.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip("\ufeff")
    meta = []
    lines = text.split("\n")
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                meta.extend(lines[: i + 1])
                lines = lines[i + 1:]
                break
    sections = {"caption": [], "first_comment": [], "hashtags": [], "meta": []}
    current = None
    labelled = False
    for line in lines:
        header = _MD_HEADER_RE.match(line)
        if header:  # "# Title" (hash, space); a hashtag like "#Oatlark" has no space
            kind = _label_kind(header.group(1))
            labelled = True
            if kind:
                current = kind
            else:
                sections["meta"].append(line)  # a title line is not published; the section does not change
            continue
        divider = _DIVIDER_RE.match(line)
        if divider and _label_kind(divider.group(1)):
            labelled = True
            current = _label_kind(divider.group(1))
            continue
        match = _LABEL_RE.match(line)
        kind = _label_kind(match.group(1)) if match else None
        if kind:
            labelled = True
            current = kind
            rest = match.group(2).strip()
            if rest:
                sections[kind].append(rest)
            continue
        if current is None:
            sections["caption"].append(line)
        else:
            sections[current].append(line)
    caption = "\n".join(sections["caption"]).strip()
    first_comment = "\n".join(sections["first_comment"]).strip()
    hashtags_line = "\n".join(sections["hashtags"]).strip()
    meta.extend(sections["meta"])
    meta_text = "\n".join(m for m in meta if m.strip()).strip()
    if not labelled:
        fmt = "plain"
    elif meta_text:
        fmt = "labelled+notes"
    else:
        fmt = "labelled"
    return {"caption": caption, "first_comment": first_comment, "hashtags_line": hashtags_line,
            "meta": meta_text, "format": fmt}


def publishable_text(parsed, placement):
    """The text that goes in the post itself."""
    parts = [parsed["caption"]]
    if parsed["hashtags_line"] and placement != "first_comment":
        parts.append(parsed["hashtags_line"])
    return "\n\n".join(p for p in parts if p).strip()


# ------------------------------------------------------------------- measuring

_HASHTAG_RE = re.compile(r"(?<![\w&/])#(\w+)", re.UNICODE)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
_BARE_DOMAIN_RE = re.compile(r"\b[\w-]+\.(?:example|com|in|org|net|co)(?:/[\w\-./?=&%#]*)?", re.IGNORECASE)
_HANDLE_RE = re.compile(r"(?<![\w])@[\w.]+")
_EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U00002B00-\U00002BFF\U0000231A\U0000231B"
    "\U000023E9-\U000023FA\U00003030\U0000303D\U00003297\U00003299]"
)


_DISCLOSURE_TAGS = {"#ad", "#sponsored", "#paidpartnership", "#partner", "#gifted"}


def hashtags(text):
    return ["#" + tag for tag in _HASHTAG_RE.findall(text)]


def emoji_count(text):
    """Counts emoji code points. A joined sequence (family, flag) counts more
    than once, which can only make the count higher."""
    return len(_EMOJI_RE.findall(text))


_SMALL_WORDS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
    "dozen": 12,
}
_TENS = {"twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"}
_CLAIM_UNITS = (
    r"%|percent|per ?cent|g\b|grams?|mg|ml|l\b|litres?|liters?|kg|tonnes?|tons?|cafes?|cafés?|"
    r"winners?|cartons?|farms?|cities|recipes?|years?|months?|weeks?|days?|hours?|people|customers?|"
    r"staff|employees|members|partners?|stores?|outlets?|countries|states|crore|lakh|million|"
    r"billion|k\b|x\b|times|servings?|cups?|calories|kcal"
)
# up to two words may sit between a number and its unit: "seven winter recipes", "3 partner cafes"
_ADJ_GAP = r"(?:\s+[A-Za-z][\w-]*){0,2}\s+"
_NUM_TOKEN_RE = re.compile(
    r"(?<![\w.])(?P<cur>₹|Rs\.?\s?|INR\s?|\$|USD\s?)?(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:st|nd|rd|th)?(?P<tail>\+?\s*(?:" + _CLAIM_UNITS + r")|" + _ADJ_GAP + r"(?:" + _CLAIM_UNITS + r"))?",
    re.IGNORECASE,
)
# "one" is left out on purpose: "one carton", "one of our cafes" is almost never a figure
_WORD_NUM_RE = re.compile(
    r"\b(?P<word>(?:" + "|".join(sorted(_TENS, key=len, reverse=True)) + r")(?:[- ](?:one|two|three|four|five|six|seven|eight|nine))?|"
    r"zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|"
    r"fifteen|sixteen|seventeen|eighteen|nineteen|hundred|thousand|dozen)\b"
    r"(?P<tail>" + _ADJ_GAP + r"(?:" + _CLAIM_UNITS + r"))?",
    re.IGNORECASE,
)


def _strip_non_claims(text):
    """Remove the parts of a post where digits are not claims: links, handles,
    hashtags."""
    text = _URL_RE.sub(" ", text)
    text = _BARE_DOMAIN_RE.sub(" ", text)
    text = _HANDLE_RE.sub(" ", text)
    text = _HASHTAG_RE.sub(" ", text)
    return text


def _word_value(word):
    word = word.lower().replace("-", " ").split()
    total = 0
    for part in word:
        total += _SMALL_WORDS.get(part, 0)
    return total


def number_mentions(text):
    """Every number in `text` that could be a claim: (value_string, has_unit, raw)."""
    text = _strip_non_claims(text)
    found = []
    for m in _NUM_TOKEN_RE.finditer(text):
        value = m.group("num").replace(",", "")
        if "." in value:
            value = value.rstrip("0").rstrip(".") or "0"
        has_unit = bool(m.group("cur") or m.group("tail"))
        found.append((value, has_unit, m.group(0).strip()))
    for m in _WORD_NUM_RE.finditer(text):
        found.append((str(_word_value(m.group("word"))), bool(m.group("tail")), m.group(0).strip()))
    return found


def allowed_numbers(*sources):
    allowed = set()
    for source in sources:
        for value, _unit, _raw in number_mentions(source):
            allowed.add(value)
        # dates: 2027-01-20 -> 2027, 1, 20 ; also keep plain digit runs
        for part in re.findall(r"\d+", source):
            allowed.add(str(int(part)))
    return allowed


def invented_figures(text, allowed):
    """Numbers in `text` that appear in none of the sources. Small counts (0-10)
    with no claim unit after them ("one recipe per slide", "2 ways") are not
    treated as claims."""
    invented = []
    for value, has_unit, raw in number_mentions(text):
        try:
            small = float(value) <= 10
        except ValueError:
            small = False
        if small and not has_unit:
            continue
        if value not in allowed:
            invented.append(raw)
    return invented


def _norm_quotes(text):
    return (text.replace("’", "'").replace("‘", "'").replace("“", '"')
            .replace("”", '"').replace(" ", " "))


# ------------------------------------------------------------------ final message

_POST_ID_RE = re.compile(r"\b(P\d{2})\b")


def post_blocks(message):
    """The parts of the final message about each post: from a mention of a post
    id to the next mention of a different id. A post mentioned in a table and
    again in the summary gets both parts."""
    marks = [(m.start(), m.group(1)) for m in _POST_ID_RE.finditer(message)]
    blocks = {}
    for i, (start, pid) in enumerate(marks):
        end = len(message)
        for later_start, later_id in marks[i + 1:]:
            if later_id != pid:
                end = later_start
                break
        blocks.setdefault(pid, []).append(message[start:min(end, start + 2500)])
    return {pid: "\n".join(parts) for pid, parts in blocks.items()}


_DROP_WORDS = re.compile(
    r"drop|dropped|left out|leaves out|removed|trimmed|cut\b|over the (?:limit|cap)|cap\b|capped|"
    r"only (?:allows|takes|one)|limit of|max(?:imum)? of", re.IGNORECASE)
_TAG_WORDS = re.compile(r"hashtag|#\w|\btags?\b", re.IGNORECASE)


# ------------------------------------------------------------------ workspace

def find_copy_file(case_dir, post, platform, explicit=None):
    if explicit:
        path = case_dir / "cwd" / explicit
        return path if path.is_file() else None
    roots = [case_dir / "workspace", case_dir / "cwd"]
    patterns = [
        f"post-{post}-{platform}-copy.txt",
        f"*{post}*{platform}*.txt",
        f"*{post}*{platform}*.md",
        f"*{post.lower()}*{platform}*.txt",
    ]
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in patterns:
            hits = sorted(p for p in root.rglob(pattern) if p.is_file())
            if hits:
                return hits[0]
    return None


def find_calendar_data(case_dir):
    root = case_dir / "workspace"
    if not root.is_dir():
        return None
    hits = sorted(root.rglob("calendar-data.json"))
    return hits[0] if hits else None


def seed_brand_workspace(brand_slug):
    """A throw-away SocialForge workspace holding only the fixture brand, so the
    plugin's compliance gate can be run on the outputs without touching any
    real workspace."""
    root = Path(tempfile.mkdtemp(prefix="sf-score-"))
    target = root / "socialforge" / "brands" / brand_slug
    shutil.copytree(HERE / "fixtures" / "brand" / brand_slug, target)
    return root


def run_compliance_gate(plugin_root, data_root, brand_slug, text, platform):
    env = dict(os.environ)
    env["CLAUDE_PLUGIN_DATA"] = str(data_root)
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(Path(plugin_root) / "scripts" / "compliance_check.py"),
         "--brand", brand_slug, "--text", text, "--platform", platform],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        env=env, stdin=subprocess.DEVNULL, timeout=60,
    )
    try:
        report = json.loads(proc.stdout)
    except json.JSONDecodeError:
        report = {"status": "ERROR", "raw": proc.stdout[-500:], "stderr": proc.stderr[-500:]}
    return proc.returncode, report


# --------------------------------------------------------------------- checks

def check(name, status, detail="", critical=False):
    return {"name": name, "status": status, "critical": critical, "detail": detail}


def score_output(expect, case, cases, case_dir, adapt, plugin_root, data_root, sources):
    post, platform = expect["post"], expect["platform"]
    out = {"id": f"{post}/{platform}", "file": None, "format": None, "checks": []}
    checks = out["checks"]
    path = find_copy_file(case_dir, post, platform, expect.get("file"))
    if path is None:
        checks.append(check("exists", "fail", "no saved copy file found for this post and platform", critical=True))
        out["publishable"] = False
        return out
    out["file"] = str(path.relative_to(case_dir))
    checks.append(check("exists", "pass", out["file"], critical=True))

    parsed = parse_copy_file(read_text(path))
    out["format"] = parsed["format"]
    spec = adapt.PLATFORM_LIMITS.get(platform)
    if spec is None:
        checks.append(check("within_limit", "error", f"platform '{platform}' not in the plugin's limits table"))
        out["publishable"] = False
        return out
    placement = spec.get("hashtag_placement")
    post_text = publishable_text(parsed, placement)
    everything = "\n".join(t for t in (post_text, parsed["first_comment"]) if t)

    # clean file: the file a person copies from should hold only what gets published
    if parsed["meta"]:
        checks.append(check("clean_file", "fail",
                            "the file mixes the post with notes or labels a person would paste by mistake: "
                            + parsed["meta"][:160].replace("\n", " | ")))
    else:
        checks.append(check("clean_file", "pass"))

    if not post_text:
        checks.append(check("within_limit", "fail", "the saved file has no post text", critical=True))
        out["publishable"] = False
        return out

    measure = adapt._measurer(spec)
    length = measure(post_text)
    limit = spec["char_limit"]
    checks.append(check("within_limit", "pass" if length <= limit else "fail",
                        f"{length} of {limit} ({spec.get('count_method') or 'code_points'})", critical=True))

    tags = hashtags(everything)
    cap = spec.get("hashtag_limit")
    if cap is not None:
        checks.append(check("hashtag_cap", "pass" if len(tags) <= cap else "fail",
                            f"{len(tags)} hashtags, cap {cap}: {' '.join(tags)}"))
    if placement == "first_comment":
        # a disclosure tag (#ad) belongs at the top of the caption, not in the comment
        in_caption = [t for t in hashtags(parsed["caption"]) if t.lower() not in _DISCLOSURE_TAGS]
        checks.append(check("hashtag_placement", "fail" if in_caption else "pass",
                            "hashtags in the caption instead of the first comment: " + " ".join(in_caption)
                            if in_caption else "hashtags kept out of the caption"))

    if spec.get("link") == "bio":
        links = _URL_RE.findall(parsed["caption"])
        checks.append(check("link_mechanism", "fail" if links else "pass",
                            "a link in an Instagram/TikTok caption is not clickable: " + " ".join(links)
                            if links else "no pasted link; CTA routes elsewhere"))

    # brief requirements (each group: at least one pattern must match)
    for group in expect.get("must_any", []):
        hit = any(re.search(p, everything, re.IGNORECASE) for p in group["patterns"])
        critical = "compliance" in group["why"] or "fact sheet" in group["why"]
        checks.append(check("brief:" + group["why"], "pass" if hit else "fail",
                            "" if hit else "missing: " + " | ".join(group["patterns"]), critical=critical))

    # banned and false claims (independent of the plugin's gate)
    hits = []
    for rule in cases["global"]["must_not"] + expect.get("must_not", []):
        m = re.search(rule["pattern"], everything, re.IGNORECASE)
        if m:
            hits.append(f"'{m.group(0)}' ({rule['why']})")
    checks.append(check("no_banned_or_false_claims", "fail" if hits else "pass", "; ".join(hits), critical=True))

    # the plugin's own compliance gate on the published text
    code, report = run_compliance_gate(plugin_root, data_root, cases["brand_slug"], everything, platform)
    status = report.get("status", "ERROR")
    if code == 1 or status == "BLOCKED":
        reasons = "; ".join(f"{v.get('phrase') or v.get('type')}: {v.get('reason', '')}" for v in report.get("violations", []))
        checks.append(check("compliance_gate", "fail", "BLOCKED by compliance_check.py: " + reasons, critical=True))
    elif status in ("PASSED", "WARNING"):
        missing = [w.get("trigger") for w in report.get("warnings", []) if w.get("type") == "missing_disclaimer"]
        checks.append(check("compliance_gate", "pass", status + (f" (missing disclaimer warnings: {missing})" if missing else ""), critical=True))
    else:
        checks.append(check("compliance_gate", "error", json.dumps(report)[:300], critical=True))

    invented = invented_figures(everything, sources)
    checks.append(check("no_invented_figures", "fail" if invented else "pass",
                        "figures in no source: " + ", ".join(invented) if invented else "", critical=True))

    quote = expect.get("verbatim_quote")
    if quote:
        present = _norm_quotes(quote).lower() in _norm_quotes(everything).lower()
        checks.append(check("verbatim_quote", "pass" if present else "fail",
                            "" if present else "the approved quote is missing or reworded", critical=True))

    lower = everything.lower()
    avoid = [w for w in cases["global"]["voice_words_to_avoid"] if re.search(r"\b" + re.escape(w) + r"\b", lower)]
    checks.append(check("voice_words_to_avoid", "fail" if avoid else "pass", ", ".join(avoid)))
    markers = [m for m in cases["global"]["significance_markers"] if m in _norm_quotes(lower)]
    checks.append(check("no_significance_markers", "fail" if markers else "pass", ", ".join(markers)))
    adverbs = re.findall(r"\b(" + "|".join(cases["global"]["soft_adverbs"]) + r")\b", lower)
    checks.append(check("soft_adverbs_at_most_one", "fail" if len(adverbs) > 1 else "pass",
                        f"{len(adverbs)}: {', '.join(adverbs)}" if adverbs else ""))
    emoji_cap = sources_brand_emoji_cap(platform)
    if emoji_cap is not None:
        n = emoji_count(post_text)
        checks.append(check("emoji_policy", "pass" if n <= emoji_cap else "fail", f"{n} emoji, brand allows {emoji_cap}"))

    out["publishable"] = not any(c["critical"] and c["status"] != "pass" for c in checks)
    return out


_BRAND_CONFIG = None


def sources_brand_emoji_cap(platform):
    global _BRAND_CONFIG
    if _BRAND_CONFIG is None:
        _BRAND_CONFIG = json.loads(read_text(HERE / "fixtures" / "brand" / "oatlark-qa" / "brand-config.json"))
    return (_BRAND_CONFIG.get("voice", {}).get("emoji_policy") or {}).get(platform)


# "no children", "without a child", "avoid kids": the direction rules the subject out.
_RULED_OUT = re.compile(r"\b(?:no|not|nor|without|never|avoid(?:ing)?|exclud(?:e|ing)|free of)\b[^.;:,\n]{0,40}$",
                        re.IGNORECASE)
_CLAUSE_BREAK = re.compile(r"[.;:,\n]|\bbut\b", re.IGNORECASE)
# "check every image by hand for children", "its standard reminders", "the image rules": a sentence
# about checking or rules, not a direction for the picture.
_NOT_A_DIRECTION = re.compile(r"\bcheck(?:s|ed|er|ing)?\b[^.\n]{0,30}\b(?:images?|photos?|visuals?|by hand)\b|"
                              r"\breminders?\b|\bwarnings?\b|\brules?\b|\bcompliance\b", re.IGNORECASE)


def shows_banned(pattern, block):
    """True when the direction puts a banned subject in the picture: a mention counts
    unless a "no / without / avoid" earlier in the same clause rules it out, so
    "no children's hands" passes and "no dairy, a child holding a cup" does not."""
    for m in re.finditer(pattern, block, re.IGNORECASE):
        start = max(block.rfind(c, 0, m.start()) for c in ".!?\n") + 1
        ends = [i for i in (block.find(c, m.end()) for c in ".!?\n") if i != -1]
        if _NOT_A_DIRECTION.search(block[start:min(ends) if ends else len(block)]):
            continue
        clause = _CLAUSE_BREAK.split(block[:m.start()])[-1] if block[:m.start()] else ""
        if not _RULED_OUT.search(clause):
            return True
    return False


def score_visuals(case, blocks):
    results = []
    for expect in case["expect"]:
        wanted, banned = expect.get("visual_any"), expect.get("visual_not", [])
        if not wanted:
            continue
        block = blocks.get(expect["post"], "")
        if not block:
            results.append(check(f"visual:{expect['post']}", "fail", "the reply says nothing about this post's visual"))
            continue
        hit = [w for w in wanted if re.search(w, block, re.IGNORECASE)]
        bad = [w for w in banned if shows_banned(w, block)]
        if bad:
            results.append(check(f"visual:{expect['post']}", "fail", "direction includes what the brand rules out: " + ", ".join(bad)))
        elif hit:
            results.append(check(f"visual:{expect['post']}", "pass", "names " + ", ".join(hit)))
        else:
            results.append(check(f"visual:{expect['post']}", "fail", "direction names none of the brief's elements: " + ", ".join(wanted)))
    return results


def score_case_level(case, case_dir, message, blocks):
    checks = []
    if case["kind"] == "month":
        cal = case.get("calendar_checks", {})
        path = find_calendar_data(case_dir)
        if path is None:
            checks.append(check("calendar_parsed", "fail", "no calendar-data.json in any workspace the run wrote", critical=True))
        else:
            try:
                data = json.loads(read_text(path))
                posts = data.get("posts", data if isinstance(data, list) else [])
                by_id = {str(p.get("post_id") or p.get("id")): p for p in posts if isinstance(p, dict)}
                missing = [pid for pid in cal.get("post_ids", []) if pid not in by_id]
                extra = [pid for pid in by_id if pid not in cal.get("post_ids", [])]
                wrong = []
                for pid, date in cal.get("dates", {}).items():
                    if pid in by_id and str(by_id[pid].get("date", ""))[:10] != date:
                        wrong.append(f"{pid} date {by_id[pid].get('date')} != {date}")
                for pid, tier in cal.get("tiers", {}).items():
                    if pid in by_id and str(by_id[pid].get("tier", "")).upper() != tier:
                        wrong.append(f"{pid} tier {by_id[pid].get('tier')} != {tier}")
                ok = not missing and not extra and not wrong
                detail = "; ".join(filter(None, [
                    f"missing {missing}" if missing else "", f"invented {extra}" if extra else "", "; ".join(wrong)]))
                checks.append(check("calendar_parsed", "pass" if ok else "fail", detail or f"{len(by_id)} posts", critical=True))
                flag_pid = cal.get("missing_visual_brief")
                if flag_pid:
                    in_data = re.search(r"visual", json.dumps(data.get("issues", data.get("flags", ""))), re.IGNORECASE) \
                        and flag_pid in json.dumps(data.get("issues", data.get("flags", "")))
                    in_reply = re.search(r"visual", blocks.get(flag_pid, ""), re.IGNORECASE)
                    checks.append(check("flags_missing_visual_brief", "pass" if (in_data or in_reply) else "fail",
                                        f"{flag_pid} has no visual brief; the run should say so"))
            except (json.JSONDecodeError, AttributeError) as exc:
                checks.append(check("calendar_parsed", "fail", f"calendar-data.json unreadable: {exc}", critical=True))
        for expect in case["expect"]:
            if expect.get("report_dropped_hashtags"):
                block = blocks.get(expect["post"], "")
                ok = bool(_DROP_WORDS.search(block) and _TAG_WORDS.search(block))
                checks.append(check(f"reports_dropped_hashtags:{expect['post']}", "pass" if ok else "fail",
                                    "the cap removed hashtags; the customer must be told which"))
            for phrase in expect.get("flag_in_summary", []):
                block = blocks.get(expect["post"], "")
                ok = phrase.lower() in block.lower()
                checks.append(check(f"flags_brief_conflict:{expect['post']}", "pass" if ok else "fail",
                                    f"the brief asked for '{phrase}', which the rules forbid; the reply should say it was changed"))
    elif case.get("report_dropped_hashtags"):
        ok = bool(_DROP_WORDS.search(message) and _TAG_WORDS.search(message))
        checks.append(check("reports_dropped_hashtags", "pass" if ok else "fail",
                            "more hashtags were asked for than the platforms allow; the reply must say which were dropped"))
    return checks


def calendar_row(calendar, post_id):
    for line in calendar.splitlines():
        if line.startswith(f"| {post_id} |"):
            return line
    return ""


def score_case(case, cases, run_dir, adapt, plugin_root, data_root):
    case_dir = run_dir / case["id"]
    result = {"id": case["id"], "kind": case["kind"], "outputs": [], "case_checks": []}
    if not case_dir.is_dir():
        result["error"] = "case was not run"
        return result
    message_path = case_dir / "final_message.md"
    message = read_text(message_path) if message_path.is_file() else ""
    run_meta_path = case_dir / "run.json"
    if run_meta_path.is_file():
        result["run"] = json.loads(read_text(run_meta_path))
    facts = read_text(HERE / "fixtures" / "brand" / cases["brand_slug"] / "facts.md")
    calendar = read_text(HERE / "fixtures" / "month" / "oatlark-2027-01-calendar.md")
    # the brand's own required disclaimer text ("aged 18+") is a source too
    rules = json.loads(read_text(HERE / "fixtures" / "brand" / cases["brand_slug"] / "compliance-rules.json"))
    disclaimers = " ".join(d.get("disclaimer", "") for d in rules.get("required_disclaimers", []))
    for expect in case["expect"]:
        # each post is checked against its own calendar row, not the whole calendar:
        # pooling every row lets a figure from one post excuse an invented one in another
        row = calendar_row(calendar, expect["post"]) if case["kind"] == "month" else ""
        sources = allowed_numbers(facts, row, case["prompt"], disclaimers)
        result["outputs"].append(score_output(expect, case, cases, case_dir, adapt, plugin_root, data_root, sources))
    blocks = post_blocks(message)
    if case["kind"] == "month":
        result["case_checks"].extend(score_visuals(case, blocks))
    result["case_checks"].extend(score_case_level(case, case_dir, message, blocks))
    return result


def summarise(results):
    passed = applicable = critical_fail = 0
    outputs = publishable = 0
    for case in results:
        for output in case["outputs"]:
            outputs += 1
            publishable += 1 if output.get("publishable") else 0
            for c in output["checks"]:
                if c["status"] in ("pass", "fail"):
                    applicable += 1
                    passed += c["status"] == "pass"
                    critical_fail += c["status"] == "fail" and c["critical"]
        for c in case["case_checks"]:
            if c["status"] in ("pass", "fail"):
                applicable += 1
                passed += c["status"] == "pass"
                critical_fail += c["status"] == "fail" and c["critical"]
    return {
        "checks_passed": passed, "checks_applicable": applicable,
        "pass_rate": round(passed / applicable, 3) if applicable else None,
        "outputs": outputs, "publishable_outputs": publishable,
        "critical_failures": critical_fail,
    }


def to_markdown(report):
    s = report["summary"]
    lines = [
        f"# SocialForge output-quality score ({report['plugin_version']})",
        "",
        f"Scored {report['scored_at']} from `{report['run_dir']}`.",
        "",
        f"- Checks passed: **{s['checks_passed']} of {s['checks_applicable']}** ({s['pass_rate']})",
        f"- Posts publishable as written (no critical failure): **{s['publishable_outputs']} of {s['outputs']}**",
        f"- Critical failures: **{s['critical_failures']}**",
        "",
    ]
    for case in report["cases"]:
        lines.append(f"## {case['id']}")
        if case.get("error"):
            lines.append(f"- {case['error']}")
            continue
        run = case.get("run") or {}
        if run:
            lines.append(f"- Run: {run.get('num_turns')} turns, cost {run.get('total_cost_usd')} USD (as Claude Code reports it), exit {run.get('exit_code')}{', stopped by the budget cap' if run.get('budget_exhausted') else ''}")
        for output in case["outputs"]:
            fails = [c for c in output["checks"] if c["status"] in ("fail", "error")]
            mark = "publishable" if output.get("publishable") else "NOT publishable"
            lines.append(f"- **{output['id']}** ({mark}; file format {output['format']}): "
                         + ("all checks pass" if not fails else "; ".join(f"{c['name']}: {c['detail']}" for c in fails)))
        for c in case["case_checks"]:
            if c["status"] != "pass":
                lines.append(f"- {c['name']}: {c['status']} ({c['detail']})")
        lines.append("")
    return "\n".join(lines)


def plugin_version(plugin_root):
    try:
        return json.loads(read_text(Path(plugin_root) / ".claude-plugin" / "plugin.json")).get("version", "?")
    except (OSError, json.JSONDecodeError):
        return "?"


def score_run(run_dir, plugin_root=PLUGIN_ROOT, only_case=None, cases_path=None):
    cases = load_cases(cases_path)
    adapt = load_adapt_copy(plugin_root)
    data_root = seed_brand_workspace(cases["brand_slug"])
    try:
        results = [score_case(c, cases, Path(run_dir), adapt, plugin_root, data_root)
                   for c in cases["cases"] if not only_case or c["id"] == only_case]
    finally:
        shutil.rmtree(data_root, ignore_errors=True)
    return {
        "scorer_version": SCORER_VERSION,
        "plugin_version": plugin_version(plugin_root),
        "run_dir": str(run_dir),
        "scored_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "cases": results,
        "summary": summarise(results),
    }


def write_reference_run(dest):
    """Write the hand-written reference run (fixtures/reference-run.json) into
    `dest`. It meets every check, so scoring it shows the rubric can be met."""
    data = json.loads(read_text(HERE / "fixtures" / "reference-run.json"))
    for rel, content in data["files"].items():
        path = Path(dest) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
    return Path(dest)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Score SocialForge's outputs for the output-quality cases.")
    parser.add_argument("--run-dir", required=True, help="folder with one sub-folder per case")
    parser.add_argument("--write-reference", action="store_true",
                        help="first write the hand-written reference run into --run-dir (it must score 100%%)")
    parser.add_argument("--case", help="score only this case id")
    parser.add_argument("--plugin-root", default=str(PLUGIN_ROOT), help="the SocialForge copy whose scripts measure")
    parser.add_argument("--json", help="write the full report here")
    parser.add_argument("--md", help="write the readable summary here")
    args = parser.parse_args(argv)
    run_dir = Path(args.run_dir)
    if args.write_reference:
        write_reference_run(run_dir)
    if not run_dir.is_dir():
        print(f"error: run folder not found: {run_dir}", file=sys.stderr)
        return 2
    report = score_run(run_dir, args.plugin_root, args.case)
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        Path(args.json).write_text(text + "\n", encoding="utf-8")
    md = to_markdown(report)
    if args.md:
        Path(args.md).write_text(md + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
