#!/usr/bin/env python3
"""Build the checked-in Pages artifact and a separate review preview."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
PREVIEW = ROOT / ".preview"
sys.path.insert(0, str(ROOT / "vendor"))

from ipe_web_kit import ASSETS, journal, langswitch, languages, seo
from ipe_web_kit.seo import esc

DOMAIN = (ROOT / "CNAME").read_text(encoding="utf-8").strip()
BASE = f"https://{DOMAIN}"
CONTACT = "ipe.haven@gmail.com"
PAGES = ("", "play", "journal", "privacy", "terms")
HOME_SCREENS = (("packing-preview.webp", ""), ("camp-preview.webp", ""))
EN_HOME_SCREENS = (
    ("packing-preview-en.webp", "Camping gear fitted into every cell of a 4×4 trunk grid"),
    ("camp-preview-en.webp", "A tent and lit fire pit at an autumn forest campsite"),
)


def route(lang, page=""):
    prefix = "" if lang == languages.DEFAULT else lang + "/"
    return "/" + prefix + (page + "/" if page else "")


def variants(page):
    return {lang: BASE + route(lang, page) for lang in languages.SUPPORTED}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def page_link(lang, labels, page, current):
    active = ' aria-current="page"' if current == page else ""
    return f'<a href="{route(lang, page)}"{active}>{esc(labels[page])}</a>'


def header(lang, page, copy, assets):
    nav = copy["nav"]
    links = "".join(page_link(lang, nav, name, page) for name in ("", "journal", "play"))
    select = langswitch.select_html(lang, lambda code: route(code, page))
    return f"""<header class="site-header">
  <div class="wrap topbar">
    <a class="brand" href="{route(lang)}">
      <img src="{assets['icon.webp']}" width="38" height="38" alt="">
      <span>{esc(copy["brand"])}</span>
    </a>
    <nav class="desktop-nav" aria-label="{esc(nav["menu"])}">{links}</nav>
    <div class="header-controls">
      {select}
      <details class="mobile-nav">
        <summary><span class="menu-icon" aria-hidden="true"></span><span class="sr-only">{esc(nav["menu"])}</span></summary>
        <nav aria-label="{esc(nav["menu"])}">{links}</nav>
      </details>
    </div>
  </div>
</header>"""


def footer(lang, page, copy):
    nav = copy["nav"]
    studio = "https://ipe.rest/" if lang == "en" else f"https://ipe.rest/?lang={lang}"
    links = "".join(page_link(lang, nav, name, page) for name in ("journal", "privacy", "terms"))
    return f"""<footer class="site-footer">
  <div class="wrap footer-row">
    <a class="studio" href="{studio}">ipe Studio</a>
    <nav aria-label="{esc(nav["footer"])}">{links}</nav>
  </div>
</footer>"""


def art(assets, name, alt, width, height, loading="lazy"):
    priority = ' fetchpriority="high"' if loading == "eager" else ""
    return (
        f'<img src="{assets[name]}" alt="{esc(alt)}" width="{width}" height="{height}"'
        f' loading="{loading}"{priority} decoding="async">'
    )


def campfire(assets, loading="lazy"):
    return art(assets, "campfire.webp", "", 1536, 1024, loading)


def home(lang, copy, assets):
    content = copy["home"]
    features = "".join(
        f'<li><span class="feature-mark {kind}" aria-hidden="true"></span>'
        f'<h3>{esc(title)}</h3><p>{esc(body)}</p></li>'
        for kind, (title, body) in zip(("grid", "fire", "coin"), content["features"])
    )
    images = EN_HOME_SCREENS if lang == "en" else HOME_SCREENS
    screens = "".join(
        f'<figure class="snapshot">{art(assets, name, alt, 450, 975)}'
        f'<figcaption>{esc(caption)}</figcaption></figure>'
        for (name, alt), caption in zip(images, content["screens"])
    )
    return f"""<section class="wrap hero">
  <div class="hero-copy">
    <p class="eyebrow">{esc(copy["genre"])}</p>
    <h1>{esc(copy["brand"])}</h1>
    <p class="tagline">{esc(content["tagline"])}</p>
    <p class="hero-description">{esc(content["description"])}</p>
    <div class="actions">
      <a class="primary" href="{route(lang, "play")}">{esc(copy["nav"]["play"])}</a>
      <a class="text-link" href="{route(lang, "journal")}">{esc(copy["nav"]["journal"])}</a>
    </div>
    <p class="pricing">{esc(content["pricing"])}</p>
  </div>
  <div class="hero-art">
    {campfire(assets, "eager")}
    <div class="embers" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
  </div>
</section>
<section class="daylight">
  <div class="wrap field-guide">
    <div>
      <h2>{esc(content["features_title"])}</h2>
      <ul class="features">{features}</ul>
    </div>
    <div class="snapshots">{screens}</div>
  </div>
</section>"""


def detail(title, description, body, kind="", *, publication=""):
    return f"""<article class="wrap document {kind}">
  <header class="document-header">
    <h1>{esc(title)}</h1>
    <p>{esc(description)}</p>{publication}
  </header>
  {body}
</article>"""


def play(copy, assets):
    stores = "".join(f"<li>{store}</li>" for store in ("App Store", "Google Play"))
    return detail(copy["coming"], copy["play"], f"""<div class="release">
  <ul class="stores">{stores}</ul>
  <figure class="release-art">{campfire(assets, "eager")}</figure>
</div>""", "play")


def policy(copy, page):
    content = copy[page]
    sections = "".join(
        f'<section><h2>{esc(title)}</h2><p>{esc(body)}</p></section>'
        for title, body in content["sections"]
    )
    if page == "privacy":
        sections += (
            '<div class="provider-links"><a href="https://www.apple.com/legal/privacy/">Apple</a>'
            '<a href="https://policies.google.com/privacy">Google</a>'
            '<a href="https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection">'
            'GitHub Pages</a></div>'
        )
    sections += (
        f'<section><h2>{esc(copy["contact"])}</h2>'
        f'<p><a href="mailto:{CONTACT}">{CONTACT}</a></p></section>'
    )
    return detail(copy["nav"][page], content["description"], f'<div class="prose">{sections}</div>')


def post_editions(slug, post):
    return {
        lang: {**edition, "url": BASE + route(lang, "journal/" + slug)}
        for lang, edition in post["editions"].items()
    }


def published_at(post):
    if "date" in post and "time" in post:
        return f'{post["date"]}T{post["time"]}:00+09:00'
    return None


def publication_time(post):
    timestamp = published_at(post)
    if timestamp is None:
        return ""
    date = post["date"].replace("-", ".")
    label = f'{date} {post["time"]} KST'
    return f'<p><small><time datetime="{esc(timestamp)}">{esc(label)}</time></small></p>'


def journal_index(lang, copy, posts, assets):
    cards = []
    for slug, post in posts.items():
        edition = post["editions"][lang]
        thumbnail = art(assets, post["image"], "", 450, post.get("image_height", 975))
        cards.append(
            f'<li><a href="{route(lang, "journal/" + slug)}">'
            f'{thumbnail}'
            f'<div><h2>{esc(edition["title"])}</h2><p>{esc(edition["summary"])}</p>'
            f'{publication_time(post)}</div></a></li>'
        )
    body = '<ul class="post-list">' + "".join(cards) + '</ul>' if cards else (
        f'<div class="journal-empty"><p>{esc(copy["journal"]["empty"])}</p></div>'
    )
    return detail(copy["nav"]["journal"], copy["journal"]["description"], body)


def journal_post(lang, post, assets):
    edition = post["editions"][lang]
    prose = "".join(f'<p>{esc(paragraph)}</p>' for paragraph in edition["body"])
    image = art(assets, post["image"], edition["alt"], 450, post.get("image_height", 975), "eager")
    sources = "".join(
        f'<li><a href="{esc(source["url"])}">{esc(source["label"])}</a></li>'
        for source in post.get("sources", [])
    )
    references = f"<ul>{sources}</ul>" if sources else ""
    return detail(
        edition["title"], edition["summary"],
        f'<div class="prose post"><figure>{image}</figure>{prose}{references}</div>',
        publication=publication_time(post),
    )


def game_data(lang, copy):
    return {
        "@context": "https://schema.org",
        "@type": ["VideoGame", "MobileApplication"],
        "@id": BASE + "/#game",
        "name": copy["brand"],
        "alternateName": ["트렁크 캠핑", "Tentrunk - Camping Pack Puzzle"],
        "description": copy["home"]["description"],
        "url": BASE + route(lang),
        "inLanguage": lang,
        "applicationCategory": "GameApplication",
        "operatingSystem": ["iOS", "Android"],
        "genre": ["Puzzle", "Casual"],
        "publisher": seo.org_ref(),
    }


def render(lang, page, copy, title, description, body, assets, structured=None, noindex=False):
    urls = variants(page)
    brand = "Tentrunk - Camping Pack Puzzle"
    headline = title if page == "" else f'{title} · {copy["brand"]}'
    entry = " data-language-entry" if lang == languages.DEFAULT else ""
    indexing = '<meta name="robots" content="noindex,follow">' if noindex else (
        f'<link rel="canonical" href="{urls[lang]}">\n  '
        + seo.alternate_links(urls, x_default=urls[languages.DEFAULT])
    )
    desc = esc(seo.meta_desc(description))
    metadata = f"  {seo.jsonld_script(structured)}\n" if structured else ""
    return f"""<!doctype html>
<html lang="{lang}"{entry}>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="description" content="{desc}">
  <meta name="theme-color" content="#10161f">
  <meta property="og:type" content="{'article' if page.startswith('journal/') else 'website'}">
  <meta property="og:site_name" content="{brand}">
  <meta property="og:title" content="{esc(headline)}">
  <meta property="og:description" content="{desc}">
  <meta property="og:url" content="{urls[lang]}">
  <meta property="og:image" content="{BASE + assets['campfire.webp']}">
  <meta name="twitter:card" content="summary_large_image">
  <title>{esc(headline)}</title>
  {indexing}
  <link rel="icon" type="image/webp" href="{assets['icon.webp']}">
  <link rel="stylesheet" href="{assets['tentrunk.css']}">
{metadata}  {langswitch.script({"js": assets["ipe-lang.js"]})}
  <script src="{assets['language.js']}" defer></script>
</head>
<body>
  {header(lang, page, copy, assets)}
  <main>{body}</main>
  {footer(lang, page, copy)}
</body>
</html>
"""


def expected_files(preview=False):
    copies = {lang: read_json(ROOT / "content" / f"{lang}.json") for lang in languages.SUPPORTED}
    posts = {path.stem: read_json(path) for path in sorted((ROOT / "content/journal").glob("*.json"))}
    posts = dict(sorted(posts.items(), key=lambda item: published_at(item[1]) or "", reverse=True))
    editions = {slug: post_editions(slug, post) for slug, post in posts.items()}
    approved = journal.publishable(editions)
    visible = posts if preview else {slug: posts[slug] for slug in approved}
    names = {"language.js", "tentrunk.css", "campfire.webp", "icon.webp"}
    names.update(name for name, _ in HOME_SCREENS + EN_HOME_SCREENS)
    names.update(post["image"] for post in visible.values())
    loaded = {name: (ROOT / "assets" / name).read_bytes() for name in names}
    loaded["ipe-lang.js"] = (ASSETS / "ipe-lang.js").read_bytes()
    files = {f"assets/{name}": data for name, data in loaded.items()}
    assets = {name: f"/assets/{name}?v={hashlib.sha256(data).hexdigest()[:12]}" for name, data in loaded.items()}

    for lang, copy in copies.items():
        nav = copy["nav"]
        headline = "Tentrunk - Camping Pack Puzzle" if lang == "en" else f'{copy["brand"]} · {copy["genre"]}'
        pages = {
            "": (headline, copy["home"]["description"], home(lang, copy, assets)),
            "play": (copy["coming"], copy["play"], play(copy, assets)),
            "journal": (nav["journal"], copy["journal"]["description"], journal_index(lang, copy, visible, assets)),
            "privacy": (nav["privacy"], copy["privacy"]["description"], policy(copy, "privacy")),
            "terms": (nav["terms"], copy["terms"]["description"], policy(copy, "terms")),
        }
        for page, (title, description, body) in pages.items():
            files[route(lang, page)[1:] + "index.html"] = render(
                lang, page, copy, title, description, body, assets,
                game_data(lang, copy) if page == "" else None, noindex=preview,
            ).encode()
        for slug, post in visible.items():
            page = "journal/" + slug
            edition = post["editions"][lang]
            structured = None
            if slug in approved:
                structured = journal.blogposting(
                    editions[slug], lang, description=edition["summary"],
                    date_published=published_at(post), publisher=seo.org_ref(),
                    image=BASE + assets[post["image"]],
                )
            files[route(lang, page)[1:] + "index.html"] = render(
                lang, page, copy, edition["title"], edition["summary"],
                journal_post(lang, post, assets), assets, structured, noindex=preview,
            ).encode()

    sitemap_entries = [
        journal.sitemap_entry({lang: {"url": url} for lang, url in variants(page).items()})
        for page in PAGES
    ] + [journal.sitemap_entry(editions[slug], lastmod=posts[slug].get("date")) for slug in approved]
    files["sitemap.xml"] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">\n'
        + "\n".join(sitemap_entries) + "\n</urlset>\n"
    ).encode()
    robots = "Disallow: /" if preview else f"Allow: /\nSitemap: {BASE}/sitemap.xml"
    files["robots.txt"] = f"User-agent: *\n{robots}\n".encode()
    files["CNAME"] = f"{DOMAIN}\n".encode()
    files[".nojekyll"] = b""
    files["llms.txt"] = f"""# Tentrunk - Camping Pack Puzzle / 트렁크 캠핑

> {copies['en']['home']['description']}

- [Game overview]({BASE}/)
- [Release and stores]({BASE}/play/)
- [Development journal]({BASE}/journal/)
- [Privacy policy]({BASE}/privacy/)
- [Terms of use]({BASE}/terms/)
""".encode()
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--preview-journal", action="store_true")
    args = parser.parse_args()
    output = PREVIEW if args.preview_journal else PUBLIC
    files = expected_files(preview=args.preview_journal)
    stale = {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()} - files.keys()
    if args.check:
        for name, data in files.items():
            path = output / name
            if not path.is_file() or path.read_bytes() != data:
                stale.add(name)
        for name in sorted(stale):
            print(f"생성물 불일치 {name}", file=sys.stderr)
        if stale:
            return 1
    else:
        for name, data in files.items():
            path = output / name
            path.parent.mkdir(parents=True, exist_ok=True)
            if not path.is_file() or path.read_bytes() != data:
                path.write_bytes(data)
        for name in stale:
            (output / name).unlink()
    print(f"{output.name}/ 파일 {len(files)}개 {'검증' if args.check else '생성'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
