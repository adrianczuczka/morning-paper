#!/usr/bin/env python3
"""Unit tests for morning-paper build_site.py."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_site as bs  # noqa: E402


class TestBuildSite(unittest.TestCase):
    def _sample_edition(self, date: str, headline: str, word: str = "Fernweh") -> dict:
        return {
            "title": "The Morning Paper",
            "date": date,
            "location": "Alexandria, VA",
            "weather": {"today": "Crisp and clear, high 48°F."},
            "stories": [
                {
                    "slot": "centerpiece",
                    "headline": headline,
                    "subhead": f"Subhead for {date}",
                    "body": [f"Lead paragraph for {date}."],
                }
            ],
            "word_of_the_day": {"word": word, "definition": "Farsickness."},
        }

    def test_build_multiple_editions_creates_latest_archive_and_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            out_dir = Path(td) / "_site"
            ed_dir.mkdir()

            (ed_dir / "2026-12-22.json").write_text(
                json.dumps(self._sample_edition("2026-12-22", "Tuesday Lead", "Gemütlichkeit")),
                encoding="utf-8",
            )
            (ed_dir / "2026-12-24.json").write_text(
                json.dumps(self._sample_edition("2026-12-24", "Thursday Lead", "Vorfreude")),
                encoding="utf-8",
            )
            (ed_dir / "2026-12-23.json").write_text(
                json.dumps(self._sample_edition("2026-12-23", "Wednesday Lead", "Waldeinsamkeit")),
                encoding="utf-8",
            )

            manifest = bs.build_site(
                editions_dir=ed_dir,
                output_dir=out_dir,
                inline_fonts=False,
            )

            self.assertEqual(manifest["latest"], "2026-12-24")
            self.assertEqual(manifest["count"], 3)
            self.assertFalse(manifest["using_fallback_sample"])
            self.assertEqual(
                [e["slug"] for e in manifest["editions"]],
                ["2026-12-24", "2026-12-23", "2026-12-22"],
            )

            # Root index.html renders latest edition and links to previous + archive
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("Thursday Lead", index_html)
            self.assertIn('href="archive.html"', index_html)
            self.assertIn('href="editions/2026-12-23.html"', index_html)
            self.assertIn("Archive (3)", index_html)

            # Middle edition has both prev and next links
            mid_html = (out_dir / "editions" / "2026-12-23.html").read_text(encoding="utf-8")
            self.assertIn("Wednesday Lead", mid_html)
            self.assertIn('href="2026-12-22.html"', mid_html)
            self.assertIn('href="2026-12-24.html"', mid_html)
            self.assertIn('href="../archive.html"', mid_html)

            # Archive lists all editions newest-first
            archive_html = (out_dir / "archive.html").read_text(encoding="utf-8")
            self.assertLess(archive_html.index("Thursday Lead"), archive_html.index("Wednesday Lead"))
            self.assertLess(archive_html.index("Wednesday Lead"), archive_html.index("Tuesday Lead"))
            self.assertIn("Vorfreude", archive_html)
            self.assertTrue((out_dir / ".nojekyll").is_file())
            self.assertTrue((out_dir / "manifest.json").is_file())

    def test_build_is_byte_for_byte_deterministic(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            out_a = Path(td) / "site_a"
            out_b = Path(td) / "site_b"
            ed_dir.mkdir()
            (ed_dir / "2026-12-24.json").write_text(
                json.dumps(self._sample_edition("2026-12-24", "Deterministic Lead")),
                encoding="utf-8",
            )

            bs.build_site(editions_dir=ed_dir, output_dir=out_a, inline_fonts=False)
            bs.build_site(editions_dir=ed_dir, output_dir=out_b, inline_fonts=False)

            files_a = sorted(p.relative_to(out_a) for p in out_a.rglob("*") if p.is_file())
            files_b = sorted(p.relative_to(out_b) for p in out_b.rglob("*") if p.is_file())
            self.assertEqual(files_a, files_b)
            for rel in files_a:
                self.assertEqual((out_a / rel).read_bytes(), (out_b / rel).read_bytes())

    def test_fallback_edition_used_when_editions_dir_empty(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            out_dir = Path(td) / "_site"
            ed_dir.mkdir()

            manifest = bs.build_site(
                editions_dir=ed_dir,
                output_dir=out_dir,
                fallback_edition=ROOT / "examples" / "full_edition.json",
                inline_fonts=False,
            )
            self.assertTrue(manifest["using_fallback_sample"])
            self.assertEqual(manifest["latest"], "2026-12-20")
            self.assertIn("Sample Edition", (out_dir / "index.html").read_text(encoding="utf-8"))

    def test_missing_date_in_json_and_filename_raises(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            out_dir = Path(td) / "_site"
            ed_dir.mkdir()
            (ed_dir / "undated.json").write_text(
                json.dumps({"stories": [{"headline": "No Date", "body": "Body."}]}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                bs.build_site(editions_dir=ed_dir, output_dir=out_dir, inline_fonts=False)

    def test_ingest_from_env_and_github_output(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            gh_out = Path(td) / "github_output.txt"
            payload = self._sample_edition("2026-12-24", "Dispatched Story")

            env = dict(os.environ)
            env["TEST_EDITION_JSON"] = json.dumps(payload)
            proc = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "build_site.py"),
                    "ingest",
                    "--editions-dir",
                    str(ed_dir),
                    "--input-env",
                    "TEST_EDITION_JSON",
                    "--github-output",
                    str(gh_out),
                ],
                env=env,
                cwd=td,
                text=True,
                capture_output=True,
                check=True,
            )
            self.assertEqual(proc.returncode, 0)
            written = ed_dir / "2026-12-24.json"
            self.assertTrue(written.is_file())
            self.assertEqual(json.loads(written.read_text(encoding="utf-8"))["date"], "2026-12-24")
            gh_out_text = gh_out.read_text(encoding="utf-8")
            self.assertIn("edition_slug=2026-12-24", gh_out_text)
            self.assertIn("commit_edition=true", gh_out_text)

    def test_ingest_from_repository_dispatch_event(self):
        with tempfile.TemporaryDirectory() as td:
            ed_dir = Path(td) / "editions"
            event_file = Path(td) / "event.json"
            event_file.write_text(
                json.dumps(
                    {
                        "action": "publish-edition",
                        "client_payload": {
                            "edition": self._sample_edition("2026-12-25", "Holiday Dispatch"),
                            "commit_edition": False,
                        },
                    }
                ),
                encoding="utf-8",
            )

            data, ed_date, slug, should_commit = bs.extract_dispatch_payload(github_event_path=event_file)
            self.assertFalse(should_commit)
            written, final_slug, iso_date = bs.ingest_edition(
                data,
                editions_dir=ed_dir,
                edition_date=ed_date,
                slug=slug,
            )
            self.assertEqual(final_slug, "2026-12-25")
            self.assertEqual(iso_date, "2026-12-25")
            self.assertTrue(written.is_file())

    def test_rejects_path_traversal_slug(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):
                bs.ingest_edition(
                    self._sample_edition("2026-12-24", "Bad Slug"),
                    editions_dir=Path(td),
                    slug="../evil",
                )


if __name__ == "__main__":
    unittest.main()
