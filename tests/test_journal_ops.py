import json
import os
import random
import shutil
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from ops import journal_gate as gate, publish_next as publisher
from scripts import build_site as site


class JournalGateTests(unittest.TestCase):
    def test_uses_the_execution_minute_for_a_slot_between_ticks(self):
        with TemporaryDirectory() as directory:
            queue = Path(directory)
            state = queue / "slot.json"
            gate.save_slot(state, {"date": "2026-11-28", "time": "13:02", "published": False})
            publish = Mock(return_value=True)
            now = datetime(2026, 11, 28, 4, 0, tzinfo=timezone.utc)
            self.assertEqual(gate.run(now, queue, publish), "wait")
            publish.assert_not_called()
            self.assertEqual(gate.run(now.replace(minute=15), queue, publish), "published")
            publish.assert_called_once_with("2026-11-28", "13:15", queue)
            self.assertEqual(gate.read_slot(state)["time"], "13:02")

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
            self.assertEqual(gate.read_slot(state)["time"], "17:44")
            self.assertEqual(tick(18, 45), "published")
            self.assertEqual(tick(18, 45), "skip")
            self.assertEqual(tick(18, 46), "outside-window")
            self.assertEqual(calls, [("2026-11-28", "17:45", queue), ("2026-11-28", "18:45", queue)])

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
    def test_publication_time_requires_a_minute_within_the_execution_window(self):
        for value in ("12:00", "13:00", "17:59", "18:45"):
            with self.subTest(time=value):
                self.assertTrue(publisher.is_publication_time(value))
        for value in ("11:59", "18:46", "12:60", "18:4", "18:45:00", "18:45\n", None, 1845):
            with self.subTest(time=value):
                self.assertFalse(publisher.is_publication_time(value))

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
        stamp = b'<time datetime="2026-11-28T15:20:00+09:00">2026.11.28 15:20 KST</time>'
        for lang in site.languages.SUPPORTED:
            with self.subTest(lang=lang):
                listing = files[site.route(lang, "journal")[1:] + "index.html"]
                article = files[site.route(lang, "journal/sample")[1:] + "index.html"]
                undated = files[site.route(lang, "journal/the-first-trip")[1:] + "index.html"]
                self.assertEqual(listing.count(b"<time "), 1)
                self.assertIn(stamp, listing)
                self.assertIn(stamp, article)
                self.assertNotIn(b"<time ", undated)
                self.assertRegex(article, rb'"datePublished"\s*:\s*"2026-11-28T15:20:00\+09:00"')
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


class JournalRecoveryTests(unittest.TestCase):
    day = "2026-11-28"
    next_day = "2026-11-29"
    folder = "01-from-trunk-to-campsite"
    article = "content/journal/from-trunk-to-campsite.json"
    second = "content/journal/room-for-a-corner.json"
    base_check = "python3 scripts/kit_lock.py check && python3 scripts/build_site.py --check\n"

    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.remote = self.root / "remote.git"
        self.queue = self.root / "queue"
        for name in ("assets", "content", "ops", "scripts", "vendor"):
            shutil.copytree(site.ROOT / name, self.repo / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for name in (".gitignore", "CNAME"):
            shutil.copyfile(site.ROOT / name, self.repo / name)
        for article in (self.repo / "content/journal").glob("*.json"):
            if article.name != "the-first-trip.json":
                article.unlink()
        # The outer green gate runs this test suite. The fixture checks the real build and kit.
        (self.repo / "scripts/check.sh").write_text(self.base_check, encoding="utf-8")
        self.build()
        shutil.copytree(self.repo / "ops/queue_seed", self.queue)
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Journal Test")
        self.git("config", "user.email", "journal@example.test")
        self.git("add", ".")
        self.git("commit", "-m", "Fixture")
        self.base = self.git("rev-parse", "HEAD")
        self.git("init", "--bare", "-b", "main", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.git("push", "origin", "main")

    def build(self):
        subprocess.run([sys.executable, "scripts/build_site.py"], cwd=self.repo,
                       check=True, capture_output=True)

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, check=True,
                              capture_output=True, text=True).stdout.strip()

    def remote_head(self):
        return self.git("--git-dir", str(self.remote), "rev-parse", "main")

    def issue(self, article):
        return json.loads(self.git("--git-dir", str(self.remote), "show", f"main:{article}"))

    def publish(self, day=day, time="13:10", interrupt="", push=True):
        script = """
import os
import sys
from pathlib import Path
from ops import publish_next as publisher

phase = os.environ["JOURNAL_TEST_INTERRUPT"]
command = publisher.command
write_text = Path.write_text
rename = Path.rename

def write(path, *args, **kwargs):
    result = write_text(path, *args, **kwargs)
    if phase == "write" and path.name == "from-trunk-to-campsite.json":
        os._exit(86)
    return result

def execute(*args, **kwargs):
    if args[:2] == ("git", "push"):
        if phase == "before-push":
            os._exit(86)
        if phase == "advance-remote":
            command("git", "push", "origin", "main", cwd=Path.cwd().parent / "other")
    result = command(*args, **kwargs)
    after = {
        "build": "scripts/build_site.py" in args,
        "stage": args[0] == "git" and "add" in args,
        "commit": args[0] == "git" and ("commit" in args or "commit-tree" in args),
        "push": args[:2] == ("git", "push"),
    }
    if after.get(phase):
        os._exit(86)
    return result

def move(path, target):
    if phase == "before-archive" and target.parent.name == ".published":
        os._exit(86)
    result = rename(path, target)
    if phase == "after-archive" and target.parent.name == ".published":
        os._exit(86)
    return result

Path.write_text = write
Path.rename = move
publisher.command = execute
sys.exit(publisher.main())
"""
        return subprocess.run(
            [sys.executable, "-c", script, "--date", day, "--time", time, "--queue", str(self.queue)],
            cwd=self.repo, capture_output=True, text=True, timeout=30,
            env={**os.environ, "TENTRUNK_PUSH": "1" if push else "0",
                 "JOURNAL_TEST_INTERRUPT": interrupt, "TMPDIR": str(self.root),
                 "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C"},
        )

    def assert_result(self, result, expected=0):
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def assert_pending(self, head):
        self.assertEqual(self.remote_head(), head)
        self.assertTrue((self.queue / self.folder).is_dir())
        self.assertFalse((self.queue / ".published" / self.folder).exists())
        self.assertFalse((self.queue / ".last-publish-date").exists())

    def test_recovers_after_abrupt_exit_before_push(self):
        for phase in ("write", "build", "stage", "commit", "before-push"):
            with self.subTest(phase=phase):
                self.assert_result(self.publish(interrupt=phase), 86)
                self.assert_pending(self.base)
                self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
                self.assertEqual(self.git("status", "--porcelain"), "")
        self.assert_result(self.publish())
        self.assertEqual(self.issue(self.article)["date"], self.day)
        self.assertTrue((self.queue / ".published" / self.folder).is_dir())
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_rebuilds_interrupted_commit_on_advanced_remote_main(self):
        self.assert_result(self.publish(interrupt="commit"), 86)
        self.assert_pending(self.base)
        other = self.root / "other"
        self.git("clone", "--branch", "main", str(self.remote), str(other))
        (other / "team-change.txt").write_text("keep remote change\n")
        self.git("-C", str(other), "add", "team-change.txt")
        self.git("-C", str(other), "-c", "user.name=Other Test",
                 "-c", "user.email=other@example.test", "commit", "-m", "Advance remote")
        advanced = self.git("-C", str(other), "rev-parse", "HEAD")
        result = self.publish(interrupt="advance-remote")
        self.assert_result(result, 1)
        self.assertRegex(result.stderr, r"\((fetch first|non-fast-forward)\)")
        self.assert_pending(advanced)
        self.assert_result(self.publish())
        self.assertEqual(self.git("--git-dir", str(self.remote), "rev-parse", "main^"), advanced)
        self.assertEqual(self.git("--git-dir", str(self.remote), "show", "main:team-change.txt"),
                         "keep remote change")
        self.assertEqual(self.issue(self.article)["date"], self.day)
        self.assertTrue((self.queue / ".published" / self.folder).is_dir())

    def test_recovers_after_remote_accepted_push_without_sending_again(self):
        self.assert_result(self.publish(time="18:45", interrupt="push"), 86)
        pushed = self.remote_head()
        self.assertNotEqual(pushed, self.base)
        self.assert_pending(pushed)
        self.assertEqual(self.issue(self.article)["time"], "18:45")
        self.assert_result(self.publish(interrupt="before-archive"), 86)
        self.assertEqual(self.remote_head(), pushed)
        self.assertTrue((self.queue / self.folder).is_dir())
        self.assert_result(self.publish(interrupt="after-archive"), 86)
        self.assertTrue((self.queue / ".published" / self.folder).is_dir())
        self.assert_result(self.publish())
        self.assertEqual(self.remote_head(), pushed)
        self.assertTrue((self.queue / "02-room-for-a-corner").is_dir())
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_recovers_yesterdays_remote_issue_and_publishes_once_today(self):
        self.assert_result(self.publish(time="13:00", interrupt="push"), 86)
        first = self.remote_head()
        original = site.read_json(site.ROOT / self.article)
        self.assertEqual(self.issue(self.article), original)
        self.assert_result(self.publish(day=self.next_day, time="15:20"))
        self.assertEqual(self.issue(self.article), original)
        second = self.issue(self.second)
        self.assertEqual((second["date"], second["time"]), (self.next_day, "15:20"))
        stamp = '<time datetime="2026-11-29T15:20:00+09:00">2026.11.29 15:20 KST</time>'
        for path in ("ko/journal/index.html", "ko/journal/room-for-a-corner/index.html"):
            self.assertIn(stamp, self.git("--git-dir", str(self.remote), "show", f"main:public/{path}"))
        self.assertTrue((self.queue / ".published" / self.folder).is_dir())
        self.assertTrue((self.queue / ".published/02-room-for-a-corner").is_dir())
        self.assertEqual((self.queue / ".last-publish-date").read_text().strip(), self.next_day)
        self.assertEqual(self.git("--git-dir", str(self.remote), "rev-parse", "main^"), first)
        pushed = self.remote_head()
        self.assert_result(self.publish(day=self.next_day))
        self.assertEqual(self.remote_head(), pushed)

    def test_push_rejection_keeps_head_pending_and_retry_uses_new_kst_date(self):
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        result = self.publish()
        self.assert_result(result, 1)
        self.assertIn("pre-receive hook declined", result.stderr)
        self.assert_pending(self.base)
        self.assertEqual(self.git("rev-parse", "HEAD"), self.base)
        self.assertEqual(self.git("status", "--porcelain"), "")
        hook.unlink()
        self.assert_result(self.publish(day=self.next_day, time="15:20"))
        post = self.issue(self.article)
        self.assertEqual((post["date"], post["time"]), (self.next_day, "15:20"))

    def test_rejects_dirty_worktree_and_separate_local_commit(self):
        path = self.repo / "public/index.html"
        path.write_text("local edit")
        self.git("add", "public/index.html")
        new = self.repo / "public/local-note"
        new.write_text("keep this")
        before = self.git("status", "--porcelain")
        self.assert_result(self.publish(), 4)
        self.assert_pending(self.base)
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.assertEqual(path.read_text(), "local edit")
        self.assertEqual(new.read_text(), "keep this")
        self.git("add", "public/local-note")
        self.git("commit", "-m", "Local work")
        local = self.git("rev-parse", "HEAD")
        result = self.publish()
        self.assert_result(result, 1)
        self.assertIn("별도 로컬 커밋", result.stderr)
        self.assert_pending(self.base)
        self.assertEqual(self.git("rev-parse", "HEAD"), local)

    def test_build_gate_failure_keeps_remote_queue_and_local_checkout(self):
        check = self.repo / "scripts/check.sh"
        check.write_text(self.base_check + "exit 8\n")
        self.git("add", "scripts/check.sh")
        self.git("commit", "-m", "Failing gate")
        self.git("push", "origin", "main")
        failing = self.remote_head()
        self.assert_result(self.publish(), 1)
        self.assert_pending(failing)
        self.assertEqual(self.git("rev-parse", "HEAD"), failing)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_matching_remote_manuscript_requires_generated_pages_to_archive(self):
        post = json.loads((self.queue / self.folder / "post.json").read_text())
        post.update(date=self.day, time="13:10")
        (self.repo / self.article).write_text(json.dumps(post))
        self.git("add", self.article)
        self.git("commit", "-m", "Manuscript only")
        self.git("push", "origin", "main")
        head = self.remote_head()
        result = self.publish()
        self.assert_result(result, 1)
        self.assertIn("생성물 불일치", result.stderr)
        self.assert_pending(head)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_local_simulation_does_not_send_and_keeps_daily_limit(self):
        self.assert_result(self.publish(push=False))
        local = self.git("rev-parse", "HEAD")
        self.assertNotEqual(local, self.base)
        self.assertEqual(self.remote_head(), self.base)
        self.assert_result(self.publish(push=False))
        self.assertEqual(self.git("rev-parse", "HEAD"), local)
        self.assert_result(self.publish(day=self.next_day, push=False))
        self.assertTrue((self.repo / self.second).is_file())
        self.assertEqual(self.remote_head(), self.base)
