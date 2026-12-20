# Morning Paper

A zero-dependency Python 3 script that turns a JSON edition file (or a simple list of topics) into a single, **100% self-contained HTML broadsheet front page** modeled after *The New York Times*.

## Features

- **Zero external font/network dependencies**: Bundles local Latin-subsetted WOFF2 fonts (`Chomsky` NYT blackletter masthead, `EB Garamond`, `Vollkorn`, and `Liberation Sans Narrow`) directly as inline `@font-face` data URIs. Previews render instantly offline with no Google Fonts hangs.
- **Authentic 6-column broadsheet layout**:
  - Top printer strip (`C M Y K` marks + edition code)
  - 3-part masthead (boxed motto ear, blackletter masthead, `THE WEATHER` block)
  - Double-ruled folio/dateline bar (volume/issue, date, location/edition)
  - Left rail, 4-column hero centerpiece with balanced 3-column body, right-rail condensed ALL-CAPS lead, lower-center secondary photo & feature stories
  - 5-column bottom digest strip with briefs, **The Curveball**, **Word of the Day**, and a deterministic SVG barcode
- **Flexible photo slots**: Accepts base64 `data:image/...` URIs, local file paths (automatically base64-inlined), or direct `https://` URLs with automatic `onerror` fallback to an archival crosshatched newsprint box (or hidden with `--fallback-mode hide`).
- **Forgiving input format**: Works with a full daily edition JSON (`date`, `location`, `weather`, `stories`, `captions`, `curveball`, `word_of_the_day`, `briefs`) **or** a plain JSON array of topics/stories.

## Quick Start

```bash
# Render the full sample edition
python3 render_paper.py examples/full_edition.json -o front_page.html

# Render a minimal topic list
python3 render_paper.py examples/minimal_topics.json -o minimal.html

# Pipe JSON directly via stdin
cat examples/full_edition.json | python3 render_paper.py - -o front_page.html
```

## CLI Options

| Flag | Description |
| --- | --- |
| `input` | Path to edition JSON file, or `-` to read from stdin |
| `-o, --output` | Output HTML path (writes to stdout if omitted) |
| `--title` | Override the blackletter masthead title |
| `--fonts-dir` | Custom directory of WOFF2 fonts (default: `./fonts`) |
| `--no-inline-fonts` | Skip WOFF2 embedding and use system serif fallbacks |
| `--fallback-mode` | `box` (default editorial placeholder) or `hide` |

## Minimal Topic List Example

You don't need every field — even a quick list of topics renders a balanced front page:

```json
{
  "title": "The Morning Paper",
  "date": "2026-12-20",
  "location": "London",
  "weather": "Crisp and bright, high 9°C, light southwest breeze.",
  "stories": [
    {
      "headline": "Cities Reclaim Quiet Streets With Nighttime Freight Rails",
      "byline": "By MARA CHEN",
      "body": ["Urban planners across Europe are reviving underused tram corridors after midnight to move parcels quietly into city centers."]
    },
    {
      "headline": "DEEP-SEA CABLES NOW LISTEN FOR QUAKES",
      "body": ["Fiber-optic lines crossing the Atlantic are doubling as a real-time seismic network."]
    }
  ],
  "word_of_the_day": {
    "word": "apricity",
    "pronunciation": "/əˈprɪs.ɪ.ti/",
    "part_of_speech": "noun",
    "definition": "The warmth of the sun in winter."
  }
}
```

## Using as a Custom Skill

This directory already includes a `SKILL.md` and `schema.json` alongside `render_paper.py` and `fonts/`, so it can be zipped or pushed to GitHub and installed directly as a custom skill for an automated 8:30 AM Morning Paper workflow.

## Font Licenses

All bundled fonts are open-source (SIL Open Font License 1.1):
- **Chomsky** (masthead blackletter)
- **EB Garamond** (display serif)
- **Vollkorn** (editorial body & bold headlines)
- **Liberation Sans Narrow** (condensed lead headlines & section kickers)
