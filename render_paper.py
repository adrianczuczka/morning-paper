#!/usr/bin/env python3
"""
Morning Paper — Broadsheet Newspaper Front Page Generator
=========================================================
Converts a JSON edition file (or a simple list of topics) into a single,
100% self-contained HTML front page modeled after The New York Times broadsheet.

Zero external runtime dependencies (Python 3 standard library only).
All fonts (Chomsky blackletter, EB Garamond, Vollkorn, Liberation Sans Narrow)
are inlined as local WOFF2 data URIs so the output renders offline and never hangs.

Usage:
    python3 render_paper.py edition.json -o front_page.html
    cat edition.json | python3 render_paper.py - -o front_page.html
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import hashlib
import html
import json
import mimetypes
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_FONTS_DIR = SCRIPT_DIR / "fonts"

FONT_SPECS = [
    ("Chomsky", 400, "normal", "Chomsky.woff2"),
    ("EB Garamond", 400, "normal", "EBGaramond-Regular.woff2"),
    ("EB Garamond", 400, "italic", "EBGaramond-Italic.woff2"),
    ("Vollkorn", 400, "normal", "Vollkorn-Regular.woff2"),
    ("Vollkorn", 400, "italic", "Vollkorn-Italic.woff2"),
    ("Vollkorn", 700, "normal", "Vollkorn-Bold.woff2"),
    ("Vollkorn", 700, "italic", "Vollkorn-BoldItalic.woff2"),
    ("Liberation Sans Narrow", 400, "normal", "LiberationSansNarrow-Regular.woff2"),
    ("Liberation Sans Narrow", 700, "normal", "LiberationSansNarrow-Bold.woff2"),
]


def esc(value: Any) -> str:
    """HTML-escape any value safely."""
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def to_roman(num: int) -> str:
    """Convert a positive integer to Roman numerals."""
    if num <= 0:
        return "I"
    vals = [
        (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"),
        (100, "C"), (90, "XC"), (50, "L"), (40, "XL"),
        (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
    ]
    out = []
    for v, sym in vals:
        while num >= v:
            out.append(sym)
            num -= v
    return "".join(out)


def parse_date_info(raw_date: Optional[str]) -> Tuple[str, str, int, int]:
    """
    Parse date string into:
      (display_date_upper, iso_date, year, day_of_year)
    Accepts ISO dates ('2026-12-20') or pre-formatted dates ('Sunday, December 20, 2026').
    """
    today = dt.date.today()
    if not raw_date:
        d = today
        return (d.strftime("%A, %B %-d, %Y").upper(), d.isoformat(), d.year, d.timetuple().tm_yday)

    text = str(raw_date).strip()
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%B %d, %Y", "%b %d, %Y", "%A, %B %d, %Y", "%d %B %Y", "%m/%d/%Y"):
        try:
            d = dt.datetime.strptime(text, fmt).date()
            return (d.strftime("%A, %B %-d, %Y").upper(), d.isoformat(), d.year, d.timetuple().tm_yday)
        except ValueError:
            continue

    # Fallback: use raw string as display date, extract year if present
    m = re.search(r"\b(19|20)\d{2}\b", text)
    year = int(m.group(0)) if m else today.year
    return (text.upper(), today.isoformat(), year, today.timetuple().tm_yday)


def _load_embedded_fonts() -> Dict[str, str]:
    """Load pure-text base64 WOFF2 payloads from sibling fonts_data.py if available."""
    fonts_data_path = SCRIPT_DIR / "fonts_data.py"
    if not fonts_data_path.is_file():
        return {}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_morning_paper_fonts_data", str(fonts_data_path))
        if spec and spec.loader:
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            data = getattr(mod, "EMBEDDED_FONTS", None)
            if isinstance(data, dict):
                return data
    except Exception:
        return {}
    return {}


def build_font_css(fonts_dir: Path, inline_fonts: bool = True) -> str:
    """Generate @font-face declarations with inline base64 WOFF2 data URIs."""
    if not inline_fonts:
        return ""
    embedded: Optional[Dict[str, str]] = None
    rules: List[str] = []
    for family, weight, style, filename in FONT_SPECS:
        b64: Optional[str] = None
        fpath = fonts_dir / filename
        if fpath.is_file():
            b64 = base64.b64encode(fpath.read_bytes()).decode("ascii")
        else:
            if embedded is None:
                embedded = _load_embedded_fonts()
            b64 = embedded.get(filename)
        if not b64:
            continue
        rules.append(
            f"@font-face {{\n"
            f"  font-family: '{family}';\n"
            f"  font-style: {style};\n"
            f"  font-weight: {weight};\n"
            f"  font-display: block;\n"
            f"  src: url('data:font/woff2;base64,{b64}') format('woff2');\n"
            f"}}"
        )
    return "\n".join(rules)


def resolve_image_src(src: Optional[str], base_dir: Optional[Path] = None) -> Optional[str]:
    """
    Resolve an image source:
      - data:image/... URI -> returned as-is
      - http:// or https:// URL -> returned as-is
      - local file path -> read & base64-inlined as data URI
    """
    if not src:
        return None
    s = str(src).strip()
    if not s:
        return None
    if s.startswith("data:image/"):
        return s
    if re.match(r"^https?://", s, re.IGNORECASE):
        return s

    candidate = Path(s)
    if not candidate.is_absolute() and base_dir is not None:
        candidate = (base_dir / s).resolve()
    if candidate.is_file():
        mime, _ = mimetypes.guess_type(str(candidate))
        if not mime:
            mime = "image/jpeg"
        b64 = base64.b64encode(candidate.read_bytes()).decode("ascii")
        return f"data:{mime};base64,{b64}"
    return None


def split_paragraphs(body: Any) -> List[str]:
    """Normalize story body into a clean list of non-empty paragraphs."""
    if body is None:
        return []
    if isinstance(body, list):
        out = []
        for item in body:
            if item is not None:
                s = str(item).strip()
                if s:
                    out.append(s)
        return out
    text = str(body).strip()
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(parts) == 1 and "\n" in parts[0]:
        parts = [p.strip() for p in parts[0].split("\n") if p.strip()]
    return parts


def balance_paragraphs(paragraphs: List[str], num_cols: int, col_biases: Optional[List[int]] = None) -> List[List[str]]:
    """
    Distribute paragraphs sequentially across `num_cols` newspaper columns so the
    visual heights stay balanced. `col_biases` adds virtual character weight to
    columns that already have a byline or subhead at the top.
    """
    if num_cols <= 1:
        return [paragraphs]
    if not paragraphs:
        return [[] for _ in range(num_cols)]

    biases = col_biases if col_biases and len(col_biases) == num_cols else [0] * num_cols

    # If fewer paragraphs than columns, split longer paragraphs by sentence to fill columns cleanly
    working = list(paragraphs)
    while len(working) < num_cols:
        longest_idx = max(range(len(working)), key=lambda i: len(working[i]))
        text = working[longest_idx]
        sentences = re.split(r"(?<=[.!?])\s+", text)
        if len(sentences) < 2:
            break
        mid = len(sentences) // 2
        left_s = " ".join(sentences[:mid]).strip()
        right_s = " ".join(sentences[mid:]).strip()
        if not left_s or not right_s:
            break
        working[longest_idx : longest_idx + 1] = [left_s, right_s]

    n = len(working)
    if n <= num_cols:
        cols: List[List[str]] = [[p] for p in working]
        while len(cols) < num_cols:
            cols.append([])
        return cols

    weights = [len(p) + 45 for p in working]  # +45 accounts for paragraph indent/spacing

    # Exact optimal partition minimizing max(col_height) for small num_cols (2 or 3)
    best_max = float("inf")
    best_split: Optional[Tuple[int, ...]] = None

    if num_cols == 2:
        for i in range(1, n):
            h0 = biases[0] + sum(weights[:i])
            h1 = biases[1] + sum(weights[i:])
            m = max(h0, h1)
            if m < best_max:
                best_max = m
                best_split = (i,)
        i = best_split[0] if best_split else n // 2
        return [working[:i], working[i:]]

    if num_cols == 3:
        for i in range(1, n - 1):
            h0 = biases[0] + sum(weights[:i])
            for j in range(i + 1, n):
                h1 = biases[1] + sum(weights[i:j])
                h2 = biases[2] + sum(weights[j:])
                m = max(h0, h1, h2)
                if m < best_max:
                    best_max = m
                    best_split = (i, j)
        i, j = best_split if best_split else (n // 3, (2 * n) // 3)
        return [working[:i], working[i:j], working[j:]]

    # General greedy fallback
    target = (sum(weights) + sum(biases)) / num_cols
    cols = [[] for _ in range(num_cols)]
    cur = 0
    cur_h = biases[0]
    for idx, p in enumerate(working):
        rem_cols = num_cols - 1 - cur
        rem_items = n - idx
        if cur < num_cols - 1 and cols[cur] and (cur_h + weights[idx] * 0.6 > target or rem_items <= rem_cols):
            cur += 1
            cur_h = biases[cur]
        cols[cur].append(p)
        cur_h += weights[idx]
    return cols


def normalize_story(raw: Any, index: int, captions_data: Any, base_dir: Optional[Path]) -> Dict[str, Any]:
    """Normalize a story entry (supports rich story dicts or simple strings)."""
    if isinstance(raw, str):
        raw = {"headline": raw, "body": ""}
    elif not isinstance(raw, dict):
        raw = {"headline": str(raw), "body": ""}

    headline = raw.get("headline") or raw.get("title") or f"Story {index + 1}"
    subhead = raw.get("subhead") or raw.get("deck") or raw.get("subtitle") or ""
    tertiary_deck = raw.get("tertiary_deck") or raw.get("deck2") or ""
    kicker = raw.get("kicker") or raw.get("section") or raw.get("category") or ""
    byline = raw.get("byline") or raw.get("author") or ""
    dateline = raw.get("dateline") or ""
    body_raw = raw.get("body")
    if body_raw is None:
        body_raw = raw.get("content") or raw.get("summary") or raw.get("text") or ""
    paragraphs = split_paragraphs(body_raw)

    # Photo & caption normalization
    photo_field = raw.get("photo") or raw.get("image") or raw.get("image_url")
    photo_src = None
    caption = raw.get("caption") or raw.get("photo_caption") or ""
    caption_lead = raw.get("caption_lead") or ""
    credit = raw.get("credit") or raw.get("photo_credit") or ""
    alt = raw.get("alt") or headline

    if isinstance(photo_field, dict):
        photo_src = resolve_image_src(
            photo_field.get("src") or photo_field.get("url") or photo_field.get("data") or photo_field.get("path"),
            base_dir,
        )
        caption = caption or photo_field.get("caption") or ""
        caption_lead = caption_lead or photo_field.get("caption_lead") or photo_field.get("lead") or ""
        credit = credit or photo_field.get("credit") or ""
        alt = photo_field.get("alt") or alt
    elif isinstance(photo_field, str):
        photo_src = resolve_image_src(photo_field, base_dir)

    # Merge top-level captions field if provided
    story_id = raw.get("id")
    slot = raw.get("slot") or ""
    if not caption and captions_data:
        matched = None
        if isinstance(captions_data, list) and index < len(captions_data):
            matched = captions_data[index]
        elif isinstance(captions_data, dict):
            for key in (story_id, slot, str(index), headline):
                if key and key in captions_data:
                    matched = captions_data[key]
                    break
        if isinstance(matched, dict):
            caption = matched.get("caption") or matched.get("text") or ""
            caption_lead = caption_lead or matched.get("lead") or matched.get("caption_lead") or ""
            credit = credit or matched.get("credit") or ""
        elif isinstance(matched, str):
            caption = matched

    continuation = raw.get("continuation") or raw.get("continued_on") or ""
    page = raw.get("page") or ""
    url = raw.get("url") or raw.get("link") or ""

    return {
        "id": story_id or f"story-{index + 1}",
        "slot": slot.lower().strip() if isinstance(slot, str) else "",
        "headline": str(headline).strip(),
        "subhead": str(subhead).strip(),
        "tertiary_deck": str(tertiary_deck).strip(),
        "kicker": str(kicker).strip(),
        "byline": str(byline).strip(),
        "dateline": str(dateline).strip(),
        "paragraphs": paragraphs,
        "photo_src": photo_src,
        "caption": str(caption).strip(),
        "caption_lead": str(caption_lead).strip(),
        "credit": str(credit).strip(),
        "alt": str(alt).strip(),
        "continuation": str(continuation).strip(),
        "page": str(page).strip(),
        "url": str(url).strip(),
    }


def normalize_edition(data: Any, base_dir: Optional[Path] = None) -> Dict[str, Any]:
    """
    Normalize input JSON into a unified edition dict.
    Supports:
      - Full edition dict with date, location, weather, stories, captions, curveball, word_of_the_day, briefs
      - Shorthand list of topics/stories directly as a JSON array
    """
    if isinstance(data, list):
        data = {"stories": data}
    elif not isinstance(data, dict):
        raise ValueError("Input JSON must be an object or a list of stories/topics.")

    title = str(data.get("title") or data.get("masthead") or "The Morning Paper").strip()
    motto = str(data.get("motto") or "All the News That's Fit to Print").strip()
    display_date, iso_date, year, doy = parse_date_info(data.get("date"))
    location = str(data.get("location") or "").strip()

    # Volume & issue number
    volume = data.get("volume")
    if not volume:
        vol_num = max(1, year - 2025)
        issue_num = (year - 2025) * 365 + doy
        volume = f"VOL. {to_roman(vol_num)} .... No. {issue_num:,}"
    else:
        volume = str(volume).strip()

    edition_note = str(data.get("edition_note") or data.get("edition") or (f"{location} Edition" if location else "Morning Edition")).strip()
    price = str(data.get("price") or "8:30 A.M.").strip()
    copyright_text = str(data.get("copyright") or f"© {year} {title}").strip()

    # Registration code (like MORN,2026-12-20,A,001,Bs-4C,E1)
    title_no_the = re.sub(r"^\s*THE\s+", "", title.upper())
    prefix = "".join(ch for ch in title_no_the if ch.isalpha())[:4] or "NEWS"
    reg_code = str(data.get("registration_code") or f"{prefix},{iso_date},A,001,Bs-4C,E1")

    # Weather normalization
    weather_raw = data.get("weather")
    weather: Dict[str, str] = {}
    if isinstance(weather_raw, str):
        weather = {"summary": weather_raw.strip()}
    elif isinstance(weather_raw, dict):
        weather = {k: str(v).strip() for k, v in weather_raw.items() if v is not None and str(v).strip()}
    if location and "location" not in weather:
        weather["location"] = location

    # Captions field
    captions_data = data.get("captions")

    # Stories / topics list
    raw_stories = data.get("stories") or data.get("topics") or data.get("articles") or []
    stories = [normalize_story(s, idx, captions_data, base_dir) for idx, s in enumerate(raw_stories)]

    # Curveball normalization
    curveball_raw = data.get("curveball")
    curveball: Optional[Dict[str, Any]] = None
    if isinstance(curveball_raw, str) and curveball_raw.strip():
        curveball = {
            "headline": "Today's Curveball",
            "subhead": "",
            "kicker": "THE CURVEBALL",
            "byline": "",
            "dateline": "",
            "paragraphs": split_paragraphs(curveball_raw),
            "photo_src": None,
            "caption": "",
            "caption_lead": "",
            "credit": "",
            "alt": "The Curveball",
            "continuation": "",
            "url": "",
        }
    elif isinstance(curveball_raw, dict):
        cb = normalize_story(curveball_raw, 999, None, base_dir)
        cb["kicker"] = cb["kicker"] or "THE CURVEBALL"
        curveball = cb

    # Word of the Day normalization
    wotd_raw = data.get("word_of_the_day") or data.get("wordOfTheDay") or data.get("wotd")
    wotd: Optional[Dict[str, str]] = None
    if isinstance(wotd_raw, str) and wotd_raw.strip():
        wotd = {"word": wotd_raw.strip(), "definition": ""}
    elif isinstance(wotd_raw, dict):
        word = str(wotd_raw.get("word") or wotd_raw.get("term") or "").strip()
        if word:
            wotd = {
                "word": word,
                "pronunciation": str(wotd_raw.get("pronunciation") or wotd_raw.get("phonetic") or "").strip(),
                "part_of_speech": str(wotd_raw.get("part_of_speech") or wotd_raw.get("pos") or "").strip(),
                "definition": str(wotd_raw.get("definition") or wotd_raw.get("meaning") or "").strip(),
                "example": str(wotd_raw.get("example") or wotd_raw.get("usage") or "").strip(),
                "etymology": str(wotd_raw.get("etymology") or wotd_raw.get("origin") or "").strip(),
            }

    # Briefs / Inside the Paper digest items
    briefs_raw = data.get("briefs") or data.get("index") or data.get("inside") or []
    briefs: List[Dict[str, Any]] = []
    for idx, b in enumerate(briefs_raw):
        if isinstance(b, str):
            briefs.append({"section": "BRIEFING", "headline": b, "summary": "", "page": "", "photo_src": None, "url": ""})
        elif isinstance(b, dict):
            photo_f = b.get("photo") or b.get("image")
            psrc = resolve_image_src(photo_f.get("src") if isinstance(photo_f, dict) else photo_f, base_dir)
            briefs.append({
                "section": str(b.get("section") or b.get("kicker") or "BRIEFING").strip().upper(),
                "headline": str(b.get("headline") or b.get("title") or "").strip(),
                "summary": str(b.get("summary") or b.get("body") or b.get("text") or "").strip(),
                "page": str(b.get("page") or "").strip().upper(),
                "photo_src": psrc,
                "url": str(b.get("url") or b.get("link") or "").strip(),
            })

    options_raw = data.get("options") if isinstance(data.get("options"), dict) else {}
    options = {
        "show_cmyk_bar": bool(options_raw.get("show_cmyk_bar", True)),
        "show_barcode": bool(options_raw.get("show_barcode", True)),
        "photo_fallback": str(options_raw.get("photo_fallback", "box")).lower(),
        "inline_fonts": bool(options_raw.get("inline_fonts", True)),
    }

    return {
        "title": title,
        "motto": motto,
        "display_date": display_date,
        "iso_date": iso_date,
        "year": year,
        "location": location,
        "volume": volume,
        "edition_note": edition_note,
        "price": price,
        "copyright": copyright_text,
        "registration_code": reg_code,
        "weather": weather,
        "stories": stories,
        "curveball": curveball,
        "word_of_the_day": wotd,
        "briefs": briefs,
        "options": options,
    }


def assign_slots(
    stories: List[Dict[str, Any]],
    curveball: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, Optional[Dict[str, Any]]], List[Dict[str, Any]], bool]:
    """
    Assign stories to the classic 6-slot NYT broadsheet grid:
      - centerpiece        (Cols 2-5 top: Hero photo + display headline + 3-col text)
      - right_rail         (Col 6 full height: ALL-CAPS condensed breaking lead + optional inset photo)
      - left_rail          (Col 1 full height: Upright bold lead story)
      - lower_left         (Cols 2-3 lower: Secondary photo + bold italic headline + 3-col text)
      - lower_right_top    (Cols 4-5 mid: 2-column story)
      - lower_right_bottom (Cols 4-5 bottom: Italic feature story — often Curveball!)

    Returns (slots_dict, overflow_stories, curveball_placed_in_main).
    """
    slot_names = [
        "centerpiece",
        "right_rail",
        "left_rail",
        "lower_left",
        "lower_right_top",
        "lower_right_bottom",
    ]
    slots: Dict[str, Optional[Dict[str, Any]]] = {k: None for k in slot_names}
    unassigned: List[Dict[str, Any]] = []

    # 1. Honor explicit slot hints first
    for s in stories:
        hint = s.get("slot", "")
        if hint in slots and slots[hint] is None:
            slots[hint] = s
        else:
            unassigned.append(s)

    # 2. Smartly pick centerpiece if still empty: prefer first story with a photo, else first story
    if slots["centerpiece"] is None and unassigned:
        photo_idx = next((i for i, s in enumerate(unassigned) if s.get("photo_src")), 0)
        slots["centerpiece"] = unassigned.pop(photo_idx)

    # 3. Fill remaining main slots in visual priority order
    fill_order = ["right_rail", "left_rail", "lower_left", "lower_right_top", "lower_right_bottom"]
    for name in fill_order:
        if slots[name] is None and unassigned:
            if name == "lower_left":
                # Prefer a story with a photo for the secondary photo slot
                p_idx = next((i for i, s in enumerate(unassigned) if s.get("photo_src")), 0)
                slots[name] = unassigned.pop(p_idx)
            else:
                slots[name] = unassigned.pop(0)

    # 4. Place Curveball in lower_right_bottom if open AND it has substantial copy (> 160 chars)
    curveball_in_main = False
    if curveball is not None:
        cb_chars = sum(len(p) for p in curveball.get("paragraphs", []))
        if slots["lower_right_bottom"] is None and cb_chars >= 140:
            slots["lower_right_bottom"] = curveball
            curveball_in_main = True

    return slots, unassigned, curveball_in_main


def render_headline_text(headline: str, url: str = "") -> str:
    text = esc(headline)
    if url:
        return f'<a class="headline-link" href="{esc(url)}" target="_blank" rel="noopener noreferrer">{text}</a>'
    return text


def render_paragraphs_html(
    paragraphs: List[str],
    dateline: str = "",
    is_first_col: bool = True,
    continuation: str = "",
    url: str = "",
    is_last_col: bool = True,
) -> str:
    """Render paragraphs with NYT small-caps dateline on para 1 and optional continuation footer."""
    parts: List[str] = []
    for idx, p in enumerate(paragraphs):
        cls = "story-p first-p" if (is_first_col and idx == 0) else "story-p"
        if is_first_col and idx == 0 and dateline:
            parts.append(
                f'<p class="{cls}"><span class="dateline">{esc(dateline.upper())}</span> &mdash; {esc(p)}</p>'
            )
        else:
            parts.append(f'<p class="{cls}">{esc(p)}</p>')

    if is_last_col and continuation:
        if url:
            parts.append(
                f'<p class="continuation"><a href="{esc(url)}" target="_blank" rel="noopener noreferrer">{esc(continuation)}</a></p>'
            )
        else:
            parts.append(f'<p class="continuation">{esc(continuation)}</p>')
    return "\n".join(parts)


def render_photo_figure(
    story: Dict[str, Any],
    aspect_class: str,
    fallback_mode: str = "box",
    require_slot: bool = True,
    placeholder_label: str = "PHOTOGRAPH",
) -> str:
    """
    Render a flexible photo figure supporting:
      - Base64 data URIs / local files / direct URLs
      - Graceful `onerror` degradation to the archival fallback box
      - Neat editorial fallback box when no photo is supplied (if require_slot and fallback_mode == 'box')
    """
    src = story.get("photo_src")
    caption = story.get("caption", "")
    caption_lead = story.get("caption_lead", "")
    credit = story.get("credit", "")
    alt = story.get("alt") or story.get("headline", "")
    kicker = story.get("kicker") or placeholder_label

    if not src and (not require_slot or fallback_mode == "hide"):
        return ""

    # Archival engraving-style fallback box
    fallback_inner = (
        f'<div class="photo-fallback {aspect_class}" role="img" aria-label="{esc(alt)}">'
        f'  <div class="photo-fallback-inner">'
        f'    <div class="photo-fallback-ornament">&#10022;</div>'
        f'    <div class="photo-fallback-kicker">{esc(kicker.upper())}</div>'
        f'    <div class="photo-fallback-title">{esc(story.get("headline", ""))}</div>'
        f'  </div>'
        f'</div>'
    )

    if src:
        media_html = (
            f'<div class="photo-frame {aspect_class}">'
            f'  <img src="{esc(src)}" alt="{esc(alt)}" loading="eager" '
            f'       onerror="this.style.display=\'none\';this.nextElementSibling.style.display=\'flex\';" />'
            f'  <div class="photo-fallback photo-fallback-hidden {aspect_class}" role="img" aria-label="{esc(alt)}">'
            f'    <div class="photo-fallback-inner">'
            f'      <div class="photo-fallback-ornament">&#10022;</div>'
            f'      <div class="photo-fallback-kicker">{esc(kicker.upper())}</div>'
            f'      <div class="photo-fallback-title">{esc(story.get("headline", ""))}</div>'
            f'    </div>'
            f'  </div>'
            f'</div>'
        )
    else:
        media_html = fallback_inner

    credit_html = f'<div class="photo-credit">{esc(credit.upper())}</div>' if credit else ""
    caption_html = ""
    if caption or caption_lead:
        lead_span = f'<span class="caption-lead">{esc(caption_lead.upper())}</span> ' if caption_lead else ""
        caption_html = f'<figcaption class="photo-caption">{lead_span}{esc(caption)}</figcaption>'

    return f'<figure class="photo-block {aspect_class}-wrap">\n{media_html}\n{credit_html}\n{caption_html}\n</figure>'


def render_weather_html(weather: Dict[str, str]) -> str:
    """Render the right-ear THE WEATHER block."""
    if not weather:
        return (
            '<div class="weather-box">'
            '  <div class="weather-title">THE WEATHER</div>'
            '  <div class="weather-copy">Fair and mild with light breezes throughout the day.</div>'
            '</div>'
        )

    parts: List[str] = []
    if weather.get("today"):
        parts.append(f'<strong>Today,</strong> {esc(weather["today"])}')
    if weather.get("tonight"):
        parts.append(f'<strong>Tonight,</strong> {esc(weather["tonight"])}')
    if weather.get("tomorrow"):
        parts.append(f'<strong>Tomorrow,</strong> {esc(weather["tomorrow"])}')
    if not parts and weather.get("summary"):
        summary = esc(weather["summary"])
        hl = []
        if weather.get("high"):
            hl.append(f'High {esc(weather["high"])}')
        if weather.get("low"):
            hl.append(f'Low {esc(weather["low"])}')
        if hl:
            summary = f"{summary} ({', '.join(hl)})."
        parts.append(summary)
    if weather.get("note"):
        parts.append(esc(weather["note"]))

    loc_line = ""
    if weather.get("location") and weather.get("location").lower() not in " ".join(parts).lower():
        loc_line = f'<div class="weather-loc">{esc(weather["location"].upper())}</div>'

    return (
        '<div class="weather-box">'
        '  <div class="weather-title">THE WEATHER</div>'
        f'  {loc_line}'
        f'  <div class="weather-copy">{" ".join(parts)}</div>'
        '</div>'
    )


def render_barcode_svg(seed_text: str) -> str:
    """Generate a crisp, authentic bottom-right newspaper UPC/EAN-style SVG barcode."""
    digest = hashlib.sha256(seed_text.encode("utf-8")).hexdigest()
    digits = [int(ch, 16) % 10 for ch in digest[:10]]
    code_str = f"0  {''.join(str(d) for d in digits[:6])}  {digits[6]}"

    bars: List[str] = []
    x = 8
    # Left guard bars
    bars.append(f'<rect x="{x}" y="2" width="1.6" height="32" fill="#121212"/>')
    x += 3.2
    bars.append(f'<rect x="{x}" y="2" width="1.6" height="32" fill="#121212"/>')
    x += 3.5

    # Data bars derived deterministically from digest
    bits = bin(int(digest[:16], 16))[2:].zfill(64)
    for i, bit in enumerate(bits[:44]):
        w = 1.4 if bit == "1" else 0.9
        if i % 2 == 0:
            h = 26
            bars.append(f'<rect x="{x:.1f}" y="2" width="{w:.1f}" height="{h}" fill="#121212"/>')
        x += w + (1.2 if bit == "1" else 0.9)
        if i == 21:
            # Center guard bars
            bars.append(f'<rect x="{x:.1f}" y="2" width="1.3" height="32" fill="#121212"/>')
            x += 2.8
            bars.append(f'<rect x="{x:.1f}" y="2" width="1.3" height="32" fill="#121212"/>')
            x += 3.0

    # Right guard bars
    bars.append(f'<rect x="{x:.1f}" y="2" width="1.6" height="32" fill="#121212"/>')
    x += 3.2
    bars.append(f'<rect x="{x:.1f}" y="2" width="1.6" height="32" fill="#121212"/>')
    total_w = int(x + 10)

    return (
        f'<div class="barcode-wrap" aria-label="Newspaper barcode">'
        f'  <svg viewBox="0 0 {total_w} 46" width="132" height="42" xmlns="http://www.w3.org/2000/svg">'
        f'    {"".join(bars)}'
        f'    <text x="{total_w / 2:.1f}" y="44" text-anchor="middle" font-family="monospace" font-size="8.5" fill="#121212" letter-spacing="1.2">{esc(code_str)}</text>'
        f'  </svg>'
        f'</div>'
    )


def render_left_rail(story: Optional[Dict[str, Any]], fallback_mode: str) -> str:
    if not story:
        return ""
    kicker_html = f'<div class="story-kicker">{esc(story["kicker"].upper())}</div>' if story.get("kicker") else ""
    subhead_html = (
        f'<hr class="short-rule" /><div class="left-rail-subhead">{esc(story["subhead"])}</div>'
        if story.get("subhead")
        else ""
    )
    byline_html = (
        f'<hr class="tiny-rule" /><div class="byline byline-italic">{esc(story["byline"])}</div>'
        if story.get("byline")
        else '<hr class="tiny-rule" />'
    )
    photo_html = render_photo_figure(story, "aspect-rail", fallback_mode, require_slot=False)
    body_html = render_paragraphs_html(
        story["paragraphs"],
        dateline=story["dateline"],
        is_first_col=True,
        continuation=story["continuation"],
        url=story["url"],
        is_last_col=True,
    )
    return (
        f'<article class="story left-rail-story">'
        f'  {kicker_html}'
        f'  <h2 class="headline-left-rail">{render_headline_text(story["headline"], story["url"])}</h2>'
        f'  {subhead_html}'
        f'  {byline_html}'
        f'  {photo_html}'
        f'  <div class="story-body">{body_html}</div>'
        f'</article>'
    )


def render_right_rail(story: Optional[Dict[str, Any]], fallback_mode: str) -> str:
    if not story:
        return ""
    subhead_html = (
        f'<hr class="short-rule" /><div class="right-rail-deck-caps">{esc(story["subhead"].upper())}</div>'
        if story.get("subhead")
        else ""
    )
    deck2_html = (
        f'<hr class="short-rule" /><div class="right-rail-deck-serif">{esc(story["tertiary_deck"])}</div>'
        if story.get("tertiary_deck")
        else ""
    )
    byline_html = (
        f'<hr class="tiny-rule" /><div class="byline byline-italic">{esc(story["byline"])}</div>'
        if story.get("byline")
        else '<hr class="tiny-rule" />'
    )
    # Inset portrait photo goes near bottom of right rail, just like the NYT reference
    inset_photo_html = render_photo_figure(story, "aspect-portrait", fallback_mode, require_slot=False)
    body_html = render_paragraphs_html(
        story["paragraphs"],
        dateline=story["dateline"],
        is_first_col=True,
        continuation=story["continuation"],
        url=story["url"],
        is_last_col=True,
    )
    return (
        f'<article class="story right-rail-story">'
        f'  <h2 class="headline-right-rail">{render_headline_text(story["headline"].upper(), story["url"])}</h2>'
        f'  {subhead_html}'
        f'  {deck2_html}'
        f'  {byline_html}'
        f'  <div class="story-body">{body_html}</div>'
        f'  {inset_photo_html}'
        f'</article>'
    )


def render_centerpiece(story: Optional[Dict[str, Any]], fallback_mode: str) -> str:
    if not story:
        return ""
    hero_photo = render_photo_figure(
        story,
        "aspect-hero",
        fallback_mode,
        require_slot=True,
        placeholder_label=story.get("kicker") or "FRONT PAGE FEATURE",
    )

    # Distribute paragraphs cleanly across 3 balanced columns
    byline_bias = 110 if story.get("byline") else 0
    subhead_bias = 175 if story.get("subhead") else 0
    cols = balance_paragraphs(story["paragraphs"], 3, [byline_bias, subhead_bias, 0])

    byline_block = (
        f'<div class="byline byline-italic byline-center-lead">{esc(story["byline"])}</div><hr class="tiny-rule" />'
        if story.get("byline")
        else ""
    )
    subhead_block = (
        f'<div class="center-col-subhead">{esc(story["subhead"])}</div><hr class="short-rule" />'
        if story.get("subhead")
        else ""
    )

    col_htmls = []
    for idx in range(3):
        header = byline_block if idx == 0 else (subhead_block if idx == 1 else "")
        body = render_paragraphs_html(
            cols[idx],
            dateline=story["dateline"] if idx == 0 else "",
            is_first_col=(idx == 0),
            continuation=story["continuation"] if idx == 2 else "",
            url=story["url"],
            is_last_col=(idx == 2),
        )
        col_htmls.append(f'<div class="subcol">{header}{body}</div>')

    return (
        f'<article class="story centerpiece-story">'
        f'  {hero_photo}'
        f'  <h1 class="headline-centerpiece">{render_headline_text(story["headline"], story["url"])}</h1>'
        f'  <div class="subcols subcols-3">{"".join(col_htmls)}</div>'
        f'</article>'
    )


def render_lower_center(
    lower_left: Optional[Dict[str, Any]],
    lower_right_top: Optional[Dict[str, Any]],
    lower_right_bottom: Optional[Dict[str, Any]],
    fallback_mode: str,
) -> str:
    """
    Render the authentic NYT lower-center package (Cols 2-5 below centerpiece):
      - Upper tier: Left photo (for lower_left) | Right 2-column story (lower_right_top)
      - Lower tier: Left 3-col italic-headline story (lower_left) | Right 3-col light-italic feature (lower_right_bottom)
    Adapts cleanly when fewer stories are present.
    """
    if not any([lower_left, lower_right_top, lower_right_bottom]):
        return ""

    sections: List[str] = []

    # --- Tier 1: Secondary Photo (left) + 2-column Story (right) ---
    has_left_photo = bool(lower_left and (lower_left.get("photo_src") or fallback_mode == "box"))
    if has_left_photo or lower_right_top:
        left_media = ""
        if lower_left:
            left_media = render_photo_figure(
                lower_left,
                "aspect-secondary",
                fallback_mode,
                require_slot=True,
                placeholder_label=lower_left.get("kicker") or "IN DEPTH",
            )

        right_story_html = ""
        if lower_right_top:
            s = lower_right_top
            byline_bias = 70 if s.get("byline") else 0
            subhead_bias = 140 if s.get("subhead") else 0
            cols2 = balance_paragraphs(s["paragraphs"], 2, [byline_bias, subhead_bias])
            b_html = f'<div class="byline byline-caps">{esc(s["byline"].upper())}</div>' if s.get("byline") else ""
            d_html = (
                f'<div class="mid-col-subhead">{esc(s["subhead"])}</div><hr class="short-rule" />'
                if s.get("subhead")
                else ""
            )
            c0 = render_paragraphs_html(cols2[0], dateline=s["dateline"], is_first_col=True, is_last_col=False)
            c1 = render_paragraphs_html(
                cols2[1],
                is_first_col=False,
                continuation=s["continuation"],
                url=s["url"],
                is_last_col=True,
            )
            kicker_h = f'<div class="story-kicker story-kicker-center">{esc(s["kicker"].upper())}</div>' if s.get("kicker") else ""
            right_story_html = (
                f'<article class="story lower-right-top-story">'
                f'  {kicker_h}'
                f'  <h2 class="headline-mid-serif">{render_headline_text(s["headline"], s["url"])}</h2>'
                f'  <div class="subcols subcols-2">'
                f'    <div class="subcol">{b_html}{c0}</div>'
                f'    <div class="subcol">{d_html}{c1}</div>'
                f'  </div>'
                f'</article>'
            )

        if left_media and right_story_html:
            sections.append(
                f'<div class="lower-tier lower-tier-split">'
                f'  <div class="lower-half lower-half-left">{left_media}</div>'
                f'  <div class="lower-half lower-half-right">{right_story_html}</div>'
                f'</div>'
            )
        elif right_story_html:
            sections.append(f'<div class="lower-tier">{right_story_html}</div>')
        elif left_media:
            sections.append(f'<div class="lower-tier">{left_media}</div>')

    # --- Tier 2: Lower-Left Story (bold italic headline) | Lower-Right-Bottom Feature (light italic) ---
    has_tier1 = bool(sections)

    def build_lower_package(
        s: Dict[str, Any],
        headline_cls: str,
        subhead_cls: str,
        is_full_width: bool,
    ) -> str:
        total_chars = sum(len(p) for p in s["paragraphs"])
        if is_full_width:
            desired_cols = 3 if total_chars >= 480 else (2 if total_chars >= 200 else 1)
        else:
            # Inside a 2-column half of the center block, 2 subcols match rail width cleanly
            desired_cols = 2 if total_chars >= 180 else 1

        byline_bias = 65 if s.get("byline") else 0
        subhead_bias = 125 if s.get("subhead") else 0
        biases = [byline_bias] + ([subhead_bias] if desired_cols >= 2 else []) + ([0] if desired_cols == 3 else [])
        raw_cols = balance_paragraphs(s["paragraphs"], desired_cols, biases)
        # Drop trailing empty columns if text was very brief
        while len(raw_cols) > 1 and not raw_cols[-1]:
            raw_cols.pop()
        actual_cols = len(raw_cols)

        b_html = f'<div class="byline byline-caps">{esc(s["byline"].upper())}</div>' if s.get("byline") else ""
        d_html = (
            f'<div class="{subhead_cls}">{esc(s["subhead"])}</div><hr class="short-rule" />'
            if s.get("subhead")
            else ""
        )
        kicker_h = (
            f'<div class="story-kicker">{esc(s["kicker"].upper())}</div>'
            if s.get("kicker") and s["kicker"].upper() == "THE CURVEBALL"
            else ""
        )
        c_htmls = []
        for idx in range(actual_cols):
            if actual_cols == 1:
                hdr = f"{d_html}{b_html}"
            else:
                hdr = b_html if idx == 0 else (d_html if idx == 1 else "")
            body = render_paragraphs_html(
                raw_cols[idx],
                dateline=s["dateline"] if idx == 0 else "",
                is_first_col=(idx == 0),
                continuation=s["continuation"] if idx == actual_cols - 1 else "",
                url=s["url"],
                is_last_col=(idx == actual_cols - 1),
            )
            c_htmls.append(f'<div class="subcol">{hdr}{body}</div>')
        return (
            f'<article class="story lower-feature-story">'
            f'  {kicker_h}'
            f'  <h2 class="{headline_cls}">{render_headline_text(s["headline"], s["url"])}</h2>'
            f'  <div class="subcols subcols-{actual_cols} subcols-compact">{"".join(c_htmls)}</div>'
            f'</article>'
        )

    both_bottom = bool(lower_left and lower_right_bottom)
    left_pkg = (
        build_lower_package(lower_left, "headline-bold-italic", "subhead-bold-compact", is_full_width=not both_bottom)
        if lower_left
        else ""
    )
    right_pkg = (
        build_lower_package(lower_right_bottom, "headline-light-italic", "subhead-italic-compact", is_full_width=not both_bottom)
        if lower_right_bottom
        else ""
    )

    bottom_cls = "lower-tier lower-tier-bottom" if has_tier1 else "lower-tier"
    if left_pkg and right_pkg:
        sections.append(
            f'<div class="{bottom_cls} lower-tier-split">'
            f'  <div class="lower-half lower-half-left">{left_pkg}</div>'
            f'  <div class="lower-half lower-half-right">{right_pkg}</div>'
            f'</div>'
        )
    elif left_pkg:
        sections.append(f'<div class="{bottom_cls}">{left_pkg}</div>')
    elif right_pkg:
        sections.append(f'<div class="{bottom_cls}">{right_pkg}</div>')

    return '<hr class="section-rule" />\n' + "\n".join(sections)


def render_bottom_strip(
    briefs: List[Dict[str, Any]],
    overflow_stories: List[Dict[str, Any]],
    curveball: Optional[Dict[str, Any]],
    curveball_in_main: bool,
    wotd: Optional[Dict[str, str]],
    show_barcode: bool,
    iso_date: str,
) -> str:
    """
    Render the classic 5-column NYT bottom 'Inside the Paper' digest strip,
    seamlessly integrating extra stories, briefs, Word of the Day, Curveball
    (when not placed in main broadsheet), and the bottom-right newspaper barcode.
    """
    # Convert overflow stories into digest items
    digest_items: List[Dict[str, Any]] = []
    for s in overflow_stories:
        summary = s["paragraphs"][0] if s["paragraphs"] else s.get("subhead", "")
        if len(summary) > 175:
            summary = summary[:172].rsplit(" ", 1)[0] + "..."
        digest_items.append({
            "section": (s.get("kicker") or "DISPATCH").upper(),
            "headline": s["headline"],
            "summary": summary,
            "page": (s.get("page") or "").upper(),
            "photo_src": s.get("photo_src"),
            "url": s.get("url", ""),
        })

    for b in briefs:
        digest_items.append(b)

    has_curveball_box = bool(curveball and not curveball_in_main)
    has_wotd_box = bool(wotd)

    if not digest_items and not has_curveball_box and not has_wotd_box and not show_barcode:
        return ""

    # Prepare up to 5 columns
    cols: List[List[str]] = [[] for _ in range(5)]

    def render_brief_card(item: Dict[str, Any], include_photo: bool = True) -> str:
        sec = f'<div class="digest-kicker">{esc(item["section"])}</div>' if item.get("section") else ""
        photo_h = ""
        if include_photo and item.get("photo_src"):
            photo_h = (
                f'<div class="digest-photo">'
                f'  <img src="{esc(item["photo_src"])}" alt="{esc(item["headline"])}" '
                f'       onerror="this.parentElement.style.display=\'none\';" />'
                f'</div>'
            )
        hl = render_headline_text(item["headline"], item.get("url", ""))
        page_span = f' <span class="digest-page">{esc(item["page"])}</span>' if item.get("page") else ""
        summary_h = f'<p class="digest-summary">{esc(item["summary"])}{page_span}</p>' if item.get("summary") else ""
        return (
            f'<div class="digest-item">'
            f'  {photo_h}'
            f'  {sec}'
            f'  <h3 class="digest-headline">{hl}</h3>'
            f'  {summary_h}'
            f'</div>'
        )

    # Reserve column 0 for a photo brief (like TRAVEL in NYT) if one exists
    photo_briefs = [i for i, item in enumerate(digest_items) if item.get("photo_src")]
    used_indices = set()
    if photo_briefs:
        idx0 = photo_briefs[0]
        cols[0].append(render_brief_card(digest_items[idx0], include_photo=True))
        used_indices.add(idx0)

    # Reserve column 4 for Word of the Day (+ barcode at bottom), or Col 3/4 for Curveball + WOTD
    if has_wotd_box and wotd:
        pron = f'<span class="wotd-pron">{esc(wotd["pronunciation"])}</span>' if wotd.get("pronunciation") else ""
        pos = f'<span class="wotd-pos">{esc(wotd["part_of_speech"])}</span>' if wotd.get("part_of_speech") else ""
        meta_line = f'<div class="wotd-meta">{pos} {pron}</div>' if (pos or pron) else ""
        defn = f'<p class="wotd-def">{esc(wotd["definition"])}</p>' if wotd.get("definition") else ""
        ex = f'<p class="wotd-example">&ldquo;{esc(wotd["example"])}&rdquo;</p>' if wotd.get("example") else ""
        etym = f'<p class="wotd-etym">Origin: {esc(wotd["etymology"])}</p>' if wotd.get("etymology") else ""
        wotd_html = (
            '<div class="digest-box wotd-box">'
            '  <div class="digest-kicker">WORD OF THE DAY</div>'
            f'  <div class="wotd-word">{esc(wotd["word"])}</div>'
            f'  {meta_line}'
            f'  {defn}'
            f'  {ex}'
            f'  {etym}'
            '</div>'
        )
        cols[4].append(wotd_html)

    if has_curveball_box and curveball:
        cb_body = " ".join(curveball.get("paragraphs", []))
        cb_photo = (
            f'<div class="digest-photo"><img src="{esc(curveball["photo_src"])}" alt="{esc(curveball["headline"])}" '
            f'onerror="this.parentElement.style.display=\'none\';" /></div>'
            if curveball.get("photo_src")
            else ""
        )
        cb_html = (
            '<div class="digest-box curveball-box">'
            f'  <div class="digest-kicker">{esc((curveball.get("kicker") or "THE CURVEBALL").upper())}</div>'
            f'  {cb_photo}'
            f'  <h3 class="digest-headline">{render_headline_text(curveball["headline"], curveball.get("url", ""))}</h3>'
            f'  <p class="digest-summary">{esc(cb_body)}</p>'
            '</div>'
        )
        cols[3].append(cb_html)

    # Distribute remaining briefs round-robin across columns (preferring emptier columns)
    remaining = [item for i, item in enumerate(digest_items) if i not in used_indices]
    for item in remaining:
        # Pick column with fewest items (keep col 4 lighter if WOTD + barcode are there)
        weights = [
            len(cols[c]) + (1.2 if c == 4 and has_wotd_box else 0) + (0.8 if c == 3 and has_curveball_box else 0)
            for c in range(5)
        ]
        target_col = min(range(5), key=lambda c: weights[c])
        cols[target_col].append(render_brief_card(item, include_photo=True))

    # If only Word of the Day (+ optional barcode) are present with no briefs, lay them out neatly side-by-side
    if not digest_items and not has_curveball_box and has_wotd_box:
        wotd_only = cols[4][0]
        barcode_only = render_barcode_svg(iso_date) if show_barcode else ""
        return (
            '<section class="bottom-digest" aria-label="Inside the Paper">'
            '  <div class="digest-compact-footer">'
            f'    <div class="digest-compact-wotd">{wotd_only}</div>'
            f'    <div class="digest-compact-barcode">{barcode_only}</div>'
            '  </div>'
            '</section>'
        )

    if show_barcode:
        cols[4].append(render_barcode_svg(iso_date))

    # Drop completely empty columns only if there are fewer than 3 populated columns
    populated = [c for c in cols if c]
    if len(populated) < 3:
        active_cols = populated
    else:
        active_cols = cols

    col_divs = []
    for idx, items in enumerate(active_cols):
        extra_cls = " digest-col-last" if idx == len(active_cols) - 1 else ""
        col_divs.append(f'<div class="digest-col{extra_cls}">{"".join(items)}</div>')

    return (
        f'<section class="bottom-digest" aria-label="Inside the Paper">'
        f'  <div class="digest-grid digest-cols-{len(active_cols)}">{"".join(col_divs)}</div>'
        f'</section>'
    )


def masthead_font_size(title: str) -> int:
    """Auto-scale masthead font size cleanly based on title character length."""
    n = len(title)
    if n <= 17:
        return 82
    if n <= 23:
        return 72
    if n <= 29:
        return 60
    return 50


def render_html(
    edition_data: Any,
    base_dir: Optional[Path] = None,
    fonts_dir: Path = DEFAULT_FONTS_DIR,
    inline_fonts_override: Optional[bool] = None,
    fallback_mode_override: Optional[str] = None,
    title_override: Optional[str] = None,
) -> str:
    """Render a normalized edition dictionary into a complete self-contained HTML string."""
    ed = normalize_edition(edition_data, base_dir=base_dir)
    if title_override:
        ed["title"] = title_override.strip()

    opts = ed["options"]
    inline_fonts = opts["inline_fonts"] if inline_fonts_override is None else inline_fonts_override
    fallback_mode = opts["photo_fallback"] if fallback_mode_override is None else fallback_mode_override

    font_css = build_font_css(fonts_dir, inline_fonts=inline_fonts)
    slots, overflow, curveball_in_main = assign_slots(ed["stories"], ed["curveball"])

    # Determine macro grid layout depending on which rails are populated
    has_left = slots["left_rail"] is not None
    has_right = slots["right_rail"] is not None
    if has_left and has_right:
        grid_cls = "broadsheet-grid grid-3col"
    elif has_right:
        grid_cls = "broadsheet-grid grid-center-right"
    elif has_left:
        grid_cls = "broadsheet-grid grid-left-center"
    else:
        grid_cls = "broadsheet-grid grid-center-only"

    left_rail_html = f'<aside class="rail rail-left">{render_left_rail(slots["left_rail"], fallback_mode)}</aside>' if has_left else ""
    right_rail_html = f'<aside class="rail rail-right">{render_right_rail(slots["right_rail"], fallback_mode)}</aside>' if has_right else ""

    center_html = (
        f'<main class="center-column">'
        f'  {render_centerpiece(slots["centerpiece"], fallback_mode)}'
        f'  {render_lower_center(slots["lower_left"], slots["lower_right_top"], slots["lower_right_bottom"], fallback_mode)}'
        f'</main>'
    )

    bottom_html = render_bottom_strip(
        briefs=ed["briefs"],
        overflow_stories=overflow,
        curveball=ed["curveball"],
        curveball_in_main=curveball_in_main,
        wotd=ed["word_of_the_day"],
        show_barcode=opts["show_barcode"],
        iso_date=ed["iso_date"],
    )

    cmyk_html = ""
    if opts["show_cmyk_bar"]:
        cmyk_html = (
            '<div class="printer-strip">'
            '  <div class="cmyk-marks" aria-hidden="true">'
            '    <span class="cmyk-c">C</span><span class="cmyk-m">M</span><span class="cmyk-y">Y</span><span class="cmyk-k">K</span>'
            '  </div>'
            f'  <div class="reg-code">{esc(ed["registration_code"])}</div>'
            '  <div class="printer-spacer" aria-hidden="true"></div>'
            '</div>'
        )

    masthead_px = masthead_font_size(ed["title"])
    weather_html = render_weather_html(ed["weather"])

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>{esc(ed["title"])} &mdash; {esc(ed["display_date"])}</title>
<style>
{font_css}

:root {{
  --paper-bg: #fdfcf9;
  --desk-bg: #e7e4dc;
  --ink: #121212;
  --ink-soft: #2e2e2e;
  --ink-muted: #555555;
  --rule-dark: #121212;
  --rule-mid: #7a7770;
  --rule-light: #c8c4bc;
  --font-masthead: 'Chomsky', 'Old English Text MT', 'UnifrakturMaguntia', Georgia, serif;
  --font-display: 'EB Garamond', 'Vollkorn', Georgia, 'Times New Roman', serif;
  --font-serif: 'Vollkorn', Georgia, 'Times New Roman', serif;
  --font-condensed: 'Liberation Sans Narrow', 'Arial Narrow', 'Helvetica Neue', Arial, sans-serif;
}}

*, *::before, *::after {{
  box-sizing: border-box;
}}

html, body {{
  margin: 0;
  padding: 0;
  background: var(--desk-bg);
  color: var(--ink);
  font-family: var(--font-serif);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}}

.page-wrapper {{
  padding: 22px 16px 40px;
  display: flex;
  justify-content: center;
}}

.broadsheet {{
  width: 1180px;
  max-width: 100%;
  background: var(--paper-bg);
  padding: 16px 28px 26px;
  box-shadow: 0 12px 36px rgba(0, 0, 0, 0.14), 0 1px 4px rgba(0, 0, 0, 0.1);
  border: 1px solid #d5d0c5;
}}

/* --- Printer Registration Strip --- */
.printer-strip {{
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: center;
  margin-bottom: 10px;
  font-family: var(--font-condensed);
  font-size: 11px;
  letter-spacing: 0.04em;
  color: var(--ink-soft);
}}

.cmyk-marks {{
  display: flex;
  gap: 5px;
  font-weight: 700;
  font-size: 13px;
  font-family: var(--font-serif);
}}
.cmyk-c {{ color: #009fe3; }}
.cmyk-m {{ color: #e6007e; }}
.cmyk-y {{ color: #e2b800; }}
.cmyk-k {{ color: #121212; }}

.reg-code {{
  font-family: var(--font-serif);
  font-size: 11.5px;
  letter-spacing: 0.03em;
  color: var(--ink);
}}

/* --- Masthead Row --- */
.masthead-row {{
  display: grid;
  grid-template-columns: 185px 1fr 195px;
  align-items: center;
  gap: 16px;
  padding-bottom: 10px;
}}

.motto-ear {{
  border: 1px solid var(--ink);
  padding: 10px 12px;
  text-align: center;
  font-family: var(--font-display);
  font-size: 13px;
  line-height: 1.25;
  color: var(--ink);
}}

.masthead-title {{
  margin: 0;
  text-align: center;
  font-family: var(--font-masthead);
  font-size: {masthead_px}px;
  font-weight: 400;
  line-height: 0.98;
  letter-spacing: 0.005em;
  color: #0b0b0b;
  padding: 2px 0;
}}

.weather-box {{
  font-family: var(--font-serif);
  font-size: 9.8px;
  line-height: 1.32;
  color: var(--ink);
}}

.weather-title {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 10.5px;
  letter-spacing: 0.06em;
  text-align: center;
  margin-bottom: 2px;
}}

.weather-loc {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 9px;
  letter-spacing: 0.05em;
  color: var(--ink-muted);
  text-align: center;
  margin-bottom: 2px;
}}

.weather-copy {{
  text-align: left;
}}

/* --- Folio / Dateline Bar --- */
.folio-bar {{
  border-top: 2px solid var(--rule-dark);
  border-bottom: 1px solid var(--rule-dark);
  position: relative;
  margin-top: 2px;
  margin-bottom: 14px;
}}

.folio-bar::before {{
  content: "";
  display: block;
  border-top: 1px solid var(--rule-dark);
  margin-top: 2px;
}}

.folio-inner {{
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  align-items: baseline;
  padding: 5px 2px 6px;
  font-family: var(--font-display);
  font-size: 11px;
  color: var(--ink);
}}

.folio-left {{
  display: flex;
  gap: 14px;
  align-items: baseline;
  flex-wrap: wrap;
}}

.folio-vol {{
  font-size: 10.5px;
  letter-spacing: 0.04em;
}}

.folio-copy {{
  font-size: 8.5px;
  color: var(--ink-muted);
}}

.folio-date {{
  font-family: var(--font-display);
  font-size: 12.5px;
  letter-spacing: 0.08em;
  font-weight: 400;
  text-align: center;
}}

.folio-right {{
  display: flex;
  justify-content: flex-end;
  gap: 16px;
  align-items: baseline;
}}

.folio-edition {{
  font-size: 9px;
  color: var(--ink-muted);
}}

.folio-price {{
  font-size: 11px;
  letter-spacing: 0.03em;
}}

/* --- Main Broadsheet Macro Grid (1fr | 4fr | 1fr) --- */
.broadsheet-grid {{
  display: grid;
  align-items: stretch;
}}

.grid-3col {{
  grid-template-columns: minmax(0, 1fr) minmax(0, 4fr) minmax(0, 1fr);
}}

.grid-center-right {{
  grid-template-columns: minmax(0, 4.2fr) minmax(0, 1.15fr);
}}

.grid-left-center {{
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 4.2fr);
}}

.grid-center-only {{
  grid-template-columns: minmax(0, 1fr);
}}

.rail-left {{
  padding-right: 14px;
  border-right: 1px solid var(--rule-light);
}}

.rail-right {{
  padding-left: 14px;
  border-left: 1px solid var(--rule-light);
}}

.grid-3col .center-column {{
  padding: 0 16px;
}}

.grid-center-right .center-column {{
  padding-right: 16px;
}}

.grid-left-center .center-column {{
  padding-left: 16px;
}}

/* --- Shared Editorial Typography --- */
.headline-link {{
  color: inherit;
  text-decoration: none;
}}
.headline-link:hover {{
  text-decoration: underline;
  text-decoration-thickness: 1px;
  text-underline-offset: 3px;
}}

.story-kicker {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 9.5px;
  letter-spacing: 0.08em;
  color: var(--ink-muted);
  margin-bottom: 4px;
}}

.story-kicker-center {{
  text-align: center;
}}

.short-rule {{
  border: 0;
  border-top: 1px solid var(--rule-mid);
  width: 44px;
  margin: 7px auto;
}}

.tiny-rule {{
  border: 0;
  border-top: 1px solid var(--rule-light);
  width: 34px;
  margin: 6px auto 7px;
}}

.section-rule {{
  border: 0;
  border-top: 1px solid var(--rule-mid);
  margin: 14px 0 12px;
}}

.byline {{
  margin: 4px 0 6px;
  color: var(--ink);
}}

.byline-italic {{
  font-family: var(--font-serif);
  font-style: italic;
  font-weight: 700;
  font-size: 10.2px;
  line-height: 1.28;
}}

.byline-center-lead {{
  text-align: left;
  margin-top: 2px;
}}

.byline-caps {{
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 9.2px;
  letter-spacing: 0.04em;
  text-align: center;
  margin-bottom: 6px;
}}

.story-p {{
  margin: 0 0 4px;
  font-family: var(--font-serif);
  font-size: 10.7px;
  line-height: 1.35;
  text-align: justify;
  text-indent: 1.15em;
  hyphens: auto;
  color: var(--ink);
}}

.story-p.first-p {{
  text-indent: 0;
}}

.dateline {{
  font-family: var(--font-serif);
  font-size: 9.5px;
  letter-spacing: 0.05em;
  font-weight: 400;
}}

.continuation {{
  margin: 6px 0 0;
  text-align: center;
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 9.6px;
  color: var(--ink-soft);
}}

.continuation a {{
  color: inherit;
  text-decoration: none;
}}

.continuation a:hover {{
  text-decoration: underline;
}}

/* --- Left Rail Story --- */
.headline-left-rail {{
  margin: 0 0 6px;
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 21px;
  line-height: 1.12;
  letter-spacing: -0.01em;
  text-align: center;
}}

.left-rail-subhead {{
  font-family: var(--font-serif);
  font-style: italic;
  font-weight: 700;
  font-size: 13.5px;
  line-height: 1.22;
  text-align: center;
  margin: 4px 0;
}}

/* --- Right Rail Story (NYT Condensed ALL-CAPS Lead) --- */
.headline-right-rail {{
  margin: 0 0 6px;
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 25px;
  line-height: 1.06;
  letter-spacing: 0.01em;
  text-align: center;
}}

.right-rail-deck-caps {{
  font-family: var(--font-condensed);
  font-weight: 400;
  font-size: 14.5px;
  line-height: 1.18;
  letter-spacing: 0.02em;
  text-align: center;
  margin: 4px 0;
}}

.right-rail-deck-serif {{
  font-family: var(--font-display);
  font-weight: 400;
  font-size: 14px;
  line-height: 1.22;
  text-align: center;
  margin: 4px 0;
}}

/* --- Centerpiece Story --- */
.headline-centerpiece {{
  margin: 14px 0 12px;
  font-family: var(--font-display);
  font-weight: 400;
  font-size: 35px;
  line-height: 1.08;
  letter-spacing: -0.01em;
  text-align: center;
}}

.center-col-subhead {{
  font-family: var(--font-display);
  font-weight: 400;
  font-size: 19px;
  line-height: 1.18;
  text-align: center;
  margin-bottom: 4px;
}}

.subcols {{
  display: grid;
  gap: 0;
}}

.subcols-3 {{
  grid-template-columns: repeat(3, minmax(0, 1fr));
}}

.subcols-2 {{
  grid-template-columns: repeat(2, minmax(0, 1fr));
}}

.subcols-1 {{
  grid-template-columns: minmax(0, 1fr);
}}

.subcol {{
  padding: 0 10px;
  border-right: 1px solid var(--rule-light);
}}

.subcol:first-child {{
  padding-left: 0;
}}

.subcol:last-child {{
  padding-right: 0;
  border-right: none;
}}

.subcols-compact .story-p {{
  font-size: 10.2px;
  line-height: 1.32;
}}

/* --- Lower Center Tiers --- */
.lower-tier-split {{
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
}}

.lower-half-left {{
  padding-right: 14px;
  border-right: 1px solid var(--rule-light);
}}

.lower-half-right {{
  padding-left: 14px;
}}

.lower-tier-bottom {{
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--rule-mid);
}}

.headline-mid-serif {{
  margin: 0 0 10px;
  font-family: var(--font-display);
  font-weight: 400;
  font-size: 24px;
  line-height: 1.12;
  text-align: center;
}}

.mid-col-subhead {{
  font-family: var(--font-display);
  font-weight: 400;
  font-size: 14.5px;
  line-height: 1.2;
  text-align: center;
  margin-bottom: 4px;
}}

.headline-bold-italic {{
  margin: 0 0 10px;
  font-family: var(--font-serif);
  font-style: italic;
  font-weight: 700;
  font-size: 20px;
  line-height: 1.14;
  text-align: left;
}}

.headline-light-italic {{
  margin: 0 0 10px;
  font-family: var(--font-display);
  font-style: italic;
  font-weight: 400;
  font-size: 23px;
  line-height: 1.12;
  text-align: left;
}}

.subhead-bold-compact {{
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 12.2px;
  line-height: 1.2;
  text-align: center;
}}

.subhead-italic-compact {{
  font-family: var(--font-display);
  font-style: italic;
  font-size: 14.5px;
  line-height: 1.2;
  text-align: center;
}}

/* --- Photo Slots & Archival Fallback Boxes --- */
.photo-block {{
  margin: 0;
}}

.aspect-portrait-wrap {{
  margin-top: 12px;
}}

.aspect-rail-wrap {{
  margin: 8px 0;
}}

.photo-frame {{
  width: 100%;
  overflow: hidden;
  background: #ece9e0;
  border: 1px solid #d2cec4;
}}

.photo-frame img {{
  display: block;
  width: 100%;
  height: 100%;
  object-fit: cover;
}}

.aspect-hero {{
  aspect-ratio: 16 / 10;
}}

.aspect-secondary {{
  aspect-ratio: 16 / 10.2;
}}

.aspect-portrait {{
  aspect-ratio: 4 / 4.5;
}}

.aspect-rail {{
  aspect-ratio: 4 / 3;
}}

.photo-fallback {{
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: #f4f1e9;
  background-image:
    repeating-linear-gradient(
      -45deg,
      rgba(18, 18, 18, 0.032) 0px,
      rgba(18, 18, 18, 0.032) 1px,
      transparent 1px,
      transparent 6px
    );
  border: 1px solid #bdb8ad;
  padding: 16px;
}}

.photo-fallback-hidden {{
  display: none;
}}

.photo-fallback-inner {{
  border: 1px double #9e998e;
  padding: 18px 22px;
  text-align: center;
  max-width: 82%;
  background: rgba(253, 252, 249, 0.86);
}}

.photo-fallback-ornament {{
  font-size: 14px;
  color: var(--ink-muted);
  margin-bottom: 4px;
}}

.photo-fallback-kicker {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 10px;
  letter-spacing: 0.14em;
  color: var(--ink-muted);
  margin-bottom: 5px;
}}

.photo-fallback-title {{
  font-family: var(--font-display);
  font-style: italic;
  font-size: 15px;
  line-height: 1.25;
  color: var(--ink-soft);
}}

.photo-credit {{
  font-family: var(--font-condensed);
  font-size: 7.8px;
  letter-spacing: 0.05em;
  color: var(--ink-muted);
  text-align: right;
  margin-top: 3px;
}}

.photo-caption {{
  font-family: var(--font-serif);
  font-size: 9.8px;
  line-height: 1.3;
  color: var(--ink-soft);
  margin-top: 3px;
}}

.caption-lead {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 9.5px;
  letter-spacing: 0.03em;
  color: var(--ink);
}}

/* --- Bottom 5-Column 'Inside the Paper' Digest Strip --- */
.bottom-digest {{
  margin-top: 16px;
  border-top: 2px solid var(--rule-dark);
  padding-top: 2px;
}}

.bottom-digest::before {{
  content: "";
  display: block;
  border-top: 1px solid var(--rule-dark);
  margin-bottom: 12px;
}}

.digest-grid {{
  display: grid;
  align-items: stretch;
}}

.digest-cols-5 {{ grid-template-columns: repeat(5, minmax(0, 1fr)); }}
.digest-cols-4 {{ grid-template-columns: repeat(4, minmax(0, 1fr)); }}
.digest-cols-3 {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
.digest-cols-2 {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
.digest-cols-1 {{ grid-template-columns: minmax(0, 1fr); }}

.digest-col {{
  padding: 0 12px;
  border-right: 1px solid var(--rule-light);
  display: flex;
  flex-direction: column;
  gap: 10px;
}}

.digest-col:first-child {{
  padding-left: 0;
}}

.digest-col-last {{
  padding-right: 0;
  border-right: none;
  justify-content: space-between;
}}

.digest-kicker {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 9.2px;
  letter-spacing: 0.06em;
  color: var(--ink-soft);
  margin-bottom: 3px;
}}

.digest-headline {{
  margin: 0 0 3px;
  font-family: var(--font-serif);
  font-weight: 700;
  font-size: 13px;
  line-height: 1.18;
}}

.digest-summary {{
  margin: 0;
  font-family: var(--font-serif);
  font-size: 9.7px;
  line-height: 1.32;
  color: var(--ink-soft);
}}

.digest-page {{
  font-family: var(--font-condensed);
  font-weight: 700;
  font-size: 8.5px;
  letter-spacing: 0.04em;
  color: var(--ink);
  white-space: nowrap;
}}

.digest-photo {{
  width: 100%;
  aspect-ratio: 16 / 10;
  overflow: hidden;
  margin-bottom: 6px;
  border: 1px solid #d2cec4;
  background: #ece9e0;
}}

.digest-photo img {{
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}}

.digest-item + .digest-item {{
  border-top: 1px solid var(--rule-light);
  padding-top: 8px;
}}

/* --- Word of the Day & Curveball Digest Boxes --- */
.digest-box {{
  background: #f8f6f0;
  border-top: 2px solid var(--ink);
  border-bottom: 1px solid var(--rule-mid);
  padding: 8px 9px;
}}

.wotd-word {{
  font-family: var(--font-display);
  font-size: 20px;
  line-height: 1.1;
  font-weight: 400;
  color: var(--ink);
  margin-bottom: 2px;
}}

.wotd-meta {{
  font-family: var(--font-serif);
  font-size: 9.5px;
  color: var(--ink-muted);
  margin-bottom: 5px;
}}

.wotd-pos {{
  font-style: italic;
  font-weight: 700;
}}

.wotd-pron {{
  margin-left: 4px;
  font-family: 'Vollkorn', 'DejaVu Serif', Georgia, serif;
}}

.wotd-def {{
  margin: 0 0 4px;
  font-family: var(--font-serif);
  font-size: 9.8px;
  line-height: 1.32;
}}

.wotd-example {{
  margin: 0;
  font-family: var(--font-serif);
  font-style: italic;
  font-size: 9.3px;
  line-height: 1.3;
  color: var(--ink-soft);
}}

.wotd-etym {{
  margin: 4px 0 0;
  font-family: var(--font-condensed);
  font-size: 8.5px;
  letter-spacing: 0.03em;
  color: var(--ink-muted);
}}

.digest-compact-footer {{
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 24px;
}}

.digest-compact-wotd {{
  flex: 1;
  max-width: 520px;
}}

.digest-compact-barcode {{
  flex-shrink: 0;
}}

.barcode-wrap {{
  margin-top: auto;
  padding-top: 8px;
  display: flex;
  justify-content: flex-end;
}}

/* --- Responsive Scaling --- */
@media (max-width: 980px) {{
  .broadsheet {{
    padding: 14px 16px 20px;
  }}
  .masthead-row {{
    grid-template-columns: 1fr;
    gap: 8px;
  }}
  .motto-ear {{
    max-width: 240px;
    margin: 0 auto;
  }}
  .masthead-title {{
    font-size: 52px;
  }}
  .weather-box {{
    text-align: center;
    max-width: 440px;
    margin: 0 auto;
  }}
  .weather-copy {{
    text-align: center;
  }}
  .broadsheet-grid {{
    grid-template-columns: 1fr !important;
    gap: 18px;
  }}
  .rail-left, .rail-right, .center-column {{
    padding: 0 !important;
    border: none !important;
  }}
  .rail-left, .rail-right {{
    border-top: 1px solid var(--rule-mid) !important;
    padding-top: 14px !important;
  }}
  .center-column {{
    order: -1;
  }}
  .lower-tier-split {{
    grid-template-columns: 1fr;
    gap: 14px;
  }}
  .lower-half-left, .lower-half-right {{
    padding: 0;
    border: none;
  }}
  .subcols-3, .subcols-2 {{
    grid-template-columns: 1fr;
  }}
  .subcol {{
    padding: 0;
    border: none;
  }}
  .digest-grid {{
    grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
    gap: 14px;
  }}
  .digest-col {{
    padding: 0;
    border: none;
    border-top: 1px solid var(--rule-light);
    padding-top: 10px;
  }}
}}

@media (max-width: 600px) {{
  .page-wrapper {{
    padding: 8px;
  }}
  .folio-inner {{
    grid-template-columns: 1fr;
    text-align: center;
    gap: 4px;
  }}
  .folio-left, .folio-right {{
    justify-content: center;
  }}
  .digest-grid {{
    grid-template-columns: 1fr !important;
  }}
}}

/* --- Print Styles --- */
@media print {{
  html, body {{
    background: #ffffff;
  }}
  .page-wrapper {{
    padding: 0;
  }}
  .broadsheet {{
    width: 100%;
    box-shadow: none;
    border: none;
    padding: 0;
  }}
}}
</style>
</head>
<body>
<div class="page-wrapper">
  <div class="broadsheet">
    {cmyk_html}

    <header class="masthead-header">
      <div class="masthead-row">
        <div class="motto-ear">&ldquo;{esc(ed["motto"])}&rdquo;</div>
        <div class="masthead-title">{esc(ed["title"])}</div>
        {weather_html}
      </div>

      <div class="folio-bar">
        <div class="folio-inner">
          <div class="folio-left">
            <span class="folio-vol">{esc(ed["volume"])}</span>
            <span class="folio-copy">{esc(ed["copyright"])}</span>
          </div>
          <div class="folio-date">{esc(ed["display_date"])}</div>
          <div class="folio-right">
            <span class="folio-edition">{esc(ed["edition_note"])}</span>
            <span class="folio-price">{esc(ed["price"])}</span>
          </div>
        </div>
      </div>
    </header>

    <div class="{grid_cls}">
      {left_rail_html}
      {center_html}
      {right_rail_html}
    </div>

    {bottom_html}
  </div>
</div>
</body>
</html>
"""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render a Morning Paper JSON edition (or topic list) into a single self-contained NYT-style HTML front page."
    )
    parser.add_argument("input", help="Path to JSON file, or '-' to read JSON from stdin.")
    parser.add_argument("-o", "--output", help="Output HTML file path (defaults to stdout if omitted).")
    parser.add_argument("--title", help="Override masthead title.")
    parser.add_argument(
        "--fonts-dir",
        type=Path,
        default=DEFAULT_FONTS_DIR,
        help="Directory containing local WOFF2 fonts (default: ./fonts).",
    )
    parser.add_argument(
        "--no-inline-fonts",
        action="store_true",
        help="Skip base64 font embedding and use system serif/blackletter fallbacks.",
    )
    parser.add_argument(
        "--fallback-mode",
        choices=["box", "hide"],
        default=None,
        help="How to render primary photo slots when no image is supplied (default: box).",
    )
    args = parser.parse_args(argv)

    if args.input == "-":
        raw_text = sys.stdin.read()
        base_dir = Path.cwd()
    else:
        in_path = Path(args.input).resolve()
        raw_text = in_path.read_text(encoding="utf-8")
        base_dir = in_path.parent

    data = json.loads(raw_text)
    html_out = render_html(
        data,
        base_dir=base_dir,
        fonts_dir=args.fonts_dir,
        inline_fonts_override=(False if args.no_inline_fonts else None),
        fallback_mode_override=args.fallback_mode,
        title_override=args.title,
    )

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html_out, encoding="utf-8")
    else:
        sys.stdout.write(html_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
