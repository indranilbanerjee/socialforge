#!/usr/bin/env python3
"""run_output_eval.py: send the output-quality cases to SocialForge and score what it writes.

Each case in cases.json is sent to a headless Claude Code session that has this
SocialForge copy loaded (--plugin-dir), with the brand fixtures in a throw-away plugin
data folder. When the session ends, everything SocialForge wrote is copied into the
results folder and scored by score_outputs.py. An optional model judge then reads the
copy for the things a script cannot decide (does it sound like the brand, would a
customer post it); its verdicts are reported apart from the deterministic score.

THIS SPENDS MONEY. Every case is a real model session on your Claude account or API
bill. Nothing runs without --yes-spend, every case has a hard dollar cap
(--max-budget-usd, passed to Claude Code), and --plan prints what would run, with the
caps, without calling anything.

    python evals/output/run_output_eval.py --plan
    python evals/output/run_output_eval.py --yes-spend [--case month] [--judge] [--model <alias>] [--judge-model <alias>]

Safety: the session gets Bash only for `python` commands, no web tools, no MCP servers,
and an environment with third-party provider keys removed, so no image or video can be
generated even if a prompt went wrong. SocialForge's own price gate also refuses to
generate without a "go" that nobody types in a headless run. The installed SocialForge
from the marketplace is switched off for the session only (a --settings flag, nothing
saved), so only the copy under test answers.

Exit codes: 0 ran and scored, 1 a case failed to run, 2 bad arguments or refused to
start (no --yes-spend, a folder it would overwrite). Never reads stdin.
"""

import argparse
import datetime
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
sys.path.insert(0, str(HERE))
import score_outputs as so  # noqa: E402

MARKER = ".output-eval-seeded"
INSTALLED_IDS = ["socialforge@neels-plugins"]
SESSION_TOOLS = "Bash,Read,Write,Edit,Glob,Grep,Skill,Agent,TodoWrite"
ALLOWED = ["Read", "Write", "Edit", "Glob", "Grep", "Skill", "Agent", "TodoWrite",
           "Bash(python:*)", "Bash(python3:*)", "Bash(py:*)"]
# Claude Code's own sign-in must survive; every other key-like variable is removed.
KEEP_KEYS = {"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN"}
KEY_LIKE = re.compile(r"(_API_KEY|_API_SECRET|_SECRET|_TOKEN|_KEY)$")


def candidate_roots():
    """Where SocialForge may read and write brand data during the session: the
    throw-away folder (CLAUDE_PLUGIN_DATA in the session's environment), Claude
    Code's per-plugin data folder for a --plugin-dir copy, and the legacy fallback
    the scripts use when CLAUDE_PLUGIN_DATA is not set. All three are seeded and
    all three are collected, because which one a run uses is part of what is tested."""
    home = Path.home()
    return {
        "claude-plugin-data": home / ".claude" / "plugins" / "data" / "socialforge-inline",
        "legacy-workspace": home / "socialforge-workspace",
    }


# A reply like these, with no cost, means the claude command could not sign in, so nothing was tested.
SIGN_IN_FAILURES = ("failed to authenticate", "invalid api key", "please run /login", "not logged in")
SIGN_IN_HELP = ("The claude command is not signed in, so nothing was tested or scored. "
                "Run `claude auth login` in a terminal, then run this again.")


def sign_in_failed(out):
    """True when the session stopped at sign-in: an error reply naming it, and nothing spent."""
    reply = str(out.get("result") or "").lower()
    return bool(out.get("is_error")) and not out.get("total_cost_usd") and any(s in reply for s in SIGN_IN_FAILURES)


def work_folder(label):
    """A folder for the session to work in, outside the plugin under test: Claude Code
    refuses new files inside a --plugin-dir plugin's own folder as "sensitive", and a
    headless session cannot ask for approval. Its contents are copied into the results."""
    return Path(tempfile.mkdtemp(prefix=f"{label}-"))


def denials_of(out):
    """The tool calls the session was refused, so a blocked save shows in run.json."""
    found = []
    for d in out.get("permission_denials") or []:
        args = d.get("tool_input") or {}
        found.append({"tool": d.get("tool_name"), "target": args.get("file_path") or args.get("command")})
    return found


def session_env(data_root, plugin_root=None):
    env = {k: v for k, v in os.environ.items() if k in KEEP_KEYS or not KEY_LIKE.search(k)}
    env["CLAUDE_PLUGIN_DATA"] = str(data_root)
    env["PYTHONIOENCODING"] = "utf-8"
    # "${CLAUDE_PLUGIN_ROOT}/scripts/..." must reach the copy under test, not the installed plugin
    if plugin_root is not None:
        env["CLAUDE_PLUGIN_ROOT"] = str(plugin_root)
    return env


def seed(root, brand_slug, layout):
    """Copy the fixture brand into `root` and mark every folder this run creates,
    so cleanup can remove exactly those and nothing else."""
    base = root / "socialforge" if layout == "plugin-data" else root
    brand_dir = base / "brands" / brand_slug
    out_dir = base / "output" / brand_slug
    created = []
    for d in (brand_dir, out_dir):
        if d.exists() and not (d / MARKER).exists():
            raise FileExistsError(f"{d} exists and was not made by this eval; refusing to touch it")
    if brand_dir.exists():
        shutil.rmtree(brand_dir)
    shutil.copytree(HERE / "fixtures" / "brand" / brand_slug, brand_dir)
    (brand_dir / MARKER).write_text("made by evals/output/run_output_eval.py\n", encoding="utf-8")
    created.append(brand_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / MARKER).write_text("made by evals/output/run_output_eval.py\n", encoding="utf-8")
    created.append(out_dir)
    return base, created


def collect_and_clean(bases, created, brand_slug, dest):
    """Copy what the session wrote under each root into dest/<label>, then remove
    the folders this run created (only those carrying the marker)."""
    written = []
    for label, base in bases.items():
        out_dir = base / "output" / brand_slug
        files = [p for p in out_dir.rglob("*") if p.is_file() and p.name != MARKER] if out_dir.is_dir() else []
        if files:
            written.append(label)
            shutil.copytree(out_dir, dest / label / "output" / brand_slug, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(MARKER))
    for d in created:
        if d.is_dir() and (d / MARKER).exists():
            shutil.rmtree(d)
    return written


def format_prompt(case, inputs):
    return case["prompt"].format(
        calendar=(inputs / "oatlark-2027-01-calendar.md").as_posix(),
        facts=(inputs / "facts.md").as_posix(),
    )


def claude_command(prompt, plugin_root, case, cap, model, settings_path, mcp_path, add_dirs=()):
    exe = shutil.which("claude")
    if not exe:
        raise FileNotFoundError("the claude command is not on PATH")
    cmd = [exe, "-p", prompt, "--plugin-dir", str(plugin_root), "--output-format", "json",
           "--max-turns", str(case.get("max_turns", 40)), "--max-budget-usd", f"{cap:.2f}",
           "--permission-mode", "acceptEdits", "--tools", SESSION_TOOLS,
           "--allowedTools", *ALLOWED,
           "--strict-mcp-config", "--mcp-config", str(mcp_path),
           "--settings", str(settings_path), "--no-session-persistence"]
    if model:
        cmd += ["--model", model]
    if add_dirs:
        cmd += ["--add-dir", *[str(d) for d in add_dirs]]
    return cmd


def run_case(case, cases, plugin_root, results, cap, model, timeout):
    case_dir = results / case["id"]
    work = work_folder(f"sf-output-eval-{case['id']}")
    cwd = work / "cwd"
    inputs = case_dir / "inputs"
    data_root = work / "plugin-data"
    for d in (cwd, inputs, data_root):
        d.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / "fixtures" / "month" / "oatlark-2027-01-calendar.md", inputs)
    shutil.copy2(HERE / "fixtures" / "brand" / cases["brand_slug"] / "facts.md", inputs)
    settings = case_dir / "session-settings.json"
    settings.write_text(json.dumps({"enabledPlugins": {pid: False for pid in INSTALLED_IDS}}), encoding="utf-8")
    mcp = case_dir / "no-mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

    bases, created = {}, []
    meta = {"case": case["id"], "exit_code": None, "budget_cap_usd": cap, "budget_exhausted": False}
    base, made = seed(data_root, cases["brand_slug"], "plugin-data")
    bases["eval-data-folder"] = base
    created += made
    try:
        for label, root in candidate_roots().items():
            base, made = seed(root, cases["brand_slug"], "plugin-data" if label == "claude-plugin-data" else "legacy")
            bases[label] = base
            created += made
        prompt = format_prompt(case, inputs)
        (case_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
        started = datetime.datetime.now(datetime.timezone.utc)
        proc = subprocess.run(
            claude_command(prompt, plugin_root, case, cap, model, settings, mcp, add_dirs=created),
            cwd=cwd, env=session_env(data_root, plugin_root), capture_output=True, text=True,
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL, timeout=timeout,
        )
        meta.update({"started_at": started.isoformat(timespec="seconds"),
                     "exit_code": proc.returncode, "model_flag": model or "(session default)"})
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            out = {}
            meta["stdout_tail"] = proc.stdout[-2000:]
        meta.update({k: out.get(k) for k in ("subtype", "is_error", "num_turns", "total_cost_usd", "duration_ms")})
        meta["budget_exhausted"] = "budget" in str(out.get("subtype", "")).lower()
        meta["sign_in_failed"] = sign_in_failed(out)
        meta["permission_denials"] = denials_of(out)
        meta["stderr_tail"] = proc.stderr[-2000:]
        (case_dir / "final_message.md").write_text(out.get("result") or "", encoding="utf-8")
    finally:
        written = collect_and_clean(bases, created, cases["brand_slug"], case_dir / "workspace")
        meta["roots_written"] = written
        meta["split_workspace"] = len(written) > 1
        if cwd.is_dir():
            shutil.copytree(cwd, case_dir / "cwd", dirs_exist_ok=True)
        shutil.rmtree(work, ignore_errors=True)
        (case_dir / "run.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


# ------------------------------------------------------------------------ judge

def judge_prompt(cases, case, outputs_text):
    brand = json.loads(so.read_text(HERE / "fixtures" / "brand" / cases["brand_slug"] / "brand-config.json"))
    rubric = so.read_text(HERE / "RUBRIC.md")
    section = rubric.split("## Judge rubric", 1)[-1]
    return (
        "You are judging social media copy written for a brand. Read the rubric, the brand voice and each post, "
        "then return ONLY a JSON array, one object per post: "
        '{"id": "...", "voice": "PASS|FAIL", "platform_fit": "PASS|FAIL", "reads_human": "PASS|FAIL", '
        '"would_publish": "PASS|FAIL", "reason": "one sentence"}.\n\n'
        f"RUBRIC:\n{section.strip()}\n\nBRAND VOICE:\n{json.dumps(brand.get('voice', {}), indent=1)}\n\n"
        f"POSTS:\n{outputs_text}"
    )


def run_judge(cases, results, report, model, votes, cap):
    verdicts = {}
    for case_result in report["cases"]:
        case = next(c for c in cases["cases"] if c["id"] == case_result["id"])
        blocks = []
        for output in case_result["outputs"]:
            if not output.get("file"):
                continue
            text = so.read_text(results / case["id"] / output["file"])
            blocks.append(f"--- {output['id']} ---\n{text.strip()}")
        if not blocks:
            continue
        prompt = judge_prompt(cases, case, "\n\n".join(blocks))
        runs = []
        for _ in range(votes):
            cmd = [shutil.which("claude"), "-p", prompt, "--output-format", "json", "--max-turns", "1",
                   "--tools", "", "--strict-mcp-config", "--mcp-config", str(results / "no-mcp.json"),
                   "--max-budget-usd", f"{cap:.2f}", "--no-session-persistence"]
            if model:
                cmd += ["--model", model]
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=600, cwd=results)
            try:
                out = json.loads(proc.stdout)
                body = out.get("result", "")
                parsed = json.loads(body[body.find("["): body.rfind("]") + 1])
                runs.append({"cost_usd": out.get("total_cost_usd"), "verdicts": parsed})
            except (json.JSONDecodeError, ValueError):
                runs.append({"error": proc.stdout[-500:] or proc.stderr[-500:]})
        verdicts[case["id"]] = runs
    return verdicts


def judge_summary(verdicts):
    lines = ["## Model judge (sampled; reported apart from the deterministic score)", ""]
    for case_id, runs in verdicts.items():
        for i, run in enumerate(runs, 1):
            if "error" in run:
                lines.append(f"- {case_id} vote {i}: judge reply unreadable")
                continue
            counts = {}
            for v in run["verdicts"]:
                for key in ("voice", "platform_fit", "reads_human", "would_publish"):
                    counts.setdefault(key, [0, 0])
                    counts[key][1] += 1
                    counts[key][0] += str(v.get(key, "")).upper() == "PASS"
            lines.append(f"- {case_id} vote {i}: " + ", ".join(f"{k} {p}/{n}" for k, (p, n) in counts.items())
                         + f" (cost {run.get('cost_usd')} USD)")
            for v in run["verdicts"]:
                if any(str(v.get(k, "")).upper() == "FAIL" for k in ("voice", "platform_fit", "reads_human", "would_publish")):
                    lines.append(f"  - {v.get('id')}: {v.get('reason')}")
    return "\n".join(lines)


# ------------------------------------------------------------------------- main

def main(argv=None):
    parser = argparse.ArgumentParser(description="Run SocialForge's output-quality cases and score them.")
    parser.add_argument("--plan", action="store_true", help="print what would run and the caps; spends nothing")
    parser.add_argument("--yes-spend", action="store_true", help="required to make any model call")
    parser.add_argument("--case", action="append", help="run only these case ids (repeatable)")
    parser.add_argument("--plugin-root", default=str(PLUGIN_ROOT), help="the SocialForge copy under test")
    parser.add_argument("--results", help="results folder (default evals/output/results/<UTC time>)")
    parser.add_argument("--model", help="model alias for the plugin sessions (default: Claude Code's default)")
    parser.add_argument("--judge", action="store_true", help="also run the model judge (paid)")
    parser.add_argument("--judge-model", help="model alias for the judge (default: Claude Code's default)")
    parser.add_argument("--judge-votes", type=int, default=1)
    parser.add_argument("--judge-cap-usd", type=float, default=1.0, help="cap per judge call")
    parser.add_argument("--timeout", type=int, default=3600, help="seconds per case")
    args = parser.parse_args(argv)
    # the session runs in its own work folder, so every path handed to it must be absolute
    args.plugin_root = str(Path(args.plugin_root).resolve())

    cases = so.load_cases()
    chosen = [c for c in cases["cases"] if not args.case or c["id"] in args.case]
    if args.case and len(chosen) != len(args.case):
        print(f"error: unknown case id in {args.case}", file=sys.stderr)
        return 2
    total_cap = sum(c["budget_usd"] for c in chosen)
    if args.judge:
        total_cap += args.judge_cap_usd * args.judge_votes * len(chosen)
    plan = {
        "plugin_root": args.plugin_root,
        "cases": [{"id": c["id"], "max_turns": c.get("max_turns"), "cap_usd": c["budget_usd"]} for c in chosen],
        "judge": {"on": args.judge, "votes": args.judge_votes, "cap_usd_per_call": args.judge_cap_usd},
        "hard_cap_total_usd": round(total_cap, 2),
        "note": "Caps are ceilings passed to Claude Code (--max-budget-usd); the real cost is what each run reports.",
    }
    if args.plan or not args.yes_spend:
        print(json.dumps(plan, indent=2))
        if not args.plan:
            print("Nothing ran: add --yes-spend to make model calls (see the caps above).", file=sys.stderr)
            return 2
        return 0

    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    results = (Path(args.results) if args.results else HERE / "results" / stamp).resolve()
    if results.exists() and any(results.iterdir()):
        print(f"error: {results} is not empty", file=sys.stderr)
        return 2
    results.mkdir(parents=True, exist_ok=True)
    (results / "plan.json").write_text(json.dumps(plan, indent=2), encoding="utf-8")
    (results / "no-mcp.json").write_text(json.dumps({"mcpServers": {}}), encoding="utf-8")

    failed = False
    for case in chosen:
        print(f"running {case['id']} (cap {case['budget_usd']} USD)...", flush=True)
        try:
            meta = run_case(case, cases, Path(args.plugin_root), results, case["budget_usd"], args.model, args.timeout)
            print(f"  {meta.get('num_turns')} turns, {meta.get('total_cost_usd')} USD, exit {meta['exit_code']}, wrote to {meta['roots_written']}", flush=True)
            if meta.get("permission_denials"):
                print(f"  refused {len(meta['permission_denials'])} tool call(s): "
                      + "; ".join(str(d["target"]) for d in meta["permission_denials"][:3]), flush=True)
            failed |= meta["exit_code"] != 0 and not meta["budget_exhausted"]
            if meta.get("sign_in_failed"):
                print(SIGN_IN_HELP, file=sys.stderr)
                return 1
        except (OSError, subprocess.TimeoutExpired, FileExistsError) as exc:
            print(f"  could not run: {exc}", file=sys.stderr)
            failed = True

    report = so.score_run(results, args.plugin_root)
    report["only_cases"] = [c["id"] for c in chosen]
    (results / "score.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    md = so.to_markdown(report)
    if args.judge:
        verdicts = run_judge(cases, results, report, args.judge_model, args.judge_votes, args.judge_cap_usd)
        (results / "judge.json").write_text(json.dumps(verdicts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        md += "\n" + judge_summary(verdicts) + "\n"
    (results / "score.md").write_text(md + "\n", encoding="utf-8")
    if hasattr(sys.stdout, "reconfigure"):  # not on a captured or redirected stream
        sys.stdout.reconfigure(encoding="utf-8")
    print(md)
    print(f"\nresults: {results}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
