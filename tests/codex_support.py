"""A synthetic 流亡者典籍 site (made-up articles in the site's markup) for the codex index tests."""

from __future__ import annotations

import json

import requests

SITE = "https://devilcatpoe.com/"


def article_page(key: str, title: str, *, kind="流派", classes=None, version="0.5", route="0.5拓荒套路・1.0 不保證適用",
                 title_en="An English Title", lead="一句話的摘要。", aliases=(), tags=(), author="作者甲",
                 date="2026-11-21", review=True, english=True, headline=None, ld=True) -> str:
    ld_doc = {"@context": "https://schema.org", "@type": "Article", "headline": headline or f"{version} {title}",
              "description": lead, "dateModified": date, "author": {"@type": "Person", "name": author}}
    en = f'<link rel="alternate" hreflang="en" href="{SITE}en/{key}">' if english else ""
    parts = [
        "<html><head>", en,
        f'<script type="application/ld+json">{json.dumps(ld_doc, ensure_ascii=False)}</script>' if ld else "",
        '<script type="application/ld+json">{"@type": "BreadcrumbList"}</script>',
        "</head><body><main>",
        '<div class="alert alert-review"><b>審稿中</b></div>' if review else "",
        '<header class="art-head"><div class="art-type">',
        f'<span class="ttag t-build">{kind}</span>',
        f'<span class="art-class">{classes}</span>' if classes else "",
        f'<span class="route-chip art-route">{route}</span>' if route else "",
        "</div>",
        f'<h1><span class="ver-tag">{version}</span>{title}</h1>' if version else f"<h1>{title}</h1>",
        f'<div class="art-en">{title_en}</div>' if title_en else "",
        f'<p class="art-lead">{lead}</p>',
        f'<details class="art-aliases"><summary>也稱作（{len(aliases)}）</summary>{"、".join(aliases)}</details>'
        if aliases else "",
        "</header><section><p>文章內文，不應被存下。</p></section>",
        '<div class="art-foot"><div class="tags">' + "".join(f'<a class="tag" href="../search?q={t}">#{t}</a>' for t in tags)
        + "</div></div></main></body></html>",
    ]
    return "".join(parts)


def class_page(english: str, chinese: str, article_keys: list[str]) -> str:
    rows = "".join(f'<a class="row" href="../{key}"><span class="row-title">{key}</span></a>' for key in article_keys)
    chips = ('<a class="chip" href="class-warrior">戰士</a><a href="../builds/related-elsewhere">related</a>'
             '<a class="row" href="https://other.site/builds/foreign">foreign</a>')
    return f"<html><body><main><h1>{chinese}<small>{english}</small></h1><div class='chips'>{chips}</div>{rows}</main></body></html>"


def listing_page(name: str) -> str:
    return f"<html><body><main><h1>{name}<small>Ritual</small></h1><a href='../builds/leap-slam-titan'>x</a></main></body></html>"


ARTICLES = {
    "starter/route-guide": dict(title="章節流程全攻略", kind="拓荒", version=None, title_en="Campaign Walkthrough",
                                lead="第一章到間章的完整路線。", aliases=("章節流程", "章節攻略", "Campaign"),
                                tags=("開荒", "章節")),
    "builds/leap-slam-titan": dict(title="躍擊泰坦開荒", classes="戰士（泰坦）", aliases=("躍擊", "Leap Slam", "跳斬"),
                                   tags=("流派攻略", "開荒"), title_en="Leap Slam Titan Leveling", date="2026-11-20"),
    "builds/witch-minions": dict(title="女巫召喚開荒", classes="女巫（獄火師）", aliases=("召喚", "骷髏"), tags=("召喚",),
                                 route=None, review=False, date="2026-11-25"),
    "builds/all-classes-relevel": dict(title="全職業重練", classes="全職業通用", aliases=("重練",),
                                       lead="躍擊或法術都行。", date="2026-11-10"),
    "mechanics/armour": dict(title="護甲", kind="解析", version=None, aliases=("護甲", "AR", "Armour"), route=None),
    "builds/witch-blood-mage": dict(title="血法師召死", classes="女巫／血法師", aliases=("召死",), date="2026-11-30"),
    "builds/grenade-leveling": dict(title="榴彈十字弩", classes="傭兵", aliases=("榴彈", "擲彈"), date="2026-11-01"),
    "crafting/corrupt-basics": dict(title="褻瀆詞是什麼", kind="製作", version=None, classes=None, aliases=("褻瀆",),
                                    tags=("製作",), english=False, route=None, author="作者乙"),
}
CLASS_PAGES = {
    "builds/class-warrior": ("Warrior", "戰士", ["builds/leap-slam-titan", "builds/grenade-leveling"]),
    "builds/class-witch": ("Witch", "女巫", ["builds/witch-minions", "builds/witch-blood-mage"]),
    "builds/class-shadow": ("Shadow", "暗影刺客", ["builds/grenade-leveling"]),
    "builds/class-sorceress": ("Sorceress", "女術者", []),
}
OTHER_URLS = ["", "builds/", "authors/someone", "about/how-we-write", "en/builds/leap-slam-titan", "cats/"]


def sitemap(keys) -> str:
    return "<urlset>" + "".join(f"<url><loc>{SITE}{key}</loc></url>" for key in keys) + "</urlset>"


def site_pages() -> dict[str, str]:
    pages = {f"{SITE}{key}": article_page(key, **spec) for key, spec in ARTICLES.items()}
    pages.update({f"{SITE}{key}": class_page(*spec) for key, spec in CLASS_PAGES.items()})
    pages[f"{SITE}leagues/league-ritual"] = listing_page("祭祀")
    keys = [*ARTICLES, *CLASS_PAGES, "leagues/league-ritual", *OTHER_URLS]
    pages[f"{SITE}sitemap.xml"] = sitemap(keys)
    return pages


class CodexSite:
    """A fetcher over fixed pages; a missing page answers 404."""

    def __init__(self, pages: dict[str, str] | None = None) -> None:
        self.pages = site_pages() if pages is None else pages
        self.calls: list[str] = []

    def __call__(self, url: str) -> str:
        self.calls.append(url)
        if url not in self.pages:
            response = requests.Response()
            response.status_code = 404
            raise requests.HTTPError(f"404 for {url}", response=response)
        return self.pages[url]


SMALL_MINIMUMS = {"articles": 3, "builds": 2, "classes": 2}
