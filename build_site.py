#!/usr/bin/env python3
"""
Morning Paper — Deterministic Static Site Builder & Edition Ingestor
====================================================================
Builds a GitHub Pages-ready static site from JSON editions in `editions/`:
  - index.html              Latest broadsheet edition at the site root
  - archive.html            Editorial archive index of all published editions
  - editions/<slug>.html    Permalink broadsheet for each edition
  - editions/<slug>.json    Source JSON for each edition
  - manifest.json           Machine-readable edition index
  - .nojekyll               Disables Jekyll processing on GitHub Pages

Also provides an `ingest` subcommand so GitHub Actions (`workflow_dispatch` or
`repository_dispatch`) can safely validate and persist an agent-supplied edition
JSON file without shell interpolation.

Zero external runtime dependencies (Python 3 standard library only).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import render_paper as rp  # noqa: E402


ISO_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})$")
FILENAME_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:$|[-_].*)")
SAFE_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,80}$")


@dataclass(frozen=True)
class EditionRecord:
    slug: str
    iso_date: str
    display_date: str
    title: str
    location: str
    edition_note: str
    lead_headline: str
    lead_subhead: str
    weather_summary: str
    story_count: int
    word_of_the_day: str
    source_path: Path
    raw_data: Any
    is_fallback: bool = False


def parse_iso_date(raw: Optional[str]) -> Optional[str]:
    """Parse a date string into strict YYYY-MM-DD, or return None if unparseable."""
    if not raw:
        return None
    text = str(raw).strip()
    if not text:
        return None
    for fmt in (
        "%Y-%m-%d",
        "%Y/%m/%d",
        "%B %d, %Y",
        "%b %d, %Y",
        "%A, %B %d, %Y",
        "%d %B %Y",
        "%m/%d/%Y",
    ):
        try:
            return dt.datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def validate_slug(slug: str) -> str:
    """Validate and return a safe filename slug (no path separators or traversal)."""
    cleaned = slug.strip().lower()
    if not cleaned or not SAFE_SLUG_RE.match(cleaned) or ".." in cleaned:
        raise ValueError(
            f"Invalid edition slug {slug!r}. Use lowercase letters, digits, and hyphens only (e.g. '2026-12-24')."
        )
    return cleaned


def validate_edition_data(data: Any) -> None:
    """Ensure edition payload is well-formed and contains renderable editorial content."""
    if isinstance(data, list):
        if not data:
            raise ValueError("Edition topic list must not be empty.")
        return
    if not isinstance(data, dict):
        raise ValueError("Edition JSON must be an object or a non-empty list of stories.")

    stories = data.get("stories") or data.get("topics") or data.get("articles") or []
    briefs = data.get("briefs") or []
    curveball = data.get("curveball")
    if not stories and not briefs and not curveball:
        raise ValueError(
            "Edition JSON must include at least one entry in 'stories', 'topics', 'articles', 'briefs', or 'curveball'."
        )
    if stories and not isinstance(stories, list):
        raise ValueError("'stories' must be a list.")


def infer_edition_date(data: Any, source_path: Path) -> Optional[str]:
    """Deterministically infer an ISO date from edition data or its filename."""
    if isinstance(data, dict):
        parsed = parse_iso_date(data.get("date"))
        if parsed:
            return parsed
    m = FILENAME_DATE_PREFIX_RE.match(source_path.stem)
    if m:
        parsed = parse_iso_date(m.group(1))
        if parsed:
            return parsed
    return None


def prepare_edition_data(data: Any, inferred_iso_date: Optional[str]) -> Any:
    """Attach an explicit date when missing so render_paper never falls back to today()."""
    if inferred_iso_date is None:
        return data
    if isinstance(data, list):
        return {"date": inferred_iso_date, "stories": data}
    if isinstance(data, dict) and not data.get("date"):
        copied = dict(data)
        copied["date"] = inferred_iso_date
        return copied
    return data


def _extract_weather_snippet(weather: Dict[str, str]) -> str:
    for key in ("today", "summary", "tomorrow"):
        val = weather.get(key)
        if val:
            return val
    return ""


def load_edition_record(source_path: Path, is_fallback: bool = False) -> EditionRecord:
    """Load, validate, and extract deterministic archive metadata from a JSON edition file."""
    raw_text = source_path.read_text(encoding="utf-8")
    data = json.loads(raw_text)
    validate_edition_data(data)

    inferred_date = infer_edition_date(data, source_path)
    if inferred_date is None:
        raise ValueError(
            f"Edition {source_path.name!r} must include a parseable 'date' field or a YYYY-MM-DD filename prefix for deterministic builds."
        )
    prepared = prepare_edition_data(data, inferred_date)
    normalized = rp.normalize_edition(prepared, base_dir=source_path.parent)

    iso_date = inferred_date
    slug_candidate = source_path.stem.lower()
    if is_fallback:
        slug_candidate = iso_date
    slug = validate_slug(slug_candidate)

    stories = normalized.get("stories") or []
    lead_story = next((s for s in stories if s.get("slot") == "centerpiece"), stories[0] if stories else None)
    lead_headline = lead_story.get("headline", "") if lead_story else ""
    lead_subhead = lead_story.get("subhead", "") if lead_story else ""
    wotd = normalized.get("word_of_the_day") or {}
    wotd_word = wotd.get("word", "") if isinstance(wotd, dict) else ""

    return EditionRecord(
        slug=slug,
        iso_date=iso_date,
        display_date=normalized["display_date"],
        title=normalized["title"],
        location=normalized["location"],
        edition_note=normalized["edition_note"],
        lead_headline=lead_headline,
        lead_subhead=lead_subhead,
        weather_summary=_extract_weather_snippet(normalized.get("weather") or {}),
        story_count=len(stories),
        word_of_the_day=wotd_word,
        source_path=source_path,
        raw_data=prepared,
        is_fallback=is_fallback,
    )


SITE_NAV_CSS = """
/* --- Morning Paper Static Site Archive Bar (print-hidden) --- */
.mp-site-nav {
  background: #f3efe6;
  border-bottom: 1px solid #d4cbb8;
  font-family: 'Liberation Sans Narrow', 'Arial Narrow', Arial, sans-serif;
  font-size: 12px;
  letter-spacing: 0.04em;
  color: #2b2925;
  padding: 7px 16px;
}
.mp-site-nav-inner {
  max-width: 1180px;
  margin: 0 auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
}
.mp-site-nav-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
.mp-site-nav a {
  color: #1a1917;
  text-decoration: none;
  border-bottom: 1px solid transparent;
  padding-bottom: 1px;
}
.mp-site-nav a:hover,
.mp-site-nav a:focus {
  border-bottom-color: #1a1917;
}
.mp-site-nav .mp-nav-brand {
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
.mp-site-nav .mp-nav-muted {
  color: #777165;
}
.mp-site-nav .mp-nav-badge {
  background: #2b2925;
  color: #faf8f4;
  padding: 1px 6px;
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
}
@media print {
  .mp-site-nav {
    display: none !important;
  }
}
"""


def inject_site_nav(
    html_doc: str,
    *,
    latest_href: str,
    archive_href: str,
    archive_count: int,
    prev_record: Optional[EditionRecord],
    prev_href: Optional[str],
    next_record: Optional[EditionRecord],
    next_href: Optional[str],
    json_href: str,
    is_latest: bool,
    is_fallback: bool,
) -> str:
    """Inject a subtle, print-hidden archive navigation strip into a rendered broadsheet."""
    left_items: List[str] = [
        f'<a class="mp-nav-brand" href="{rp.esc(latest_href)}">Latest Edition</a>'
        if not is_latest
        else '<span class="mp-nav-brand">Latest Edition</span>',
        f'<a href="{rp.esc(archive_href)}">Archive ({archive_count})</a>',
        f'<a href="{rp.esc(json_href)}">JSON</a>',
    ]
    if is_fallback:
        left_items.append('<span class="mp-nav-badge">Sample Edition</span>')

    right_items: List[str] = []
    if prev_record and prev_href:
        right_items.append(
            f'<a href="{rp.esc(prev_href)}">&larr; {rp.esc(prev_record.iso_date)}</a>'
        )
    else:
        right_items.append('<span class="mp-nav-muted">&larr; Oldest</span>')

    if next_record and next_href:
        right_items.append(
            f'<a href="{rp.esc(next_href)}">{rp.esc(next_record.iso_date)} &rarr;</a>'
        )
    else:
        right_items.append('<span class="mp-nav-muted">Newest &rarr;</span>')

    nav_html = (
        '<nav class="mp-site-nav" aria-label="Morning Paper Archive Navigation">\n'
        '  <div class="mp-site-nav-inner">\n'
        f'    <div class="mp-site-nav-group">{" &middot; ".join(left_items)}</div>\n'
        f'    <div class="mp-site-nav-group">{" &middot; ".join(right_items)}</div>\n'
        "  </div>\n"
        "</nav>\n"
    )

    out = html_doc.replace("</style>", f"{SITE_NAV_CSS}\n</style>", 1)
    out = out.replace("<body>", f"<body>\n{nav_html}", 1)
    return out


def render_archive_html(
    records: List[EditionRecord],
    *,
    fonts_dir: Path,
    inline_fonts: bool = True,
) -> str:
    """Render an editorial-styled archive index page listing all editions."""
    font_css = rp.build_font_css(fonts_dir, inline_fonts=inline_fonts)
    masthead_title = records[0].title if records else "The Morning Paper"
    issue_word = "issue" if len(records) == 1 else "issues"

    rows: List[str] = []
    for idx, rec in enumerate(records):
        badges: List[str] = []
        if idx == 0:
            badges.append('<span class="badge">Latest</span>')
        if rec.is_fallback:
            badges.append('<span class="badge badge-muted">Sample</span>')
        badge_html = " ".join(badges)

        meta_parts = [p for p in (rec.display_date, rec.edition_note) if p]
        meta_line = " &middot; ".join(rp.esc(p) for p in meta_parts)

        sub_parts: List[str] = []
        if rec.lead_subhead:
            sub_parts.append(f'<p class="entry-deck">{rp.esc(rec.lead_subhead)}</p>')
        details: List[str] = []
        if rec.weather_summary:
            details.append(f"<strong>Weather:</strong> {rp.esc(rec.weather_summary)}")
        if rec.word_of_the_day:
            details.append(f"<strong>Word of the Day:</strong> <em>{rp.esc(rec.word_of_the_day)}</em>")
        if rec.story_count:
            story_word = "story" if rec.story_count == 1 else "stories"
            details.append(f"{rec.story_count} {story_word}")
        if details:
            sub_parts.append(f'<p class="entry-meta-details">{" &middot; ".join(details)}</p>')

        html_href = f"editions/{rec.slug}.html"
        json_href = f"editions/{rec.slug}.json"
        headline = rec.lead_headline or f"{rec.title} – {rec.iso_date}"

        rows.append(
            f"""      <article class="archive-entry">
        <div class="entry-header">
          <span class="entry-date">{meta_line}</span>
          <span class="entry-badges">{badge_html}</span>
        </div>
        <h2 class="entry-headline"><a href="{rp.esc(html_href)}">{rp.esc(headline)}</a></h2>
        {"".join(sub_parts)}
        <div class="entry-links">
          <a href="{rp.esc(html_href)}">Read Broadsheet</a>
          &middot;
          <a href="{rp.esc(json_href)}">Edition JSON</a>
        </div>
      </article>"""
        )

    entries_html = "\n".join(rows) if rows else '<p class="empty-note">No editions published yet.</p>'

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{rp.esc(masthead_title)} – Archive</title>
<style>
{font_css}
* {{
  box-sizing: border-box;
}}
html, body {{
  margin: 0;
  padding: 0;
  background: #ebe6db;
  color: #141311;
  font-family: 'Vollkorn', Georgia, 'Times New Roman', serif;
  -webkit-font-smoothing: antialiased;
}}
{SITE_NAV_CSS}
.archive-shell {{
  max-width: 920px;
  margin: 24px auto 48px;
  padding: 36px 42px 44px;
  background: #faf8f4;
  border: 1px solid #d7d0c2;
  box-shadow: 0 2px 14px rgba(0, 0, 0, 0.08);
}}
.archive-header {{
  text-align: center;
  border-bottom: 3px double #1a1917;
  padding-bottom: 16px;
  margin-bottom: 24px;
}}
.archive-kicker {{
  font-family: 'Liberation Sans Narrow', 'Arial Narrow', Arial, sans-serif;
  font-size: 11px;
  letter-spacing: 0.14em;
  text-transform: uppercase;
  color: #5c574d;
  margin-bottom: 6px;
}}
.archive-masthead {{
  font-family: 'Chomsky', 'Old English Text MT', Georgia, serif;
  font-size: clamp(36px, 6vw, 56px);
  line-height: 1.05;
  margin: 0;
  font-weight: 400;
}}
.archive-masthead a {{
  color: inherit;
  text-decoration: none;
}}
.archive-sub {{
  font-family: 'EB Garamond', Georgia, serif;
  font-style: italic;
  font-size: 15px;
  color: #4f4b43;
  margin: 8px 0 0;
}}
.archive-list {{
  display: flex;
  flex-direction: column;
}}
.archive-entry {{
  padding: 18px 0;
  border-bottom: 1px solid #d7d0c2;
}}
.archive-entry:last-child {{
  border-bottom: none;
}}
.entry-header {{
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-family: 'Liberation Sans Narrow', 'Arial Narrow', Arial, sans-serif;
  font-size: 11.5px;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  color: #5a554c;
  margin-bottom: 6px;
}}
.badge {{
  display: inline-block;
  background: #1a1917;
  color: #faf8f4;
  padding: 1px 7px;
  font-size: 10px;
  letter-spacing: 0.08em;
}}
.badge-muted {{
  background: #777165;
}}
.entry-headline {{
  font-family: 'EB Garamond', Georgia, serif;
  font-size: 26px;
  line-height: 1.18;
  font-weight: 400;
  margin: 0 0 6px;
}}
.entry-headline a {{
  color: #141311;
  text-decoration: none;
}}
.entry-headline a:hover {{
  text-decoration: underline;
  text-underline-offset: 3px;
}}
.entry-deck {{
  margin: 0 0 8px;
  font-size: 15px;
  color: #3d3a34;
}}
.entry-meta-details {{
  margin: 0 0 8px;
  font-size: 13.5px;
  color: #4d483f;
  line-height: 1.45;
}}
.entry-links {{
  font-family: 'Liberation Sans Narrow', 'Arial Narrow', Arial, sans-serif;
  font-size: 12px;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}}
.entry-links a {{
  color: #141311;
  text-decoration: none;
  border-bottom: 1px solid #b8b0a0;
}}
.entry-links a:hover {{
  border-bottom-color: #141311;
}}
.archive-footer {{
  margin-top: 24px;
  padding-top: 14px;
  border-top: 1px solid #d7d0c2;
  display: flex;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  font-family: 'Liberation Sans Narrow', 'Arial Narrow', Arial, sans-serif;
  font-size: 11.5px;
  color: #6b655a;
}}
.archive-footer a {{
  color: #141311;
}}
@media (max-width: 640px) {{
  .archive-shell {{
    margin: 0;
    padding: 20px 18px 28px;
    border-left: none;
    border-right: none;
  }}
}}
</style>
</head>
<body>
<nav class="mp-site-nav" aria-label="Morning Paper Archive Navigation">
  <div class="mp-site-nav-inner">
    <div class="mp-site-nav-group">
      <a class="mp-nav-brand" href="./">Latest Edition</a>
      &middot;
      <span>Archive ({len(records)})</span>
      &middot;
      <a href="manifest.json">Manifest JSON</a>
    </div>
  </div>
</nav>
<main class="archive-shell">
  <header class="archive-header">
    <div class="archive-kicker">Complete Digital Edition Archive</div>
    <h1 class="archive-masthead"><a href="./">{rp.esc(masthead_title)}</a></h1>
    <p class="archive-sub">{len(records)} published {issue_word} &ndash; newest first</p>
  </header>
  <section class="archive-list" aria-label="Published Editions">
{entries_html}
  </section>
  <footer class="archive-footer">
    <span>Built deterministically from canonical JSON editions.</span>
    <a href="manifest.json">manifest.json</a>
  </footer>
</main>
</body>
</html>
"""


def discover_editions(
    editions_dir: Path,
    fallback_edition: Optional[Path] = None,
) -> List[EditionRecord]:
    """Discover and deterministically sort all edition JSON files (newest first)."""
    json_files: List[Path] = []
    if editions_dir.is_dir():
        json_files = sorted(
            p for p in editions_dir.iterdir() if p.is_file() and p.suffix == ".json" and not p.name.startswith(".")
        )

    records: List[EditionRecord] = []
    if json_files:
        for path in json_files:
            records.append(load_edition_record(path, is_fallback=False))
    elif fallback_edition and fallback_edition.is_file():
        records.append(load_edition_record(fallback_edition, is_fallback=True))
    else:
        raise FileNotFoundError(
            f"No edition JSON files found in {editions_dir} and no fallback edition provided."
        )

    # Sort newest first deterministically by (iso_date, slug)
    records.sort(key=lambda r: (r.iso_date, r.slug), reverse=True)

    # Guard against duplicate slugs
    seen_slugs = set()
    for rec in records:
        if rec.slug in seen_slugs:
            raise ValueError(f"Duplicate edition slug detected: {rec.slug!r}")
        seen_slugs.add(rec.slug)

    return records


def build_site(
    *,
    editions_dir: Path,
    output_dir: Path,
    fallback_edition: Optional[Path] = None,
    fonts_dir: Path = rp.DEFAULT_FONTS_DIR,
    inline_fonts: bool = True,
    fallback_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Build the complete static site into output_dir and return the manifest dict."""
    records = discover_editions(editions_dir, fallback_edition=fallback_edition)

    if output_dir.exists():
        shutil.rmtree(output_dir)
    editions_out = output_dir / "editions"
    editions_out.mkdir(parents=True, exist_ok=True)

    inline_override = False if not inline_fonts else None
    manifest_editions: List[Dict[str, Any]] = []

    for idx, rec in enumerate(records):
        newer_rec = records[idx - 1] if idx > 0 else None
        older_rec = records[idx + 1] if idx + 1 < len(records) else None

        base_html = rp.render_html(
            rec.raw_data,
            base_dir=rec.source_path.parent,
            fonts_dir=fonts_dir,
            inline_fonts_override=inline_override,
            fallback_mode_override=fallback_mode,
        )

        # Permalink page under editions/<slug>.html
        permalink_html = inject_site_nav(
            base_html,
            latest_href="../",
            archive_href="../archive.html",
            archive_count=len(records),
            prev_record=older_rec,
            prev_href=(f"{older_rec.slug}.html" if older_rec else None),
            next_record=newer_rec,
            next_href=(f"{newer_rec.slug}.html" if newer_rec else None),
            json_href=f"{rec.slug}.json",
            is_latest=(idx == 0),
            is_fallback=rec.is_fallback,
        )
        (editions_out / f"{rec.slug}.html").write_text(permalink_html, encoding="utf-8")

        # Copy canonical JSON alongside the rendered HTML
        canonical_json = json.dumps(rec.raw_data, indent=2, ensure_ascii=False) + "\n"
        (editions_out / f"{rec.slug}.json").write_text(canonical_json, encoding="utf-8")

        # Root index.html renders the latest edition directly
        if idx == 0:
            root_html = inject_site_nav(
                base_html,
                latest_href="./",
                archive_href="archive.html",
                archive_count=len(records),
                prev_record=older_rec,
                prev_href=(f"editions/{older_rec.slug}.html" if older_rec else None),
                next_record=None,
                next_href=None,
                json_href=f"editions/{rec.slug}.json",
                is_latest=True,
                is_fallback=rec.is_fallback,
            )
            (output_dir / "index.html").write_text(root_html, encoding="utf-8")

        manifest_editions.append(
            {
                "slug": rec.slug,
                "date": rec.iso_date,
                "display_date": rec.display_date,
                "title": rec.title,
                "location": rec.location,
                "edition_note": rec.edition_note,
                "lead_headline": rec.lead_headline,
                "lead_subhead": rec.lead_subhead,
                "word_of_the_day": rec.word_of_the_day,
                "story_count": rec.story_count,
                "html_path": f"editions/{rec.slug}.html",
                "json_path": f"editions/{rec.slug}.json",
                "is_sample": rec.is_fallback,
            }
        )

    archive_html = render_archive_html(
        records,
        fonts_dir=fonts_dir,
        inline_fonts=inline_fonts,
    )
    (output_dir / "archive.html").write_text(archive_html, encoding="utf-8")

    manifest: Dict[str, Any] = {
        "latest": manifest_editions[0]["slug"],
        "count": len(manifest_editions),
        "using_fallback_sample": bool(records[0].is_fallback),
        "editions": manifest_editions,
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")
    return manifest


def _parse_bool(val: Any, default: bool = True) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    text = str(val).strip().lower()
    if text in ("true", "1", "yes", "y"):
        return True
    if text in ("false", "0", "no", "n"):
        return False
    raise ValueError(f"Cannot interpret {val!r} as boolean.")


def extract_dispatch_payload(
    *,
    input_file: Optional[str] = None,
    input_env: Optional[str] = None,
    github_event_path: Optional[Path] = None,
    edition_date: Optional[str] = None,
    slug: Optional[str] = None,
    commit_edition: Optional[bool] = None,
) -> Tuple[Any, Optional[str], Optional[str], bool]:
    """
    Load an incoming edition payload from a file, environment variable, or GitHub
    repository_dispatch event file.

    Returns: (edition_data, explicit_date, explicit_slug, should_commit)
    """
    should_commit = True if commit_edition is None else commit_edition
    explicit_date = edition_date or None
    explicit_slug = slug or None

    if github_event_path is not None:
        event = json.loads(github_event_path.read_text(encoding="utf-8"))
        payload = event.get("client_payload")
        if not isinstance(payload, dict) or not payload:
            raise ValueError("GitHub repository_dispatch event has an empty or non-object client_payload.")
        if "edition" in payload:
            edition_data = payload["edition"]
            if isinstance(edition_data, str):
                edition_data = json.loads(edition_data)
        else:
            # Allow sending the edition object directly as client_payload
            edition_data = {
                k: v for k, v in payload.items() if k not in ("edition_date", "slug", "commit_edition")
            }
        explicit_date = explicit_date or payload.get("edition_date")
        explicit_slug = explicit_slug or payload.get("slug")
        if commit_edition is None and "commit_edition" in payload:
            should_commit = _parse_bool(payload.get("commit_edition"), default=True)
        return edition_data, explicit_date, explicit_slug, should_commit

    if input_env is not None:
        raw_text = os.environ.get(input_env, "").strip()
        if not raw_text:
            raise ValueError(f"Environment variable {input_env!r} is empty.")
        return json.loads(raw_text), explicit_date, explicit_slug, should_commit

    if input_file is not None:
        if input_file == "-":
            raw_text = sys.stdin.read()
        else:
            raw_text = Path(input_file).read_text(encoding="utf-8")
        return json.loads(raw_text), explicit_date, explicit_slug, should_commit

    raise ValueError("Specify one of --input-file, --input-env, or --github-event-path.")


def ingest_edition(
    edition_data: Any,
    *,
    editions_dir: Path,
    edition_date: Optional[str] = None,
    slug: Optional[str] = None,
    fonts_dir: Path = rp.DEFAULT_FONTS_DIR,
) -> Tuple[Path, str, str]:
    """
    Validate an incoming edition payload, verify it renders cleanly, and write
    canonical JSON to <editions_dir>/<slug>.json.

    Returns: (written_path, final_slug, iso_date)
    """
    validate_edition_data(edition_data)

    resolved_date: Optional[str] = None
    if edition_date:
        resolved_date = parse_iso_date(edition_date)
        if not resolved_date:
            raise ValueError(f"Invalid edition_date {edition_date!r}; expected YYYY-MM-DD.")
    elif isinstance(edition_data, dict):
        resolved_date = parse_iso_date(edition_data.get("date"))

    if not resolved_date:
        resolved_date = dt.datetime.now(dt.timezone.utc).date().isoformat()

    prepared = prepare_edition_data(edition_data, resolved_date)
    if isinstance(prepared, dict) and edition_date:
        prepared = dict(prepared)
        prepared["date"] = resolved_date

    # Verify the edition renders cleanly before writing it to disk
    rp.render_html(prepared, base_dir=editions_dir, fonts_dir=fonts_dir, inline_fonts_override=False)

    final_slug = validate_slug(slug if slug else resolved_date)
    editions_dir.mkdir(parents=True, exist_ok=True)
    out_path = editions_dir / f"{final_slug}.json"
    out_path.write_text(json.dumps(prepared, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out_path, final_slug, resolved_date


def _write_github_output(output_path: Path, values: Dict[str, str]) -> None:
    with output_path.open("a", encoding="utf-8") as fh:
        for key, val in values.items():
            fh.write(f"{key}={val}\n")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the Morning Paper static site or ingest a dispatched edition JSON."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="Render all editions and archive into a static site directory.")
    p_build.add_argument(
        "--editions-dir",
        type=Path,
        default=SCRIPT_DIR / "editions",
        help="Directory containing edition JSON files (default: ./editions).",
    )
    p_build.add_argument(
        "--output-dir",
        type=Path,
        default=SCRIPT_DIR / "_site",
        help="Output static site directory (default: ./_site).",
    )
    p_build.add_argument(
        "--fallback-edition",
        type=Path,
        default=None,
        help="Optional fallback JSON file used only when editions-dir contains no JSON files.",
    )
    p_build.add_argument(
        "--fonts-dir",
        type=Path,
        default=rp.DEFAULT_FONTS_DIR,
        help="Directory containing local WOFF2 fonts (default: ./fonts).",
    )
    p_build.add_argument(
        "--no-inline-fonts",
        action="store_true",
        help="Skip base64 font embedding and use system serif fallbacks.",
    )
    p_build.add_argument(
        "--fallback-mode",
        choices=["box", "hide"],
        default=None,
        help="Photo fallback behavior passed through to render_paper.py.",
    )

    p_ingest = sub.add_parser("ingest", help="Validate and save an edition JSON payload into editions/.")
    p_ingest.add_argument("--editions-dir", type=Path, default=SCRIPT_DIR / "editions")
    p_ingest.add_argument("--input-file", help="Path to JSON file, or '-' for stdin.")
    p_ingest.add_argument("--input-env", help="Environment variable containing raw edition JSON.")
    p_ingest.add_argument(
        "--github-event-path",
        type=Path,
        help="Path to GitHub Actions event JSON file (reads client_payload).",
    )
    p_ingest.add_argument("--edition-date", help="Optional YYYY-MM-DD date override.")
    p_ingest.add_argument("--slug", help="Optional filename slug override (defaults to edition date).")
    p_ingest.add_argument(
        "--commit-edition",
        help="Optional boolean override ('true'/'false') forwarded to GITHUB_OUTPUT.",
    )
    p_ingest.add_argument(
        "--github-output",
        type=Path,
        help="Optional path to $GITHUB_OUTPUT file to emit edition_path, edition_slug, edition_date, commit_edition.",
    )

    args = parser.parse_args(argv)

    if args.command == "build":
        manifest = build_site(
            editions_dir=args.editions_dir,
            output_dir=args.output_dir,
            fallback_edition=args.fallback_edition,
            fonts_dir=args.fonts_dir,
            inline_fonts=not args.no_inline_fonts,
            fallback_mode=args.fallback_mode,
        )
        print(
            f"Built {manifest['count']} edition(s) into {args.output_dir} "
            f"(latest: {manifest['latest']})."
        )
        return 0

    if args.command == "ingest":
        commit_override = None
        if args.commit_edition is not None and str(args.commit_edition).strip() != "":
            commit_override = _parse_bool(args.commit_edition)

        edition_data, explicit_date, explicit_slug, should_commit = extract_dispatch_payload(
            input_file=args.input_file,
            input_env=args.input_env,
            github_event_path=args.github_event_path,
            edition_date=args.edition_date,
            slug=args.slug,
            commit_edition=commit_override,
        )
        written_path, final_slug, iso_date = ingest_edition(
            edition_data,
            editions_dir=args.editions_dir,
            edition_date=explicit_date,
            slug=explicit_slug,
        )
        rel_path = os.path.relpath(written_path, Path.cwd())
        if args.github_output:
            _write_github_output(
                args.github_output,
                {
                    "edition_path": rel_path,
                    "edition_slug": final_slug,
                    "edition_date": iso_date,
                    "commit_edition": "true" if should_commit else "false",
                },
            )
        print(f"Ingested edition {final_slug} ({iso_date}) -> {rel_path}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
