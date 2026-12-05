"""
mcp_server.py — the POBG MCP server: Path of Exile 2 lookup, build and data tools over stdio.

    python -m src.tools.mcp_server

Any MCP client can start it (docs/clients.md); the Claude Code plugin manifest
registers it as "pobg". The lookup and build tools answer from local data and return
poe2db source URLs. Three tools can reach the network: `refresh_gem` (one gem page),
`update_data` (one data set, a bounded number of pages) and `data_status` when asked to check
the live sites.
`verify_build` plus the `build_guide` prompt (or the `build_workflow` tool, for clients without
prompt support) are the cited-build workflow.
"""

from __future__ import annotations

import functools
import threading

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from src import __version__
from src.tools.build_tools import BuildTools
from src.tools.build_workflow import (
    SERVER_INSTRUCTIONS,
    build_guide_text,
    build_workflow_text,
    status_prompt_text,
    update_prompt_text,
)
from src.tools.lookup import LookupFailed, LookupService, answer_lang
from src.tools.maintenance import DEFAULT_MAX_GEMS, DataMaintenance

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

SERVER_NAME = "pobg"
INSTRUCTIONS = SERVER_INSTRUCTIONS
# Hints for clients: refresh_gem and update_data fetch from the sources and replace stored records
# (a destructive update in MCP terms); data_status only reads, but can probe the live sites.
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
READ_ONLY_NETWORK = ToolAnnotations(read_only_hint=True, open_world_hint=True)
NETWORK_WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True,
                                open_world_hint=True)
# the Path of Building check writes only POBG's own config folder (settings, a downloaded wrapper)
LOCAL_SETTING = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True,
                                open_world_hint=False)
POB_RUN = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True)

server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS, version=__version__)
_service: LookupService | None = None
_tools: BuildTools | None = None
_service_lock = threading.Lock()


def service() -> LookupService:
    """Load the data once, on first use (tools run in worker threads, hence the lock)."""
    global _service
    with _service_lock:
        if _service is None:
            _service = LookupService()
    return _service


def build_tools() -> BuildTools:
    """Build helpers bound to the current lookup service."""
    global _tools
    lookup = service()
    with _service_lock:
        if _tools is None or _tools.lookup is not lookup:
            _tools = BuildTools(lookup)
    return _tools


def maintenance() -> DataMaintenance:
    """Bound to the loaded service's folder when there is one. Status must work even when the
    data cannot be loaded, so this never loads it."""
    with _service_lock:
        current = _service
    if current is None:
        return DataMaintenance()
    return DataMaintenance(current.base_dir, current.spec, current.graph_path)


def _reload_service() -> None:
    """After an update: later calls in this session answer from the new files."""
    global _service
    with _service_lock:
        current = _service
    if current is None:
        return
    try:    # built outside the lock: loading takes about a second and must not block other tools
        fresh = LookupService(base_dir=current.base_dir, spec=current.spec, graph_path=current.graph_path)
    except (ValueError, OSError) as exc:
        raise ToolError(f"the data was updated, but reloading it failed ({exc}); restart the server") from exc
    with _service_lock:
        _service = fresh


def _user_errors(fn):
    """Turn lookup errors into ToolError so their message (hints included) reaches the model."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except LookupFailed as exc:
            raise ToolError(str(exc)) from exc
    return wrapper


# ---------------------------------------------------------------------------
# TOOLS
# ---------------------------------------------------------------------------


@server.tool(title="Find a gem, passive or term by name", annotations=READ_ONLY)
@_user_errors
def lookup_entity(query: str, kind: str | None = None, limit: int = 5) -> dict:
    """Resolve a name (English or 繁體中文) to its slug, kind and poe2db URLs: a gem, passive node,
    glossary term, item base or unique, campaign area, quest or boss, or currency item. kind filters
    to one of: skill_gem, spirit_gem, support_gem, passive_keystone, passive_notable,
    passive_ascendancy, keyword, item_base, item_unique, campaign_area, campaign_quest,
    campaign_boss, currency. Matches are exact, then prefix, then substring."""
    return service().lookup_entity(query, kind=kind, limit=limit)


@server.tool(title="Gem record", annotations=READ_ONLY)
@_user_errors
def get_gem(slug_or_name: str) -> dict:
    """Full record of one gem: tier, tags, cost, requirements, per-level effects, quality,
    hidden stats, glossary terms, supports (for skills) or supported skills (for supports),
    plus poe2db sources with fetched_at."""
    return service().get_gem(slug_or_name)


@server.tool(title="Passive node record", annotations=READ_ONLY)
@_user_errors
def get_passive(slug_or_id: str) -> dict:
    """One passive node by poe2db slug, tree id or name: type, stats (en + zh-TW), ascendancy,
    class start, glossary terms, neighbouring nodes and its source (poe2db page or PoB2 tree)."""
    return service().get_passive(slug_or_id)


@server.tool(title="Passives that give a stat", annotations=READ_ONLY)
@_user_errors
def passives_with_stat(query: str, lang: str | None = None, kind: str | None = None,
                       include_without_page: bool = False, limit: int = 50, main_skill: str | None = None) -> dict:
    """Which passive nodes give a stat, e.g. "attack speed", "critical hit chance", "攻擊速度".
    Results are grouped by stat family; nodes with a poe2db page are listed first, small /
    attribute nodes (PoB2 data) are summarised unless include_without_page is true.
    kind narrows to increased, reduced, more, less, flat, flat_percent, chance, of, ...; when no
    stat has that kind the result lists `available_kinds`. At most 100 nodes per list.
    main_skill (a skill gem) adds `fit` to each node: whether its line can raise that skill's
    damage (fits, not_for_this_skill, no_damage_of_this_type: the skill deals none of that type
    by itself, cannot_judge)."""
    result = service().passives_with_stat(query, lang=lang, kind=kind,
                                          include_without_page=include_without_page, limit=limit)
    return build_tools().fit_marks(result, main_skill, "passives") if main_skill else result


@server.tool(title="Glossary explanation", annotations=READ_ONLY)
@_user_errors
def explain_keyword(query: str, lang: str | None = None) -> dict:
    """Official glossary explanation of a game term (slug like "Critical_Hits", or a name in
    English / 繁體中文), related terms, and which gems and passives mention it."""
    return service().explain_keyword(query, lang=lang)


@server.tool(title="Filter gems", annotations=READ_ONLY)
@_user_errors
def gems_by(tag: str | None = None, tier: int | None = None, class_name: str | None = None,
            weapon: str | None = None, kind: str | None = None, limit: int = 50,
            text: str | None = None, max_level: int | None = None) -> dict:
    """Filter gems by tag (e.g. "Fire", "Minions"), tier, gemcutting class (e.g. "Witch" or the
    group label "Occult"), required weapon (substring), kind (skill_gem, spirit_gem,
    support_gem) and/or text (English substring of the name, description or stat lines, e.g.
    "rage"). At least one filter is required. max_level (a character level, e.g. a campaign
    stage's level) keeps only gems that can be had by then; each gem then has `from_level`."""
    tools = build_tools()
    return tools.lookup.gems_by(tag=tag, tier=tier, class_name=class_name, weapon=weapon, kind=kind, limit=limit,
                                text=text, max_level=max_level,
                                earliest=tools.campaign.earliest_level if max_level is not None else None)


@server.tool(title="Support gems for a skill", annotations=READ_ONLY)
@_user_errors
def supports_for(skill: str, tag: str | None = None, limit: int = 50, max_level: int | None = None) -> dict:
    """Every support gem that can support a skill or spirit gem (name in English or 繁體中文),
    lowest tier first, optionally narrowed by tag. `total` counts all of them. max_level (a
    character level) keeps only supports whose tier drops by then (`from_level` on each)."""
    return build_tools().supports_for(skill, tag=tag, limit=limit, max_level=max_level)


@server.tool(title="Ladder reference builds", annotations=READ_ONLY)
@_user_errors
def reference_builds(class_name: str | None = None, main_skill: str | None = None, limit: int = 5,
                     lang: str | None = None) -> dict:
    """What ladder characters run, from the local poe.ninja snapshot: top builds (class, main
    skill, rank, gems, keystones; no character names) and the most common main skills, other
    gems and keystones among the matches. Filter by class_name and/or main_skill; when nothing
    matches, `available_classes` lists the class names in the snapshot."""
    return build_tools().reference_builds(class_name=class_name, main_skill=main_skill, limit=limit, lang=lang)


@server.tool(title="流亡者典籍 articles", annotations=READ_ONLY)
@_user_errors
def codex_guides(topic: str | None = None, class_name: str | None = None, main_skill: str | None = None,
                 section: str | None = None, limit: int = 5, lang: str | None = None) -> dict:
    """Articles of 流亡者典籍 (Exile's Codex, devilcatpoe.com) by 惡魔貓 (DevilCat) and its authors, from a
    local index (titles, classes, game version, links; not their content). Use it for what the data
    does not hold (campaign routes, boss fights, crafting steps, league mechanics, loot filters):
    point the player to the article instead of guessing. After a build is verified, class_name and
    main_skill (section "builds") find an article to compare it with: read the page yourself and say
    what differs. topic: short words in either language; section: starter, builds, crafting,
    mechanics or leagues. Articles are the authors' experience, never facts for verify_build."""
    return build_tools().codex.guides(topic=topic, class_name=class_name, main_skill=main_skill, section=section,
                                      limit=limit, lang=lang)


@server.tool(title="Verify a draft build", annotations=READ_ONLY)
@_user_errors
def verify_build(gems: list[str] | None = None, passives: list[str] | None = None,
                 lang: str | None = None, items: list[str] | None = None,
                 affixes: list[str] | None = None, detail: str = "full",
                 character_level: int | None = None, main_skill: str | None = None) -> dict:
    """Check every gem, passive and item name of a draft build against local poe2db data. Exact
    matches (English, 繁體中文, slug or tree id) come back under `verified` with a `cite` number;
    the rest under `unverified` with suggestions. `affixes`: "item: modifier", the whole modifier
    as modifiers_for shows it, numbers optional ("Rings: +#% to Fire Resistance"). A part of a
    modifier is not verified. Per item at most 3 prefixes and 3 suffixes, one modifier per family.
    End the answer with `sources_markdown` (lang: en or zh-tw), unchanged. At most 40 entries per
    list (60 affixes), 120 characters each; one call per build. detail "brief": names and cite
    numbers only. character_level moves what cannot be had yet to `too_early`. `skill_fit`
    (main_skill, or the first skill gem): whether each passive and modifier can raise that
    skill's damage, from its tags, weapon and the build's damage types; replace what is in
    `replace`, check what is `partly`."""
    result = build_tools().verify_build(gems=gems, passives=passives, lang=lang, items=items, affixes=affixes,
                                        detail=detail, character_level=character_level, main_skill=main_skill)
    result.pop("sources", None)        # the same rows as sources_markdown; kept out of the tool output for size
    return result


@server.tool(title="Passive tree route and point cost", annotations=READ_ONLY)
@_user_errors
def path_to(class_name: str, targets: list[str], ascendancy: str | None = None, lang: str | None = None,
            by_stage: bool = False) -> dict:
    """Which passive nodes to allocate, in order, to reach `targets` (passive names in English or
    繁體中文, slugs or tree ids; at most 40) from a class start, and what it costs. `class_name` is
    a class or ascendancy (English or 繁體中文). Returns `points` used against the limits (123
    passive, 8 ascendancy), the ordered `path` with each node's stats, `stat_totals` for the whole
    route, per-target `points_alone` / `added_points`, plus `unverified` and `unreachable`
    targets. The route is a good approximation, not a guaranteed minimum. by_stage=true takes the
    targets in the order listed (most important first) and returns `stages`: for each stage (acts,
    then map stages), the points it allows, the nodes allocated by its end and the targets reached;
    `after_campaign` on the last row lists targets not reached by the last stage."""
    return build_tools().path_to(class_name, targets, ascendancy=ascendancy, lang=lang, by_stage=by_stage)


@server.tool(title="Path of Building build code", annotations=READ_ONLY)
@_user_errors
def export_pob(class_name: str, targets: list[str] | None = None, skills: list[str] | None = None,
               ascendancy: str | None = None, main_skill: str | None = None, title: str | None = None,
               attribute: str | None = None, character_level: int | None = None, gear: list[str] | None = None,
               config: bool = True, lang: str | None = None, stage: str | None = None) -> dict:
    """A Path of Building (PoE2) build code for PoB's Import/Export tab. `class_name`, `ascendancy`,
    `targets` as in path_to. `skills`: one "skill: support, support" per group (max 12, 5
    supports); `main_skill` picks the main one. `gear`: one "slot: item; modifier; modifier" per
    item (Weapon 1/2, Helmet, Body Armour, Gloves, Boots, Amulet, Ring 1/2, Belt, Charm 1-3, Flask
    1/2; a base or unique; rare modifiers worded as in modifiers_for). From the data, not
    guessed: character level (`character_level` sets it), gem levels, attribute passives
    (`attribute` str/dex/int forces one), gear values (top of each best tier: a goal), PoB
    Configuration options with evidence (`summary.config`). `stage` (a campaign_stages id,
    instead of character_level) holds all to that stage's limits, one passive tree per stage.
    `summary.attributes` / `summary.spirit`: have / need. Unmatched names go to `not_exported`.
    Show `code`, `notes`, `how_to_import`. Writes no file."""
    return build_tools().export_pob(class_name, targets=targets, skills=skills, ascendancy=ascendancy,
                                    main_skill=main_skill, title=title, attribute=attribute,
                                    character_level=character_level, gear=gear, config=config, lang=lang,
                                    stage=stage)


@server.tool(title="Path of Building check: settings", annotations=LOCAL_SETTING)
@_user_errors
def pob_check_settings(action: str = "status", folder: str | None = None) -> dict:
    """The optional second check of a build with the user's own Path of Building (PoE2, 0.23.1 or
    newer; Windows and Linux, not macOS). Off until the user chooses. action: "status" (state:
    not_asked, on or off; the folder and PoB version), "enable" with `folder` (the Path of Building
    or PoeCharm2 folder the user gives), "disable". When status says not_asked, ask the user once
    whether to use it, then enable or disable as they answer. Saves only POBG's own settings file;
    the PoB folder is only read."""
    return build_tools().pob.settings_action(action, folder)


@server.tool(title="Check a build with Path of Building", annotations=POB_RUN)
@_user_errors
def pob_check(class_name: str, targets: list[str] | None = None, skills: list[str] | None = None,
              ascendancy: str | None = None, main_skill: str | None = None, attribute: str | None = None,
              character_level: int | None = None, gear: list[str] | None = None, config: bool = True,
              lang: str | None = None, stage: str | None = None) -> dict:
    """Load the build export_pob makes from the same arguments in the user's own Path of Building and
    take each target passive away in turn: `no_effect` lists the ones that change nothing PoB
    calculates (any output, the minion's included); read their text before replacing them. Only when pob_check_settings is on; else
    `checked` is false with the reason. Give the build's weapon in `gear`, or damage passives cannot
    be judged (`no_damage`). Returns verdicts, never PoB's numbers. Takes about 10 seconds; the first
    use per PoB version downloads PoB's HeadlessWrapper.lua (MIT) from GitHub."""
    return build_tools().pob_check(class_name, targets=targets, skills=skills, ascendancy=ascendancy,
                                   main_skill=main_skill, attribute=attribute, character_level=character_level,
                                   gear=gear, config=config, lang=lang, stage=stage)


@server.tool(title="Item base or unique", annotations=READ_ONLY)
@_user_errors
def get_item(name: str) -> dict:
    """One gear base or unique item by name (English or 繁體中文) or slug: base properties and
    requirements, or a unique's base, requirements and modifier lines with their value ranges,
    plus the item class whose modifiers it can roll and poe2db sources."""
    return build_tools().items.get_item(name)


@server.tool(title="Filter gear", annotations=READ_ONLY)
@_user_errors
def items_by(item_class: str | None = None, kind: str | None = None, text: str | None = None,
             max_level: int | None = None, limit: int = 30, with_lines: bool = False) -> dict:
    """Gear bases and unique items (also flasks, charms, jewels) filtered by item_class (e.g.
    "Bows", "Body Armours", 護符), kind (base or unique), text found in their lines (English or
    繁體中文, e.g. "attack speed") and max_level (required level). At least one filter is
    required. with_lines adds every item's own lines (properties, effects, implicits or unique
    modifiers, both languages): use it for "which items of this class exist and what do they
    do" instead of one get_item call per item."""
    return build_tools().items.items_by(item_class=item_class, kind=kind, text=text, max_level=max_level,
                                        limit=limit, with_lines=with_lines)


@server.tool(title="Modifiers an item class can roll", annotations=READ_ONLY)
@_user_errors
def modifiers_for(item: str, group: str = "normal", affix: str | None = None, text: str | None = None,
                  max_level: int | None = None, limit: int = 20, main_skill: str | None = None) -> dict:
    """The modifiers an item class can roll: item is a class page (e.g. "Bows",
    "Body_Armours_str_dex"), a base or a unique. One entry per modifier with its tiers (1 =
    best) and required item levels. group: normal, desecrated, corrupted, essence,
    perfect_essence or socketable (runes, soul cores); affix: prefix or suffix; text filters
    the wording. A rare item holds at most 3 prefixes and 3 suffixes, and modifiers are random:
    recommend targets in order of importance, not as certain. main_skill (a skill gem) adds `fit`
    to each modifier: whether it can raise that skill's damage (as in passives_with_stat)."""
    result = build_tools().items.modifiers_for(item, group=group, affix=affix, text=text, max_level=max_level,
                                               limit=limit)
    return build_tools().fit_marks(result, main_skill, "modifiers") if main_skill else result


@server.tool(title="Campaign stages and their limits", annotations=READ_ONLY)
@_user_errors
def campaign_stages(lang: str | None = None, maps: bool = True) -> dict:
    """The stages of a build, act by act (Act 1 ... the Interludes) and then the map stages
    (waystone Tier 1, 10, 16; maps=false leaves them out), each with the limits a build has by its
    end, worked out from the data: character level (highest area level), passive points (level
    points plus quest points so far), ascendancy points (trials reached), quest Spirit, highest
    skill gem level and cuttable tiers, support gem tier, support sockets, resistance_penalty.
    Also each act's permanent quest rewards, trials and bosses, and `not_in_data`: what the answer
    must not guess. Call it first for a build."""
    return build_tools().campaign.campaign_stages(lang=lang, maps=maps)


@server.tool(title="Campaign area or boss", annotations=READ_ONLY)
@_user_errors
def get_area(name: str) -> dict:
    """One campaign area by name or slug (English or 繁體中文), or the area of a boss: area level,
    town / waypoint, bosses and what they grant, connected areas, permanent quest rewards there,
    the community walkthrough from poe2db (both languages) and the quests that name the area."""
    return build_tools().campaign.get_area(name)


@server.tool(title="Campaign quest", annotations=READ_ONLY)
@_user_errors
def get_quest(name: str) -> dict:
    """One campaign quest by name or slug (English or 繁體中文): type (main or optional), rewards
    and objectives in both languages, and its act."""
    return build_tools().campaign.get_quest(name)


@server.tool(title="Filter the campaign", annotations=READ_ONLY)
@_user_errors
def campaign_by(kind: str, stage: str | None = None, text: str | None = None, limit: int = 30) -> dict:
    """Campaign areas, quests, bosses or permanent rewards. kind: area, quest, boss or reward
    (PoB's permanent quest rewards: passive points, Spirit, resistances, choices). stage: "act_2",
    "Act 2", "第 2 章", "interlude". text: words in either language found in names, rewards,
    objectives or walkthroughs (e.g. "天賦點", "Spirit", "Cold Resistance")."""
    return build_tools().campaign.campaign_by(kind, stage=stage, text=text, limit=limit)


@server.tool(title="Currency item", annotations=READ_ONLY)
@_user_errors
def get_currency(name: str) -> dict:
    """One currency item by name or slug (English or 繁體中文): an orb, essence, splinter,
    catalyst, omen, rune or soul core. What it does (effect lines in both languages; runes and
    soul cores per item class), stack size, minimum modifier level, required level, drop level,
    tags; `related`: the items whose effects name it (e.g. the omens that change a Chaos Orb). An
    essence's guaranteed modifiers are in modifiers_for (`note` says which group)."""
    return build_tools().currency.get_currency(name)


@server.tool(title="Filter currency items", annotations=READ_ONLY)
@_user_errors
def currency_by(category: str | None = None, text: str | None = None, max_level: int | None = None,
                limit: int = 30) -> dict:
    """Currency items by category (currency, essence, splinter, catalyst, omen, augment = runes and
    soul cores; or 通貨, 精髓, 預兆, 符文), by words in either language in names, effects or tags
    (e.g. "Exalted Orb" for what changes it, "Fire Resistance", "socket"), and by max_level: drop
    level (an area level) and required level (a character level) at most this. No filter: the
    categories with counts. Prices and drop chances are not in the data."""
    return build_tools().currency.currency_by(category=category, text=text, max_level=max_level, limit=limit)


@server.tool(title="Waystone modifiers", annotations=READ_ONLY)
@_user_errors
def waystone_mods(text: str | None = None, affix: str | None = None, limit: int = 40) -> dict:
    """The modifiers a waystone (map) can have, one entry per modifier with its tiers, lines in
    English and 繁體中文: what makes monsters harder (extra damage, crits, life, curses) and what it
    gives (more waystones, rarity). text: words in either language; affix: prefix or suffix. Use it
    to name the map modifiers a build should leave out, quoting the lines."""
    return build_tools().atlas.waystone_mods(text=text, affix=affix, limit=limit)


@server.tool(title="In-game search string", annotations=READ_ONLY)
@_user_errors
def search_string(kind: str, modifiers: list[str], item: str | None = None) -> dict:
    """A string for the in-game search box of the stash or a vendor, worked out from the data
    (never write one yourself): a regular expression (\\d+, ^, $), in English and 繁體中文 (the
    client's language); give it unchanged, in a code block. kind "gear": item (an item class,
    base or unique, as for modifiers_for) and modifiers (whole modifiers as modifiers_for shows
    them): items with any of them light up. kind "maps": the waystone modifiers to leave out (a
    waystone_mods `text` or `id`): waystones with none of them stay lit. Pieces are tied to a
    line's end where possible and checked against every line of the item class and the lines every
    item shows (rarity, item level, requirements). `also_matches`: other lines a piece matches;
    `shared_with`: the same sentence elsewhere (`source`: modifier, implicit, unique), lit too;
    `unanchored`: a piece tied to no end; `unmatched`, `missing`, `left_out`: what is not in the
    string, with the reason."""
    return build_tools().search.search_string(kind, modifiers, item=item)


@server.tool(title="Re-fetch one gem page", annotations=NETWORK_WRITE)
@_user_errors
def refresh_gem(slug_or_name: str) -> dict:
    """Re-fetch one gem's poe2db page now, update the local record and report which fields
    changed. Network call; use when fetched_at is old or the user says a patch changed it."""
    return service().refresh_gem(slug_or_name)


@server.tool(title="Build advice workflow", annotations=READ_ONLY)
@_user_errors
def build_workflow(lang: str = "en") -> dict:
    """The step-by-step workflow for a cited Path of Exile 2 build answer (gather candidates,
    verify_build, path_to, write from verified facts, end with the source list). Call it once
    before giving build advice. lang is the answer language: en or zh-tw. Clients with prompt
    support get the same text from the build_guide prompt."""
    normalised = answer_lang(lang)
    return {"lang": normalised, "workflow": build_workflow_text(normalised)}


@server.tool(title="Data status", annotations=READ_ONLY_NETWORK)
@_user_errors
def data_status(check_online: bool = False) -> dict:
    """What the local data holds: per data set the record count, when it was fetched, its age in
    days and whether update_data can update it; the passive tree versions; the ladder snapshot's
    date and league. No network unless check_online is true, which probes the live sites (about
    19 requests) and adds `online`: pages that no longer parse and newer passive tree versions."""
    tool = maintenance()
    status = tool.status()
    if check_online:
        status["online"] = tool.online_check()
    return status


@server.tool(title="Update one data set", annotations=NETWORK_WRITE)
@_user_errors
def update_data(scope: str, names: list[str] | None = None, older_than_days: int | None = None,
                max_gems: int = DEFAULT_MAX_GEMS, dry_run: bool = False) -> dict:
    """Re-fetch one data set and replace the local records. Call it only when the user asks for an
    update. scope, one per call (no update for everything): skill_gems,
    spirit_gems, support_gems, passives, items, glossary, ninja, campaign, currency, atlas or codex. Gem
    scopes fetch gems that are new, changed, broken, named in `names` or older than `older_than_days`
    (not again within 15 minutes), at most max_gems (1-40) per call; repeat while `left` is above 0,
    at most 10 calls. dry_run reports what would be fetched and writes nothing. items takes optional
    `names` (item classes) and makes at most 20 requests per call; glossary at most 50
    requests per call; currency at most 50 requests per call (item pages not read yet;
    older_than_days=N re-reads older ones, 0 all): repeat these while `done` is false
    (items at most 8 calls, glossary 20, currency 16). passives, ninja, campaign, atlas and codex
    take no other argument. A source that no longer parses aborts with nothing written."""
    result = maintenance().update(scope, names=names, older_than_days=older_than_days, max_gems=max_gems,
                                  dry_run=dry_run)
    if not dry_run and result.get("done", True):   # an unfinished glossary call wrote nothing
        _reload_service()
    return result


# ---------------------------------------------------------------------------
# PROMPTS
# ---------------------------------------------------------------------------


@server.prompt()
def build_guide(request: str, lang: str = "en") -> str:
    """Start a cited Path of Exile 2 build answer: the request plus the step-by-step workflow
    (gather candidates, verify_build, write from verified facts, end with the source list)."""
    return build_guide_text(request, lang)


@server.prompt()
def status() -> str:
    """Show what the local Path of Exile 2 data holds and how old it is."""
    return status_prompt_text()


@server.prompt()
def update(scope: str = "", names: str = "") -> str:
    """Update one data set from its source. scope: skill_gems, spirit_gems, support_gems,
    passives, items, glossary, ninja, campaign, currency, atlas or codex. names: optional gem names or item
    classes, comma-separated."""
    return update_prompt_text(scope, names)


def main() -> None:
    server.run("stdio")


if __name__ == "__main__":
    main()
