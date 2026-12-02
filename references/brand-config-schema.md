# Brand Config Schema Reference

> **Script location.** If your host does not set `${CLAUDE_PLUGIN_ROOT}`, the scripts are in this plugin's `scripts/` folder, next to `skills/`. Run them with Python 3.10 or newer: `python`, or `python3` where `python` is not found (macOS, many Linux systems).

JSON schema for `brand-config.json` — the core brand identity file loaded by `/socialforge:brand-setup`.

## Location

```
~/socialforge-workspace/brands/<brand-slug>/brand-config.json
```

That is the folder SocialForge's scripts use on Claude Code, which does not pass `CLAUDE_PLUGIN_DATA` to the commands Claude runs. On a host that does, they use `$CLAUDE_PLUGIN_DATA/socialforge/brands/<brand-slug>/brand-config.json`. `python "${CLAUDE_PLUGIN_ROOT}/scripts/status_manager.py" --action session-init` prints the folder in use.

## Top-Level Fields

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `brand_name` | string | Yes | Display name of the brand |
| `brand_slug` | string | Yes | Kebab-case identifier used in file paths and references |
| `tagline` | string | No | Brand tagline or slogan |
| `industry` | string | Yes | Industry vertical (e.g., "fintech", "saas", "ecommerce") |
| `website` | string | No | Primary website URL |
| `logo_files` | object | No | Paths to logo variants (see below) |
| `colors` | object | Yes | Brand color palette (see below) |
| `fonts` | object | No | Typography definitions (see below) |
| `visual_style` | string | No | High-level visual direction (e.g., "minimal", "bold", "corporate") |
| `image_rules` | object | No | Constraints for image usage (see below) |
| `logo_overlay` | object | No | Logo placement rules for composited images (see below) |
| `social_profiles` | object | No | Platform handle mapping (see below) |
| `languages` | array | No | Supported languages, first is primary (e.g., `["en", "es"]`) |
| `brand_hashtags` | array | No | Default hashtags appended to social posts |
| `model_pins` | object | No | Model ids this brand pins for a named job, so the brand's output stays on one model (see below) |

## `logo_files`

```json
{
  "primary": "logos/logo-full.png",
  "icon": "logos/logo-icon.png",
  "dark_bg": "logos/logo-white.png",
  "light_bg": "logos/logo-dark.png"
}
```

All paths are relative to the brand directory.

## `colors`

| Sub-field | Type | Description |
|-----------|------|-------------|
| `primary` | string | Primary brand color (hex, e.g., `"#1A73E8"`) |
| `secondary` | string | Secondary accent color |
| `accent` | string | Highlight/CTA color |
| `background` | string | Default background color |
| `text` | string | Default body text color |
| `text_light` | string | Text color for dark backgrounds |
| `gradient` | array | Gradient stops, e.g., `["#1A73E8", "#34A853"]` |
| `social_overlay` | string | Color used for text overlays on images |

## `fonts`

```json
{
  "heading": "Inter",
  "body": "Inter",
  "accent": "Space Grotesk",
  "fallback": "Arial, sans-serif"
}
```

## `image_rules`

| Sub-field | Type | Description |
|-----------|------|-------------|
| `prefer_photography` | boolean | Prefer real photos over illustrations |
| `avoid_stock` | boolean | Flag stock-looking imagery for review |
| `min_resolution` | string | Minimum acceptable resolution (e.g., `"1080x1080"`) |
| `banned_subjects` | array | Subjects to never depict (e.g., `["alcohol", "weapons"]`) |
| `style_keywords` | array | Keywords for AI image generation prompts |

## `logo_overlay`

| Sub-field | Type | Description |
|-----------|------|-------------|
| `position` | string | Placement: `"bottom-right"`, `"bottom-left"`, `"top-right"`, `"top-left"` |
| `opacity` | number | 0.0 to 1.0 |
| `max_width_pct` | number | Max width as percentage of image width (e.g., `15`) |
| `padding_px` | number | Padding from edge in pixels |

## `social_profiles`

```json
{
  "linkedin": "company/acme-corp",
  "instagram": "@acmecorp",
  "x": "@acmecorp",
  "facebook": "acmecorp",
  "tiktok": "@acmecorp",
  "youtube": "@AcmeCorp"
}
```

## `model_pins`

An object that maps a job name to a model id. Without a pin, each job takes its model at run time (from the provider's own model list, falling back to the shipped registry). A pin keeps one brand's output on one model, for example so a photo library stays analysed by the same vision model and its tags stay comparable.

| Job | Used by | What the pin names |
|-----|---------|--------------------|
| `index-assets.vision.google` | `scripts/index_assets.py` | the Google vision model that describes each photo |

```json
"model_pins": { "index-assets.vision.google": "<a model id from your Google key's model list>" }
```

A pin is a name asked for, not a promise it keeps working: a deprecated model runs with a warning that names its retirement date and replacement, and a retired one stops the run (exit 2, nothing sent) and names the replacement, offline as well as online. On a Vertex AI run the pin is sent as asked and the run says it was not checked, because the Gemini API's deprecation data does not describe Vertex. Remove the pin to return to the run-time choice. A pin that is not a model id (a number, an empty string, a list) stops the run instead of being ignored. The pin beats `--model`.

## Example

```json
{
  "brand_name": "Acme Corp",
  "brand_slug": "acme-corp",
  "tagline": "Build better, ship faster",
  "industry": "saas",
  "website": "https://acme.com",
  "colors": {
    "primary": "#1A73E8",
    "secondary": "#34A853",
    "accent": "#FBBC04",
    "background": "#FFFFFF",
    "text": "#202124",
    "text_light": "#FFFFFF"
  },
  "fonts": {
    "heading": "Inter",
    "body": "Inter"
  },
  "visual_style": "modern-minimal",
  "brand_hashtags": ["#AcmeCorp", "#BuildBetter"],
  "languages": ["en"]
}
```

## Validation

- `brand_name` and `brand_slug` must be present or the pipeline aborts.
- `colors.primary` is required — all other color fields fall back to defaults.
- `brand_slug` must match the directory name under the workspace's `brands/` folder (`~/socialforge-workspace/brands/` on Claude Code).
