import json
import random
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ops import journal_gate as gate, publish_next as publisher
from scripts import build_site as site


class JournalGateTests(unittest.TestCase):
    def test_same_slot_retries_and_success_stops_further_publication(self):
        outcomes = iter((False, True))
        calls = []

        def publish(day, time, queue):
            calls.append((day, time, queue))
            return next(outcomes)

        with TemporaryDirectory() as directory:
            queue = Path(directory)
            state = queue / "slot.json"
            gate.save_slot(state, {"date": "2026-11-28", "time": "17:44", "published": False})

            def tick(hour, minute):
                now = datetime(2026, 11, 28, hour, minute, tzinfo=gate.KST)
                return gate.run(now, queue, publish, random.Random(14))

            self.assertEqual(tick(17, 30), "wait")
            self.assertEqual(tick(17, 45), "failed")
            self.assertFalse(gate.read_slot(state)["published"])
            self.assertEqual(tick(18, 0), "published")
            self.assertEqual(tick(18, 15), "skip")
            self.assertEqual(tick(19, 0), "outside-window")
            self.assertEqual(calls, [("2026-11-28", "17:44", queue)] * 2)

            slot = gate.read_slot(state)
            self.assertTrue(slot["published"])
            self.assertEqual(slot["next_date"], "2026-11-29")
            self.assertIn(slot["next_time"], gate.SLOTS)
            self.assertNotEqual(slot["next_time"][:2], "17")

    def test_uses_preplanned_slot_on_the_next_kst_day(self):
        with TemporaryDirectory() as directory:
            queue = Path(directory)
            state = queue / "slot.json"
            gate.save_slot(state, {
                "date": "2026-11-28", "time": "17:44", "published": True,
                "next_date": "2026-11-29", "next_time": "13:12",
            })
            now = datetime(2026, 11, 29, 12, 0, tzinfo=gate.KST)
            self.assertEqual(gate.run(now, queue), "wait")
            self.assertEqual(gate.read_slot(state)["time"], "13:12")


class JournalPublisherTests(unittest.TestCase):
    def test_requires_each_edition_and_a_real_review_date(self):
        post = site.read_json(site.ROOT / "content/journal/the-first-trip.json")
        folder = Path("01-sample")
        with patch.object(publisher, "read_json", return_value=post):
            self.assertEqual(publisher.manuscript(folder, "sample", site), post)
            missing = post["editions"].pop("tr")
            with self.assertRaisesRegex(ValueError, "언어판 없음: tr"):
                publisher.manuscript(folder, "sample", site)
            post["editions"]["tr"] = missing
            missing["copy_review_date"] = "2026-02-30"
            with self.assertRaisesRegex(ValueError, "검수 날짜"):
                publisher.manuscript(folder, "sample", site)

    def test_queue_order_ignores_archives_and_uses_numeric_prefix(self):
        with TemporaryDirectory() as directory:
            queue = Path(directory)
            for name in (".published", "010-later", "2-first", "1-BAD", "not-a-post"):
                (queue / name).mkdir()
            self.assertEqual(publisher.next_folder(queue).name, "2-first")

    def test_dated_issue_links_sources_and_precedes_legacy_post(self):
        legacy = site.ROOT / "content/journal/the-first-trip.json"
        sample = legacy.with_name("sample.json")
        post = site.read_json(legacy)
        post.update(
            date="2026-11-28", time="15:20", image_height=979,
            sources=[{"url": "https://example.com/a?x=1&y=2", "label": "공식 발표"}],
        )
        real_read = site.read_json
        real_glob = Path.glob

        def read(path):
            return post if path == sample else real_read(path)

        def glob(path, pattern):
            if path == legacy.parent and pattern == "*.json":
                return iter((sample, legacy))
            return real_glob(path, pattern)

        with patch.object(site, "read_json", side_effect=read), patch.object(Path, "glob", glob):
            files = site.expected_files()
        index = files["journal/index.html"]
        self.assertLess(index.index(b"/journal/sample/"), index.index(b"/journal/the-first-trip/"))
        self.assertIn(b"<lastmod>2026-11-28</lastmod>", files["sitemap.xml"])
        for lang in site.languages.SUPPORTED:
            article = files[site.route(lang, "journal/sample")[1:] + "index.html"]
            self.assertIn(b"2026-11-28T15:20:00+09:00", article)
            self.assertIn(b"https://example.com/a?x=1&amp;y=2", article)
            self.assertIn(b'height="979"', article)

    def test_launch_agent_ticks_cover_the_publication_and_retry_window(self):
        import plistlib

        path = site.ROOT / "ops/rest.ipe.tentrunk-publish.plist"
        job = plistlib.loads(path.read_bytes())
        ticks = {(tick["Hour"], tick["Minute"]) for tick in job["StartCalendarInterval"]}
        self.assertEqual(ticks, {(hour, minute) for hour in range(12, 19) for minute in range(0, 60, 15)})
        self.assertEqual(job["EnvironmentVariables"]["TENTRUNK_PUSH"], "1")
        self.assertIn("$HOME/.ipe/tentrunk-publish/repo/ops/journal_gate.py", job["ProgramArguments"][-1])
