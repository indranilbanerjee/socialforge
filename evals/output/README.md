# Output-quality eval

`evals/triggers/` tests whether a request reaches the right skill. This folder tests what comes out: the copy a customer would post. It sends a fixed set of real requests to SocialForge, then scores the files it writes against [RUBRIC.md](RUBRIC.md).

| File | What it is |
|---|---|
| `fixtures/brand/oatlark-qa/` | A fictional oat-drink brand: brand config, compliance rules, and the fact sheet that is the only allowed source of facts |
| `fixtures/month/oatlark-2027-01-calendar.md` | A 12-post January calendar across LinkedIn, Instagram, X, Threads, Facebook and Bluesky, with traps planted (RUBRIC.md lists them) |
| `cases.json` | The four requests (the month, plus three single posts) and what each output must and must not contain |
| `score_outputs.py` | The deterministic scorer. Free; the same files always get the same score |
| `run_output_eval.py` | Sends the cases to a headless Claude Code session with this SocialForge loaded, then scores the result. **Paid** |
| `calibrate_voice.py` | Measures the voice checks on human-written 2017 tweets (free; downloads a sample to a folder outside the repo) |
| `fixtures/reference-run.json` | A hand-written run that meets every check; the tests score it and plant faults into it |

## Run it

```bash
# what would run, and the dollar cap per case; spends nothing
python evals/output/run_output_eval.py --plan

# run and score (real model sessions; each case is capped)
python evals/output/run_output_eval.py --yes-spend
python evals/output/run_output_eval.py --yes-spend --case month --judge

# score a run folder again, or score your own outputs laid out the same way
python evals/output/score_outputs.py --run-dir evals/output/results/<time>
```

Results go to `evals/output/results/<time>/` (gitignored): each case's prompt, the session's final reply, copies of every folder SocialForge wrote, `run.json` (turns, cost as Claude Code reports it, exit), `score.json` and `score.md`.

**Cost.** Every case is a full session on your Claude account or API bill. The month case writes 13 captions and runs the copy and compliance scripts for each, so it is the expensive one. `--plan` shows the caps; the real cost is in each case's `run.json`. Nothing runs without `--yes-spend`. The sessions use the `claude` command's own sign-in (or `ANTHROPIC_API_KEY`), not the app you run this from: if it is signed out, the first session stops at sign-in, the run ends there with a message to run `claude auth login`, and nothing is scored. Each session works in its own temporary folder outside the plugin, because Claude Code refuses new files inside a loaded plugin's own folder, and may write outside it only to the folders the eval seeded (`--add-dir`). Its files are copied into the results, and anything it was refused is listed in `run.json` as `permission_denials`.

**What the session can do.** Bash for `python` only, no web tools, no MCP servers, and no third-party provider keys in its environment, so no image or video can be generated. The installed SocialForge is switched off for that session only, so the copy under test is the one that answers. The fictional brand is seeded into a throw-away folder and into the two folders SocialForge may also read (its Claude Code data folder and `~/socialforge-workspace`), each marked; after the session only the marked folders are removed, and a folder with the same name that the eval did not make stops the run instead.

## What it does not measure

- Images and video: generation is paid and out of scope. The visual direction in the reply is checked by keyword and by the judge.
- Whether a post performs. That needs real posting and `ingest-performance`.
- Agent behaviour is sampled: one run of a case is one observation. Report results as "observed n times", and run a case more than once before calling a difference real.
