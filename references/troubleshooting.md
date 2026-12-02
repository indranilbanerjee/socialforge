# Troubleshooting Guide

> **Script location.** If your host does not set `${CLAUDE_PLUGIN_ROOT}`, the scripts are in this plugin's `scripts/` folder, next to `skills/`. Run them with Python 3.10 or newer: `python`, or `python3` where `python` is not found (macOS, many Linux systems).

Common SocialForge errors with causes and fixes.

---

## "Brand not found"

**When:** Any command that requires brand context (most commands).

**Cause:** No `brand-config.json` exists in the workspace's `brands/<brand-slug>/` folder (`~/socialforge-workspace/brands/<brand-slug>/` on Claude Code), or the slug doesn't match.

**Fix:**
1. Run `python "${CLAUDE_PLUGIN_ROOT}/scripts/status_manager.py" --action session-init`. It prints the workspace and its brands. If it lists `legacy` items, an earlier SocialForge version saved the brand in Claude Code's plugin-data folder, where the scripts never look: `--action adopt-legacy` copies it across and overwrites nothing.
2. If the brand isn't there at all, run `/socialforge:brand-setup` to create it.
3. If it is there under another name, check the slug and verify the directory name matches exactly.
4. Ensure `brand-config.json` contains valid JSON with `brand_name` and `brand_slug` fields.

---

## "No assets indexed"

**When:** Visual production phase, or any command referencing the asset index.

**Cause:** `asset-index.json` doesn't exist or contains zero assets.

**Fix:**
1. Run `/socialforge:index-assets` to scan and index the brand's asset directory.
2. Verify assets exist in the brand's `assets/` folder — the indexer needs actual image files.
3. Check that image files are in supported formats: `.jpg`, `.jpeg`, `.png`, `.webp`.
4. If assets are in a non-standard location, specify the path when running the indexer.

---

## "Image generation failed"

**When:** Phase 4 (Visual Production) using STYLE_REFERENCED or PURE_CREATIVE modes.

**Cause:** API key missing, rate limit hit, or provider outage.

**Fix:**
1. Re-run `/socialforge:setup` and confirm the image/video credentials are stored. Credentials live in plugin persistent data, not a project `.env`.
2. Check provider status pages for outages.
3. If rate-limited, wait and retry. The pipeline supports resuming from the failed post.
4. Try switching providers: update the post's visual config or set a fallback provider in settings.
5. As a workaround, switch the post to `ANCHOR_COMPOSE` or `ENHANCE_EXTEND` mode using an existing asset.

---

## "Playwright not installed"

**When:** Carousel rendering or gallery build.

**Cause:** Playwright or its Chromium browser binary is not installed.

**Fix:**
1. Install Playwright and its browser with the pinned commands that `install_deps.py` (the plugin's `scripts` folder; it prints exact pinned commands and installs only when you pass `--install`) prints for `--groups carousel`
2. Re-run the failed step
3. If in a restricted environment (Cowork VM), check that Chromium dependencies are available. Run `playwright install-deps` for system-level dependencies.
4. Verify installation: `python -c "from playwright.sync_api import sync_playwright; print('OK')"`

---

## "API key missing"

**When:** Any operation requiring an external service (image generation, MCP connectors).

**Cause:** The required credential was never stored, or the environment variable fallback isn't set.

**Fix:**
1. Identify which key is needed from the error message.
2. Run `/socialforge:setup` — it stores image (Vertex AI) and video (WaveSpeed) credentials in plugin persistent data. This is the supported path.
3. As a documented fallback, export the key as an environment variable in the shell that launches the session, then restart the session.
4. For MCP connectors (Slack, Notion, etc.): SocialForge ships **zero** active MCP servers — no `.mcp.json` ships, by design. The 12 HTTP connectors are an opt-in catalog. Copy the server block you want from `.mcp.json.connectors-reference` into your own `.mcp.json`, supply its credentials, and restart the session.

---

## "Compliance blocked"

**When:** Phase 6 (Compliance Check) or during review.

**Cause:** Post content triggered a `"block"` severity rule in `compliance-rules.json`.

**Fix:**
1. Read the error details — it will identify the banned phrase or rule that triggered.
2. Check `compliance-rules.json` for the specific rule and its `suggestion` field.
3. Revise the copy using the suggested replacement.
4. If the rule is a false positive, update `compliance-rules.json` to adjust the `match_type` or change severity to `"warn"`.
5. Re-run compliance check after editing.

---

## "Gallery build failed"

**When:** Phase 7 (Gallery Build) — assembling the visual review gallery.

**Cause:** Missing image files, Playwright failure, or file path issues.

**Fix:**
1. Check that all posts in `status-tracker.json` marked `approved` have image files at their expected paths.
2. Verify Playwright is installed (see "Playwright not installed" above).
3. Check disk space — gallery builds generate multiple image variants.
4. Look for path issues: Windows backslashes vs. forward slashes in file references.
5. Re-run the gallery build. It will skip already-rendered posts and only process missing ones.

---

## "DOCX assembly failed"

**When:** Phase 8 (Export) when generating the content calendar DOCX.

**Cause:** `assemble_docx.js` does not write a `.docx` file: it emits the calendar document as structured JSON (`docx_output` says so) for you or Claude to convert. A missing template or incomplete post data is the usual failure.

**Fix:**
1. Check the JSON structure the script wrote; convert it to `.docx` with your own tool if you need that format.
2. Verify the template exists in the expected location.
3. Check that all posts referenced in the export have complete data (copy, visual paths, metadata).
4. If a specific post causes failure, check its entry in `status-tracker.json` for missing fields.
5. Try exporting without the problematic post by setting its status to `"blocked"`.

---

## General Debugging Steps

1. **Check status tracker** — `status-tracker.json` shows exactly where the pipeline stopped.
2. **Check brand config** — Most errors trace back to missing or malformed `brand-config.json`.
3. **Check file paths** — Use forward slashes. Verify files exist at referenced paths.
4. **Check dependencies** — `install_deps.py` (the plugin's `scripts` folder; it prints exact pinned commands and installs only when you pass `--install`) reports what is present and what is missing.
5. **Resume, don't restart** — The pipeline is designed to resume from the last successful phase. You rarely need to start over.

---

## "Background removal failed" / rembg not available

**When:** compose_image.py remove-bg fails in Cowork or restricted environments
**Cause:** rembg requires C-extension libraries that may not compile in all environments
**Fix:**
1. **Automatic fallback:** Script falls back to basic white-background removal (threshold-based). Works for product-on-white images.
2. **Manual:** Upload pre-masked images (PNG with alpha channel) — skip background removal entirely
3. **Claude Code:** `install_deps.py --groups background-removal` prints the pinned `rembg` command for full Claude Code environments
