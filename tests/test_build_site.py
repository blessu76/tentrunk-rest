import hashlib
import unittest
from unittest.mock import patch

from scripts import build_site as site


class BuildSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = site.expected_files()

    def test_each_locale_has_fixed_landing_and_policy_routes(self):
        for lang in site.languages.SUPPORTED:
            for page in site.PAGES:
                with self.subTest(lang=lang, page=page):
                    route = site.route(lang, page)
                    html = self.files[route[1:] + "index.html"].decode()
                    self.assertIn(f'<html lang="{lang}"', html)
                    self.assertIn(f'<link rel="canonical" href="{site.BASE + route}">', html)
                    self.assertIn('hreflang="x-default"', html)
        self.assertEqual(self.files["CNAME"], b"tentrunk.ipe.rest\n")

    def test_static_asset_urls_change_with_their_content(self):
        html = b"".join(data for name, data in self.files.items() if name.endswith(".html"))
        assets = [(name, data) for name, data in self.files.items() if name.startswith("assets/")]
        self.assertTrue(assets)
        for name, data in assets:
            with self.subTest(asset=name):
                version = hashlib.sha256(data).hexdigest()[:12]
                self.assertIn(f"/{name}?v={version}".encode(), html)

    def test_english_app_screens_only_appear_on_the_english_home(self):
        english = (b"packing-preview-en.webp", b"camp-preview-en.webp")
        shared = (b"packing-preview.webp", b"camp-preview.webp")
        for path, html in self.files.items():
            if path.endswith(".html"):
                with self.subTest(path=path):
                    for name in english:
                        self.assertEqual(name in html, path == "index.html")
        for lang in site.languages.SUPPORTED:
            if lang != "en":
                with self.subTest(lang=lang):
                    html = self.files[site.route(lang)[1:] + "index.html"]
                    for name in shared:
                        self.assertIn(name, html)

    def test_first_post_has_reviewed_editions_and_a_sitemap_entry(self):
        slug = "the-first-trip"
        post = site.read_json(site.ROOT / "content/journal" / f"{slug}.json")
        self.assertEqual(site.journal.check_post(site.post_editions(slug, post)), [])
        for lang in site.languages.SUPPORTED:
            with self.subTest(lang=lang):
                route = site.route(lang, f"journal/{slug}")
                self.assertIn(b"BlogPosting", self.files[route[1:] + "index.html"])
                self.assertIn((site.BASE + route).encode(), self.files["sitemap.xml"])

    def test_unreviewed_post_only_appears_in_review_preview(self):
        def without_review(path):
            data = read_json(path)
            if path.name == "the-first-trip.json":
                data["editions"]["ko"].pop("copy_review")
            return data

        read_json = site.read_json
        with patch.object(site, "read_json", side_effect=without_review):
            public = site.expected_files()
            preview = site.expected_files(preview=True)

        post_path = "journal/the-first-trip/index.html"
        self.assertNotIn(post_path, public)
        self.assertNotIn(b"the-first-trip", public["sitemap.xml"])
        self.assertIn(b"noindex,follow", preview[post_path])
        self.assertNotIn(b"BlogPosting", preview[post_path])
