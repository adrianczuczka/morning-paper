---
name: morning-paper
description: >-
  Render a Morning Paper JSON edition (date, location, weather, stories,
  captions, curveball, word of the day, and briefs) or a topic list into a
  single self-contained, offline-ready NYT-style broadsheet HTML front page
  with bundled local blackletter and editorial serif WOFF2 fonts. Use whenever
  creating, updating, or automating the user's daily or weekly Morning Paper.
---

# Morning Paper Broadsheet Renderer

Turn fresh news, curated topics, weather, a daily Curveball, and a Word of the Day into a reproducible, print-grade *New York Times*-style broadsheet HTML front page with **zero external font or CSS requests**.

## Bundled Resources

- `scripts/render_paper.py` — Zero-dependency Python 3 renderer (stdlib only)
- `scripts/fonts_data.py` — Pure-text base64 WOFF2 payloads for all 9 local fonts (`Chomsky`, `EB Garamond`, `Vollkorn`, `Liberation Sans Narrow`)
- `references/schema.json` — Full JSON input schema

## Steps

1. **Fetch & Stage the Renderer (if not already in the workspace)**
   Call `get_skill_resources` for `morning-paper` with `["scripts/render_paper.py", "scripts/fonts_data.py"]`, write both files into a working directory (e.g., `/tmp/morning-paper/`), and keep them in the same folder so `render_paper.py` automatically loads `fonts_data.py`.

2. **Build the Edition JSON**
   For consistent, well-balanced front pages every issue, target:
   - `title`: `"The Morning Paper"` (or the user's preferred masthead)
   - `motto`: `"All the News That's Fit to Print"` (or custom tagline)
   - `date`: ISO date `"YYYY-MM-DD"`
   - `location`: User's city/region
   - `weather`: `{ "today": "...", "tonight": "...", "tomorrow": "...", "note": "Weather map, Page B12." }`
   - `stories` (**5 main stories** for the ideal NYT layout — or 1–6+ stories, auto-balanced):
     1. `slot: "centerpiece"` — Lead story (6–8 concise paragraphs) + hero `photo`, `caption_lead`, `caption`, `credit`
     2. `slot: "right_rail"` — Breaking/feature story with punchy ALL-CAPS headline (5–6 paragraphs) + optional portrait `photo`
     3. `slot: "left_rail"` — Secondary major story with `dateline` (5–7 paragraphs)
     4. `slot: "lower_left"` — Visual story (5–6 paragraphs) + secondary `photo`, `caption`, `credit`
     5. `slot: "lower_right_top"` — Mid-page story with `dateline` (3–4 paragraphs)
   - `curveball`: 4–5 paragraphs (`headline`, `subhead`, `byline`, `body`) — automatically fills the lower-right italic feature spot when 5 main stories are supplied (or renders as a boxed digest feature when 6+ main stories are supplied).
   - `word_of_the_day`: `{ "word": "...", "pronunciation": "/.../", "part_of_speech": "...", "definition": "...", "example": "...", "etymology": "..." }`
   - `briefs`: 5–7 crisp digest items (`section`, `headline`, `summary`, `page`) for the 5-column bottom strip.

3. **Photo Rules (Zero Preview Hangs)**
   - Never inject Google Fonts or external stylesheet `<link>` tags — `render_paper.py` automatically inlines all 9 local WOFF2 fonts.
   - Pass photos as `data:image/...;base64,...` URIs, local file paths (auto-inlined by the script), or verified direct `https://...` image URLs.
   - If a story has no photo (or a URL fails to load), the template renders a neat archival crosshatched fallback box automatically (pass `--fallback-mode hide` to omit empty boxes instead).

4. **Render the Single-File HTML**
   ```bash
   python3 /tmp/morning-paper/render_paper.py edition.json -o morning_paper.html
   ```
   Optional flags:
   - `--title "Custom Masthead"` — override the blackletter masthead title
   - `--fallback-mode hide` — omit fallback boxes when photos are missing
   - `--no-inline-fonts` — produce a ~25 KB HTML file using system serif fallbacks only

5. **Deliver to the User**
   Present `morning_paper.html` as a self-contained `.html` artifact (or save to the requested location) so the user can open and read the finished front page directly.
   - **Publishing to GitHub Pages (when GitHub access is available):** Commit `edition.json` to `editions/YYYY-MM-DD.json` on `main`, or trigger the `Publish Morning Paper` workflow via `repository_dispatch` (`event_type: "publish-edition"`) or `workflow_dispatch` (`edition_json` input) so GitHub Actions deterministically renders and deploys the latest edition plus archive.
