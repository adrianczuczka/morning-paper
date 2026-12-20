#!/usr/bin/env python3
"""Unit tests for morning-paper render_paper.py."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import render_paper as rp  # noqa: E402


class TestMorningPaper(unittest.TestCase):
    def test_full_edition_renders_offline_with_inline_fonts_and_images(self):
        ed_path = ROOT / "examples" / "full_edition.json"
        data = json.loads(ed_path.read_text(encoding="utf-8"))
        out = rp.render_html(data, base_dir=ed_path.parent)

        self.assertIn("<!DOCTYPE html>", out)
        self.assertNotIn("fonts.googleapis.com", out)
        self.assertNotIn("fonts.gstatic.com", out)
        self.assertIn("data:font/woff2;base64,", out)
        self.assertIn("font-family: 'Chomsky'", out)
        self.assertIn("data:image/jpeg;base64,", out)
        # Verify top-level captions dict merged onto lead-rail story
        self.assertIn("Commuters crossed the main concourse at Paddington Station", out)
        self.assertIn("THE CURVEBALL", out)
        self.assertIn("WORD OF THE DAY", out)
        self.assertIn("apricity", out)
        self.assertIn("MORN,2026-12-20,A,001,Bs-4C,E1", out)

    def test_raw_topic_array_shorthand(self):
        raw = [
            "Solar Microgrids Expand Across Island Towns",
            {"title": "Ancient Seed Vault Adds Alpine Grasses", "summary": "Botanists stored 1,400 new highland samples."},
        ]
        out = rp.render_html(raw)
        self.assertIn("Solar Microgrids Expand Across Island Towns", out)
        self.assertIn("ANCIENT SEED VAULT ADDS ALPINE GRASSES", out)
        self.assertIn("grid-center-right", out)

    def test_single_story_and_fallback_modes(self):
        data = {"stories": [{"headline": "Quiet Morning Dispatch", "body": "Only one story today."}]}
        out_box = rp.render_html(data, fallback_mode_override="box")
        self.assertIn('<div class="photo-fallback', out_box)
        self.assertIn("grid-center-only", out_box)

        out_hide = rp.render_html(data, fallback_mode_override="hide")
        self.assertNotIn('<div class="photo-fallback', out_hide)

    def test_remote_photo_url_has_onerror_fallback(self):
        data = {
            "stories": [
                {
                    "headline": "Remote Photo Story",
                    "body": "Testing remote URL safety.",
                    "photo": "https://example.com/photo.jpg",
                    "caption": "Verified external shot.",
                }
            ]
        }
        out = rp.render_html(data)
        self.assertIn('src="https://example.com/photo.jpg"', out)
        self.assertIn("onerror=", out)
        self.assertIn("photo-fallback-hidden", out)

    def test_overflow_stories_flow_to_bottom_digest(self):
        stories = [{"headline": f"Story Number {i}", "body": f"Body text for story {i}."} for i in range(1, 9)]
        out = rp.render_html({"stories": stories, "curveball": "Quick quirky note."})
        self.assertIn("Story Number 7", out)
        self.assertIn("Story Number 8", out)
        self.assertIn("Quick quirky note.", out)

    def test_html_escaping_prevents_xss(self):
        data = {
            "title": "<script>alert(1)</script> Times",
            "weather": "<img src=x onerror=alert(2)>",
            "stories": [{"headline": "<b>Bold</b> & \"Quoted\"", "body": "Safe <script>x</script> copy."}],
        }
        out = rp.render_html(data)
        self.assertNotIn("<script>alert(1)</script>", out)
        self.assertNotIn("<script>x</script>", out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", out)
        self.assertIn("&lt;b&gt;Bold&lt;/b&gt; &amp; &quot;Quoted&quot;", out)

    def test_cli_stdin_and_flags(self):
        payload = json.dumps({"stories": [{"headline": "Piped Headline", "body": "From stdin."}]})
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "out.html"
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "render_paper.py"),
                    "-",
                    "-o",
                    str(out_file),
                    "--no-inline-fonts",
                    "--title",
                    "The Daily Test",
                ],
                input=payload,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            rendered = out_file.read_text(encoding="utf-8")
            self.assertIn("The Daily Test", rendered)
            self.assertIn("Piped Headline", rendered)
            self.assertNotIn("data:font/woff2;base64,", rendered)

    def test_embedded_fonts_data_fallback_without_fonts_dir(self):
        data = {"stories": [{"headline": "Offline Font Test", "body": "Rendered via fonts_data.py."}]}
        out = rp.render_html(data, fonts_dir=Path("/nonexistent/fonts/dir"))
        self.assertEqual(out.count("data:font/woff2;base64,"), 9)
        self.assertIn("font-family: 'Chomsky'", out)


if __name__ == "__main__":
    unittest.main()
