---
name: morning-paper
description: Render a daily Morning Paper edition JSON (date, location, weather, stories, captions, curveball, word of the day, and briefs) into a single self-contained, offline-ready NYT-style broadsheet HTML front page with bundled local blackletter and editorial serif WOFF2 fonts.
---

# Morning Paper Broadsheet Renderer

Use this skill whenever generating the user's daily Morning Paper or turning a curated list of topics/stories into a classic broadsheet newspaper front page.

## Workflow

1. **Gather Edition Content**: Assemble a JSON object following `schema.json` with:
   - `title` (default: `"The Morning Paper"`), `motto`, `date` (`YYYY-MM-DD`), `location`
   - `weather` (`today`, `tonight`, `tomorrow`, optional `note`)
   - `stories` (1 to 6+ stories; ideal front page has 5–6 main stories with `headline`, `subhead`, `byline`, `dateline`, `body` paragraphs, optional `photo`, `caption`, `caption_lead`, `credit`, `continuation`, `url`)
   - `captions` (optional separate map or array if not nested inside `stories`)
   - `curveball` (daily surprising/quirky feature or tidbit)
   - `word_of_the_day` (`word`, `pronunciation`, `part_of_speech`, `definition`, `example`, optional `etymology`)
   - `briefs` (optional short digests for the 5-column bottom "Inside the Paper" strip)

2. **Photo Handling**:
   - Prefer `data:image/...;base64,...` URIs, local file paths (automatically base64-inlined by the script), or verified direct image URLs (`https://...`).
   - Do **not** pull Google Fonts or external CSS — `render_paper.py` automatically inlines local WOFF2 fonts from `fonts/` (`Chomsky`, `EB Garamond`, `Vollkorn`, `Liberation Sans Narrow`).
   - If a story has no photo (or a remote URL fails to load), the template automatically renders a clean editorial fallback frame (or omits it if `options.photo_fallback` is `"hide"`).

3. **Render the Front Page**:
   Write the JSON to a file (or pipe via stdin) and run:
   ```bash
   python3 render_paper.py edition.json -o morning_paper.html
   ```
   Useful flags:
   - `--title "The London Chronicle"` — override the blackletter masthead
   - `--fallback-mode hide` — omit empty photo boxes instead of showing editorial frames
   - `--no-inline-fonts` — produce a ~25 KB HTML file using system font fallbacks only

4. **Slot Placement Guide**:
   Stories auto-assign cleanly, or you can set `"slot"` explicitly:
   - `centerpiece`: Hero photo + large display headline + 3 balanced columns (Cols 2–5 top)
   - `right_rail`: Condensed ALL-CAPS breaking lead + optional inset portrait photo (Col 6)
   - `left_rail`: Bold upright vertical story (Col 1)
   - `lower_left`: Secondary photo + bold italic headline + 3 narrow columns (Cols 2–3 bottom)
   - `lower_right_top`: 2-column mid-page story (Cols 4–5 mid)
   - `lower_right_bottom`: Light italic feature story — automatically hosts `curveball` when 5 main stories are supplied!
   - Any additional stories overflow smoothly into the 5-column bottom digest strip alongside `briefs`, `word_of_the_day`, and the date-seeded barcode.
