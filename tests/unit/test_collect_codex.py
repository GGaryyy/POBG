"""The 流亡者典籍 article index (src/scrapers/collect_codex.py) on a synthetic site (tests/codex_support.py)."""

from __future__ import annotations

import json

import pytest
import requests

from src.scrapers import collect_codex as cc
from tests.codex_support import SITE, SMALL_MINIMUMS, CodexSite, article_page, class_page, site_pages, sitemap

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def small_site(monkeypatch):
    monkeypatch.setattr(cc, "MINIMUMS", SMALL_MINIMUMS)


def by_id(result):
    return {a["id"]: a for a in result["articles"]}


def test_sitemap_keeps_only_chinese_pages_under_the_article_sections():
    urls = cc.page_urls(sitemap(["builds/a", "builds/", "en/builds/a", "authors/x", "about/how-we-write", "starter/b",
                                 "builds/a", "cats/", "leagues/c/extra"]) + "<loc>https://other.site/builds/z</loc>")
    assert urls == [f"{SITE}builds/a", f"{SITE}starter/b"]


def test_an_article_page_gives_its_index_row_and_none_of_its_text():
    row = cc.parse_article(article_page("builds/x", "躍擊泰坦開荒", classes="戰士（泰坦）", aliases=("躍擊", "Leap Slam"),
                                        tags=("開荒", "弓"), headline="0.5 躍擊泰坦開荒（戰士）"), f"{SITE}builds/x")
    assert row == {
        "id": "builds/x", "url": f"{SITE}builds/x", "en_url": f"{SITE}en/builds/x", "section": "builds", "kind": "流派",
        "title": "躍擊泰坦開荒", "title_en": "An English Title", "summary": "一句話的摘要。", "classes": "戰士（泰坦）",
        "game_version": "0.5", "route": "0.5拓荒套路・1.0 不保證適用", "aliases": ["躍擊", "Leap Slam"],
        "tags": ["開荒", "弓"], "author": "作者甲", "date_modified": "2026-11-21", "in_review": True,
    }
    assert "內文" not in json.dumps(row, ensure_ascii=False)


def test_missing_optional_parts_are_none_or_empty():
    row = cc.parse_article(article_page("crafting/y", "褻瀆詞", version=None, route=None, title_en=None, english=False,
                                        review=False, ld=False, lead="頁面上的摘要。"), f"{SITE}crafting/y")
    assert (row["en_url"], row["game_version"], row["route"], row["title_en"], row["classes"]) == (None,) * 5
    # without the site's own description no summary is kept: the lead is a paragraph of the article
    assert (row["title"], row["summary"], row["author"], row["in_review"], row["aliases"]) == (
        "褻瀆詞", None, None, False, [])


def test_a_page_without_the_article_header_is_not_an_article():
    assert cc.parse_article("<html><body><h1>祭祀<small>Ritual</small></h1></body></html>", f"{SITE}leagues/r") is None


def test_an_article_without_a_title_stops_the_run():
    html = "<html><body><header class='art-head'><h1><span class='ver-tag'>0.5</span></h1></header></body></html>"
    with pytest.raises(cc.CodexBuildError, match="without a title"):
        cc.parse_article(html, f"{SITE}builds/z")


def test_a_class_page_names_its_class_and_its_articles():
    html = class_page("Huntress", "女獵人", ["builds/a", "builds/b", "builds/a"])
    assert cc.parse_class_page(html, f"{SITE}builds/class-huntress") == ("Huntress", ["builds/a", "builds/b"])
    with pytest.raises(cc.CodexBuildError, match="English class name"):
        cc.parse_class_page("<main><h1>女獵人</h1></main>", f"{SITE}builds/class-huntress")


def test_collect_joins_the_class_pages_and_skips_what_is_not_an_article():
    site = CodexSite()
    result = cc.collect(site)
    rows = by_id(result)
    assert list(rows) == ["starter/route-guide", "builds/leap-slam-titan", "builds/witch-minions",
                          "builds/all-classes-relevel", "mechanics/armour", "builds/witch-blood-mage",
                          "builds/grenade-leveling", "crafting/corrupt-basics"]
    assert rows["builds/leap-slam-titan"]["class_names_en"] == ["Warrior"]
    assert rows["builds/grenade-leveling"]["class_names_en"] == ["Shadow", "Warrior"]
    assert rows["builds/all-classes-relevel"]["class_names_en"] == []
    assert result["classes"] == ["Shadow", "Sorceress", "Warrior", "Witch"] and result["skipped"] == []
    assert all(r["fetched_at"] for r in rows.values())
    assert not any("/en/" in url or "authors" in url for url in site.calls)


def test_a_missing_page_is_skipped_and_listed():
    pages = site_pages()
    del pages[f"{SITE}crafting/corrupt-basics"]
    result = cc.collect(CodexSite(pages))
    assert result["skipped"] == [f"{SITE}crafting/corrupt-basics"] and len(result["articles"]) == 7


def test_another_http_error_stops_the_run():
    def failing(url):
        response = requests.Response()
        response.status_code = 403
        raise requests.HTTPError("403", response=response)
    with pytest.raises(requests.HTTPError):
        cc.collect(failing)


def test_too_few_articles_writes_nothing(monkeypatch):
    monkeypatch.setattr(cc, "MINIMUMS", {"articles": 10, "builds": 2, "classes": 2})
    with pytest.raises(cc.CodexBuildError, match="8 articles \\(expected at least 10\\)"):
        cc.collect(CodexSite())


def test_write_puts_the_index_and_the_source_note_in_data(tmp_path):
    cc.write(tmp_path, cc.collect(CodexSite()))
    rows = [json.loads(line) for line in (tmp_path / "data/codex/articles.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 8
    note = " ".join((tmp_path / "data/codex/SOURCE.md").read_text(encoding="utf-8").split())
    assert "devilcatpoe.com" in note and "none of the articles' content" in note


def test_broken_json_ld_falls_back_to_the_heading_only():
    html = article_page("builds/x", "標題", lead="頁面摘要。", ld=False).replace(
        "<head>", '<head><script type="application/ld+json">{not json</script>')
    row = cc.parse_article(html, f"{SITE}builds/x")
    assert (row["title"], row["summary"], row["author"]) == ("標題", None, None)


def test_the_command_line_writes_the_index_or_nothing(tmp_path, monkeypatch, capsys):
    site = CodexSite()
    monkeypatch.setattr(cc, "BASE_DIR", tmp_path)
    monkeypatch.setattr(cc, "fetch_html", lambda url, delay: site(url))
    assert cc.main([]) == 0 and "8 articles, 4 classes, 0 pages skipped" in capsys.readouterr().out
    assert (tmp_path / "data/codex/articles.jsonl").exists()
    monkeypatch.setattr(cc, "fetch_html", lambda url, delay: CodexSite({})(url))
    assert cc.main([]) == 1 and "nothing written" in capsys.readouterr().err


def test_links_off_the_site_are_not_kept():
    html = article_page("builds/x", "標題", english=False).replace(
        "<head>", '<head><link rel="alternate" hreflang="en" href="https://evil.example/en/builds/x">')
    assert cc.parse_article(html, f"{SITE}builds/x")["en_url"] is None
    relative = article_page("builds/x", "標題", english=False).replace(
        "<head>", '<head><link rel="alternate" hreflang="en" href="../en/builds/x">')
    assert cc.parse_article(relative, f"{SITE}builds/x")["en_url"] == f"{SITE}en/builds/x"
    assert cc.page_urls(sitemap(["builds/a"]).replace("https://", "http://")) == []


def test_a_class_page_keeps_only_its_own_article_list():
    html = class_page("Warrior", "戰士", ["builds/a"])
    assert cc.parse_class_page(html, f"{SITE}builds/class-warrior") == ("Warrior", ["builds/a"])


def test_the_same_page_with_and_without_a_slash_is_read_once():
    assert cc.page_urls(sitemap(["builds/a", "builds/a/"])) == [f"{SITE}builds/a"]


def test_a_sitemap_past_the_page_cap_stops_before_any_page_is_read(monkeypatch):
    monkeypatch.setattr(cc, "MAX_PAGES", 3)
    site = CodexSite()
    with pytest.raises(cc.CodexBuildError, match="more than 3"):
        cc.collect(site)
    assert site.calls == [f"{SITE}sitemap.xml"]


def test_long_values_are_cut():
    html = article_page("builds/x", "長" * 300, lead="字" * 500, aliases=("別" * 90,))
    row = cc.parse_article(html, f"{SITE}builds/x")
    assert (len(row["title"]), len(row["summary"]), len(row["aliases"][0])) == (cc.MAX_TITLE, cc.MAX_SUMMARY, cc.MAX_LABEL)
