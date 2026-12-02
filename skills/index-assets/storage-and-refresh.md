# index-assets — storage location and refresh behaviour

> **Script location.** If your host does not set `${CLAUDE_PLUGIN_ROOT}`, the scripts are in this plugin's `scripts/` folder, next to `skills/`. Run them with Python 3.10 or newer: `python`, or `python3` where `python` is not found (macOS, many Linux systems).

Supplementary to `SKILL.md`. Read this when the user asks where the index lives, why
`--refresh` did or did not ask for a source path, or the index is "missing" after a
host change. Everything below is read from `scripts/index_assets.py`.

## Where the index is written

`asset-index.json` is saved per brand:

1. `$CLAUDE_PLUGIN_DATA/socialforge/brands/{brand}/asset-index.json` — when the commands
   Claude runs are given `CLAUDE_PLUGIN_DATA` (or the Agent Plugins name `PLUGIN_DATA`) and
   the directory exists. Claude Code fills the variable into skill text but does not pass it
   to commands, so on Claude Code this root is not used.
2. `~/socialforge-workspace/brands/{brand}/asset-index.json` — otherwise, and always on
   Claude Code.

`python "${CLAUDE_PLUGIN_ROOT}/scripts/status_manager.py" --action session-init` prints the
root in use as `workspace`. If an index "disappeared", run it before re-indexing: a
different host lands in the other location, and a brand an earlier SocialForge version
saved under Claude Code's plugin-data folder shows under `legacy`; `--action adopt-legacy`
copies it into the workspace (it overwrites nothing).

## `--source` and `--refresh`

```
/socialforge:index-assets acme-corp --source /path/to/photos
/socialforge:index-assets acme-corp --source /path/to/photos --refresh   (only new/changed files)
/socialforge:index-assets acme-corp --refresh                            (reuse the recorded source)
```

- The first index of a brand needs `--source`.
- A later run may omit `--source`: the script reuses the `source_path` recorded in the
  previous `asset-index.json`, then the `path` / `url` in the brand's `asset-source.json`.
  Only when neither exists does it stop with "`--source` is required".
- A Google Drive URL cannot be crawled by the script itself. Download the folder locally
  and pass the local path, or (in Cowork) provide the folder contents through the Drive
  integration.
