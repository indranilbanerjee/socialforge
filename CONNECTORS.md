# Connectors

## How tool references work

Plugin files use `~~category` as a placeholder for whatever tool the user connects in that category. For example, `~~calendar` might mean Google Calendar, Notion, or any other scheduling tool with an MCP server.

Plugins are **tool-agnostic** — they describe workflows in terms of categories (calendar, design, image gen, etc.) rather than specific products. No MCP server is pre-configured and no `.mcp.json` ships; the opt-in catalog names specific servers, but any MCP server in that category works.

## Connectors for this plugin

| Category | Placeholder | Included server | Other options | Workflow impact |
|----------|-------------|-----------------|---------------|----------------|
| Calendar | `~~calendar` | Google Calendar | Notion, Asana | Posting schedule, content calendar sync |
| Knowledge base | `~~knowledge base` | Notion | Confluence, Google Drive | Calendar databases, brand guidelines, asset library |
| Design | `~~design` | Canva, Figma | Adobe Creative Cloud | Brand templates, design assets, carousel generation |
| Image generation | `~~image gen` | fal.ai, Replicate | (none shipped: SocialForge's own scripts call Gemini and WaveSpeed directly) | AI-composed creative for all 4 modes |
| Chat | `~~chat` | Slack | Microsoft Teams | Approval notifications, review requests, delivery alerts |
| Email | `~~email` | Gmail | Outlook | Finalized document delivery, approval reminders |
| Project management | `~~project` | Asana | Monday.com, Linear | Post status tracking, publishing schedule |
| Asset management | `~~dam` | Cloudinary | Bynder, Brandfolder | Brand asset library, transformations, CDN delivery |
| Scheduler (opt-in, catalog only) | `~~scheduler` | Postiz | Any scheduler with an MCP server | Optional hand-off after `finalize-month`; nothing is scheduled without explicit approval |
| Business messaging (opt-in, catalog only, beta) | `~~messaging` | WhatsApp Business Tools (Meta) | — | Account and template setup sessions; not part of the monthly pipeline |

The Scheduler and Business messaging entries live only in `.mcp.json.connectors-reference`. They are deliberately not in `.mcp.json.example`, so `cp .mcp.json.example .mcp.json` never connects a server that can schedule public posts or message customers; copy those entries by hand when you want them.

## The plugin works without connectors

## Asset Storage Architecture

SocialForge supports multiple asset storage backends. The priority order:

| Storage | Cowork | Claude Code | Best For |
|---------|--------|-------------|----------|
| **Google Drive** | ✅ Platform integration | Download + local index | Agencies (natural client folder structure) |
| **Cloudinary** | ✅ HTTP MCP | ✅ HTTP MCP | Professional DAM (transformations, CDN, tagging) |
| **Local folder** | Session-only (VM resets) | ✅ Persistent | Solo users, local workflows |

**Brand configs and indexes** are stored in the SocialForge workspace folder: `~/socialforge-workspace/` on Claude Code, which survives sessions and plugin updates. Claude Code does not pass `CLAUDE_PLUGIN_DATA` to the commands Claude runs; a host that does gets `$CLAUDE_PLUGIN_DATA/socialforge/`. In Cowork the VM's filesystem resets at session end, so export what you need to keep.

**Asset images** stay in their original location (Drive, Cloudinary, local). SocialForge stores only the AI-analyzed metadata index, not the images themselves.

### For Agencies (Recommended Setup)

```
Google Drive (asset images) → /socialforge:index-assets (AI analysis) → asset-index.json (persistent)
                                                                     ↓
Cloudinary (optional DAM) ────────────────────────────────→ CDN delivery + transformations
```

**All 21 skills, 5 agents, 31 scripts, and 18 commands work immediately** without any connectors. Connectors add live data and execution capabilities:

- Without Notion: Parse calendars from DOCX/XLSX/text (no Notion database sync)
- Without fal.ai/Replicate: Use Gemini API directly for image generation (requires GEMINI_API_KEY)
- Without Slack/Gmail: Review in-conversation, deliver files locally
- Without Google Calendar: Manually set posting dates and times

## Platform-level integrations

Some services are connected at the **Claude platform level** rather than through MCP:

| Service | Platform integration | MCP alternative |
|---------|---------------------|-----------------|
| Google Drive | Yes — connect in Settings → Integrations | HTTP connector from your host or an aggregator; SocialForge gives no npx command |
| Google Docs | Yes — connect in Settings → Integrations | HTTP connector from your host or an aggregator; SocialForge gives no npx command |

## Managing connectors

| Command | What it does |
|---------|-------------|
| `/socialforge:status` | Shows which connectors are active and what they enable |
| `/socialforge:new-month` | Checks for required connectors at pipeline start |

## Advanced configuration (Claude Code)

For Claude Code CLI users who want to customize the MCP configuration:

```bash
cp .mcp.json.example .mcp.json
```

Edit `.mcp.json` to add, remove, or reconfigure connectors. All servers use HTTP transport (no npx required). SocialForge ships no npx package and gives no `npx -y` command for any service: `npx -y <name>` runs whatever is published under that name with your API keys in its environment, so a package that is not the service vendor's own is never offered.
