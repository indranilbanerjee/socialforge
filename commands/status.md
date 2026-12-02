---
description: "Show production status for the active brand and month. \"where are we on this month\""
argument-hint: "[--brand <name>]"
---

# Status

> **Script location.** If your host does not set `${CLAUDE_PLUGIN_ROOT}`, the scripts are in this plugin's `scripts/` folder, next to `skills/`. Run them with Python 3.10 or newer: `python`, or `python3` where `python` is not found (macOS, many Linux systems).

Show the production dashboard for the current brand and month.

First run `python "${CLAUDE_PLUGIN_ROOT}/scripts/status_manager.py" --action session-init`. It prints the workspace folder every SocialForge script reads (`~/socialforge-workspace` on Claude Code). If it lists `legacy` items (brands or months an earlier SocialForge version saved in Claude Code's plugin-data folder, where the scripts never look), tell the user and offer `--action adopt-legacy`, which copies them into the workspace and overwrites nothing.

## Output
```
SocialForge Status — AcmeCorp / April 2026

Posts: 28 total | 18 generated | 6 approved | 4 pending
Quality: Avg 8.2/10 | Lowest: P14 (6.8 — visual quality)
Compliance: 26 passed | 2 flagged (P09: data claim, P22: disclaimer)

By Platform:
  LinkedIn: 12 posts (8 ready, 4 pending)
  Instagram: 10 posts (6 ready, 4 pending)
  X: 6 posts (4 ready, 2 pending)

By Tier:
  HERO: 4/4 generated, 2/4 approved
  HUB: 10/14 generated
  HYGIENE: 4/10 generated

Next: Generate remaining 10 posts (/socialforge:generate-all)
      Review generated posts (/socialforge:review)
```
