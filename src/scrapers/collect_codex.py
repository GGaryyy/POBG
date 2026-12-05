"""
collect_codex.py — An index of the articles on 流亡者典籍 (Exile's Codex, https://devilcatpoe.com/) by
惡魔貓 (DevilCat) and its authors: what each article is, never what it says.

    python -m src.scrapers.collect_codex

The site states no licence for its content, so only an index is kept: title, the site's own one-line
summary, the classes and game version it is written for, its aliases and tags, author, date and links.
No paragraphs, tables, images or PoB codes. An AI client that compares a build with an article reads
the page itself, at answer time.

Reads the sitemap (robots.txt: Allow /), then each Chinese page under the article sections once
(about 55 requests at the polite delay, at most MAX_PAGES). A page is an article when it has the article header; the
class pages (builds/class-*) list which articles belong to which class, and give the class's
English name. Writes data/codex/articles.jsonl and data/codex/SOURCE.md. Nothing is written when
the result is below the minimums.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup, Tag

from src.catalog.spec import load_spec
from src.scrapers.common import atomic_write_text, clean_text, fetch_html, now_iso, write_jsonl

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent.parent
SITE = "https://devilcatpoe.com/"
SITE_HOST = "devilcatpoe.com"
SITEMAP_URL = SITE + "sitemap.xml"
SITE_NAME = "流亡者典籍"
SITE_NAME_EN = "Exile's Codex"
SITE_AUTHOR = "惡魔貓 (DevilCat)"
SECTIONS = ("starter", "builds", "crafting", "mechanics", "leagues")     # the article sections, in the site's menu order
CLASS_PAGE_PREFIX = "class-"
ARTICLES_FILE = Path("data") / "codex" / "articles.jsonl"
SOURCE_FILE = Path("data") / "codex" / "SOURCE.md"
MINIMUMS = {"articles": 20, "builds": 5, "classes": 6}        # below these the site changed shape: nothing is written
MAX_PAGES = 120                    # pages read per update (about 55 in 2026-12): a tool call stays under about two minutes
MAX_TITLE = 120                    # the index keeps labels, never text: longer values are cut
MAX_SUMMARY = 200
MAX_LABEL = 40
ALIAS_SEPARATORS = re.compile(r"[、,，]")
LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
SOURCE_TEXT = f"""# {SITE_NAME} ({SITE_NAME_EN}) — article index

Source: {SITE} by {SITE_AUTHOR} and the site's authors.

This folder holds an index of the site's articles, written by `src/scrapers/collect_codex.py`
(`update_data` scope `codex`): titles, the site's one-line summaries, the classes and game version
each article is written for, aliases, tags, authors, dates and links. It holds none of the articles'
content. POBG uses it to point players to the articles and to find the article a build is compared
with; the comparison reads the page itself, at answer time.
"""

Fetcher = Callable[[str], str]


class CodexBuildError(Exception):
    """The site did not give a usable index; nothing is written."""


# ---------------------------------------------------------------------------
# PARSING
# ---------------------------------------------------------------------------


def page_urls(sitemap: str) -> list[str]:
    """The Chinese pages under the article sections, in sitemap order (English pages, section front
    pages, author and about pages left out)."""
    out, seen = [], set()
    for url in LOC.findall(sitemap):
        parsed = urlparse(url)
        parts = [p for p in parsed.path.split("/") if p]
        if _on_site(url) and len(parts) == 2 and parts[0] in SECTIONS and page_key(url) not in seen:
            seen.add(page_key(url))
            out.append(SITE + page_key(url))
    return out


def _on_site(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme == "https" and parsed.hostname == SITE_HOST


def page_key(url: str) -> str:
    """'https://devilcatpoe.com/builds/x' -> 'builds/x'."""
    return "/".join(p for p in urlparse(url).path.split("/") if p)


def parse_article(html: str, url: str) -> dict | None:
    """The index row of one article page, or None when the page is not an article (no article header)."""
    soup = BeautifulSoup(html, "html.parser")
    head = soup.select_one("header.art-head")
    if head is None:
        return None
    ld = _article_ld(soup)
    h1 = head.find("h1")
    version = _text(h1.select_one(".ver-tag")) if h1 else None
    if h1 is not None:
        for tag in h1.select(".ver-tag"):
            tag.decompose()
    title = _text(h1) or clean_text(ld.get("headline") or "")      # the headline repeats the version and classes
    if not title:
        raise CodexBuildError(f"{url}: an article without a title")
    aliases = head.select_one(".art-aliases")
    if aliases is not None and aliases.summary is not None:
        aliases.summary.decompose()
    author = ld.get("author") if isinstance(ld.get("author"), dict) else {}
    en_link = soup.find("link", rel="alternate", hreflang="en")
    en_url = urljoin(url, en_link.get("href") or "") if en_link else None
    return {
        "id": page_key(url), "url": url, "en_url": en_url if en_url and _on_site(en_url) else None,
        "section": page_key(url).split("/")[0], "kind": _cut(_text(head.select_one(".ttag")), MAX_LABEL),
        "title": _cut(title, MAX_TITLE), "title_en": _cut(_text(head.select_one(".art-en")), MAX_TITLE),
        # the site's own one-line description only: never a paragraph of the article
        "summary": _cut(clean_text(ld.get("description") or ""), MAX_SUMMARY) or None,
        "classes": _cut(_text(head.select_one(".art-class")), MAX_TITLE), "game_version": _cut(version, MAX_LABEL),
        "route": _cut(_text(head.select_one(".art-route")), MAX_LABEL),
        "aliases": [_cut(a, MAX_LABEL) for a in (clean_text(x) for x in ALIAS_SEPARATORS.split(_text(aliases) or "")) if a],
        "tags": [_cut(t.lstrip("#"), MAX_LABEL) for t in (_text(a) for a in soup.select(".art-foot .tags a.tag")) if t],
        "author": _cut(clean_text(author.get("name") or ""), MAX_LABEL) or None,
        "date_modified": _cut(str(ld["dateModified"]), MAX_LABEL) if ld.get("dateModified") else None,
        "in_review": soup.select_one(".alert-review") is not None,
    }


def parse_class_page(html: str, url: str) -> tuple[str, list[str]]:
    """(English class name, keys of the articles the page lists) of one builds/class-* page."""
    soup = BeautifulSoup(html, "html.parser")
    small = soup.select_one("h1 small")
    name = _text(small)
    if not name:
        raise CodexBuildError(f"{url}: a class page without an English class name")
    keys = []
    for link in soup.select("main a.row[href]"):          # the page's article list, not other links
        target = urljoin(url, link["href"])
        key = page_key(target)
        if (_on_site(target) and key.startswith("builds/") and not key.split("/")[1].startswith(CLASS_PAGE_PREFIX)
                and key not in keys):
            keys.append(key)
    return name, keys


def _article_ld(soup: BeautifulSoup) -> dict:
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            doc = json.loads(script.string or "")
        except ValueError:
            continue
        if isinstance(doc, dict) and doc.get("@type") == "Article":
            return doc
    return {}


def _cut(text: str | None, limit: int) -> str | None:
    return text[:limit] if text else text


def _text(node: Tag | None) -> str | None:
    if node is None:
        return None
    return clean_text(node.get_text(" ", strip=True)) or None


# ---------------------------------------------------------------------------
# COLLECTING AND WRITING
# ---------------------------------------------------------------------------


def collect(fetch: Fetcher) -> dict:
    """{"articles", "skipped"}: every article's row, with `class_names_en` from the class pages.
    A page that answers 404 is skipped and listed; any other failure stops the run."""
    urls = page_urls(fetch(SITEMAP_URL))
    if len(urls) > MAX_PAGES:
        raise CodexBuildError(f"the sitemap lists {len(urls)} pages, more than {MAX_PAGES}: raise MAX_PAGES after "
                              "checking the site")
    articles, skipped, classes = [], [], {}
    for url in urls:
        try:
            html = fetch(url)
        except requests.HTTPError as exc:
            if getattr(exc.response, "status_code", None) != 404:
                raise
            skipped.append(url)
            continue
        if page_key(url).split("/")[1].startswith(CLASS_PAGE_PREFIX):
            name, keys = parse_class_page(html, url)
            classes[name] = keys
            continue
        row = parse_article(html, url)
        if row is not None:
            articles.append(row)
    fetched_at = now_iso()
    for row in articles:
        row["class_names_en"] = sorted(name for name, keys in classes.items() if row["id"] in keys)
        row["fetched_at"] = fetched_at
    check(articles, classes)
    return {"articles": articles, "skipped": skipped, "classes": sorted(classes)}


def check(articles: list[dict], classes: dict) -> None:
    counts = {"articles": len(articles), "builds": sum(1 for a in articles if a["section"] == "builds"),
              "classes": len(classes)}
    problems = [f"{counts[name]} {name} (expected at least {least})" for name, least in MINIMUMS.items()
                if counts[name] < least]
    if problems:
        raise CodexBuildError("the site did not give a usable index: " + "; ".join(problems))


def write(base_dir: Path, result: dict) -> None:
    write_jsonl(base_dir / ARTICLES_FILE, result["articles"])
    atomic_write_text(base_dir / SOURCE_FILE, SOURCE_TEXT)


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(description=f"Index the articles of {SITE}.").parse_args(argv)
    delay = load_spec().raw["robots"]["polite_delay_seconds"]
    try:
        result = collect(lambda url: fetch_html(url, delay=delay))
    except (CodexBuildError, requests.RequestException) as exc:
        print(f"nothing written: {exc}", file=sys.stderr)
        return 1
    write(BASE_DIR, result)
    print(f"{len(result['articles'])} articles, {len(result['classes'])} classes, {len(result['skipped'])} pages skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
