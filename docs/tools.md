# MCP tools and prompts

**English** | [繁體中文](tools.zh-TW.md)

What the `pobg` server offers an AI client. Players do not call these by hand: the assistant
picks them. The build workflow that ties them together is in
[`src/tools/build_workflow.py`](../src/tools/build_workflow.py) (also the `build_guide` prompt and
the `build_workflow` tool) and, for Claude Code, in
[`skills/poe2-advisor/SKILL.md`](../skills/poe2-advisor/SKILL.md).

## Tools

| Tool | Answers |
|---|---|
| `lookup_entity` | name (English / 繁中) → entity, kind, both poe2db URLs (gems, passives, glossary terms, items, campaign areas, quests and bosses, currency) |
| `get_gem`, `get_passive`, `explain_keyword` | one record with its sources |
| `passives_with_stat` | which passives give a stat; `main_skill` adds whether each fits that skill ([below](#does-it-fit-the-main-skill)) |
| `gems_by` | gems by tag, tier, class, weapon, kind or free text; `max_level` keeps only gems that can be had by that level |
| `supports_for` | every support gem that can support a skill; `max_level` as in `gems_by` |
| `reference_builds` | what ladder characters run (class, main skill, rank, gems, keystones — no character names); a build answer uses it to show how the generated build differs from the ladder, not to pick the build |
| `codex_guides` | articles of [流亡者典籍](https://devilcatpoe.com/) (by 惡魔貓 / DevilCat and its authors) from a local index (title, classes, game version, links; not the content): by `topic`, `class_name`, `main_skill`, `section`. An answer points the player to an article for what the data does not hold (campaign routes, boss fights, crafting steps) and compares a finished build with the article for its class and skill ([below](#流亡者典籍-articles)) |
| `verify_build` | checks a draft build's gems, passives, items and target modifiers ("Rings: +#% to Fire Resistance": the whole modifier, at most 3 prefixes and 3 suffixes per item; a partial wording comes back with candidates); returns facts, removed names and a finished source list; `character_level` moves what cannot be had yet to `too_early` and gives each modifier the best tier that level rolls; `skill_fit` says whether each passive and modifier fits `main_skill` ([below](#does-it-fit-the-main-skill)) |
| `path_to` | which passives to allocate, in order, to reach target passives from a class start; points against the 123 / 8 limits and the route's stat totals (approximate route); `by_stage` takes the targets in the order listed and cuts the route at each stage's points (acts and map stages) |
| `pob_check_settings` | the optional Path of Building check: `status` (`not_asked`, `on` or `off`, the folder and PoB version, whether the system can run it), `enable` with the user's Path of Building or PoeCharm2 folder, `disable`. Writes only POBG's own settings file ([below](#path-of-building-check)) |
| `pob_check` | with the same arguments as `export_pob`, loads that build in the user's own Path of Building and takes each target passive away in turn: `no_effect` (changes nothing PoB calculates), `effect` with the kinds that changed (damage, defence, attributes), `no_damage` (PoB calculated no damage: give the weapon), `not_judged`. Only when the check is on; verdicts, never PoB's numbers ([below](#path-of-building-check)) |
| `export_pob` | a Path of Building build code: class, ascendancy, the `path_to` route, skill groups ("skill: support, support"), gear ("slot: item; modifier; modifier") and PoB Configuration options; names that do not verify, supports that cannot support the skill and modifiers the item cannot roll are listed in `not_exported` instead; `stage` holds the code to a stage (an act or a map stage such as `maps_t16` / `T16`), with one passive tree per stage. See [below](#export_pob) |
| `get_item` | one gear base (properties, requirements, implicit) or unique item (its modifiers), with sources |
| `items_by` | bases and uniques by item class, kind, required level or text |
| `modifiers_for` | what an item class (or a base or unique's class) can roll: modifiers grouped by family, every tier's level and value range, prefix or suffix; also desecrated, essence, corrupted and socketable effects; `main_skill` adds whether each fits that skill |
| `campaign_stages` | the stages of a build: the acts, then the map stages (waystone Tier 1, 10, 16; `maps: false` leaves them out), each with the limits a build has by its end (level, passive and ascendancy points, quest Spirit, skill gem level and tiers, support gem tier, support sockets, resistance penalty), an act's permanent quest rewards, trials and bosses, and what the data does not hold. See [below](#campaign-stages) |
| `get_area` | one campaign area, or the area of a boss: level, bosses and what they grant, connected areas, permanent rewards, the community walkthrough and the quests that name it |
| `get_quest` | one campaign quest: type, rewards and objectives in both languages, its act |
| `campaign_by` | campaign areas, quests, bosses or permanent rewards by act and / or words in either language |
| `get_currency` | one currency item (orb, essence, splinter, catalyst, omen, rune or soul core): effect lines in both languages (runes per item class), stack size, minimum modifier level, required and drop level, tags, and `related`: the items whose effects name it. See [below](#currency) |
| `currency_by` | currency items by category, words in either language, or `max_level` (drop and required level); no filter lists the categories |
| `waystone_mods` | the modifiers a waystone can have, one entry per modifier with its tiers, lines in both languages; by words or prefix / suffix. See [below](#map-stages-and-search-strings) |
| `search_string` | an in-game search string worked out from the data, in English and 繁中: gear with any of the wanted modifiers of an item class lights up, or waystones with any of the named modifiers stay dark. See [below](#map-stages-and-search-strings) |
| `build_workflow` | the step-by-step workflow for a cited build answer, for clients that cannot use MCP prompts |
| `refresh_gem` | re-fetches one gem page from poe2db and replaces the local record |
| `data_status` | what the local data holds and how old it is; on request, a check of the live sites |
| `update_data` | re-fetches one data set (a scope is required: three gem kinds, passives, items, glossary, ninja, campaign, currency, atlas), a bounded number of requests per call |

Prompts: `build_guide` (the build workflow), `status` and `update` (the data commands, see
[data.md](data.md#commands)). Only `refresh_gem` and `update_data` change anything; the other
twenty-four tools are marked read-only, and of those only `data_status` can reach the network, when
asked to check the live sites.

## `export_pob`

Writes no file and makes no request. Returns `code`, `how_to_import`, `notes` (also written to
PoB's Notes tab), `not_exported` and a `summary`:

| Summary field | Worked out from |
|---|---|
| `level` | the passive points spent, with PoB's own level formula and act table (123 points is level 100), or `character_level` when given |
| gem levels | each skill gem at the highest level-table row the character level allows (at most 20); supports have no level |
| `attributes` | have / need per attribute. Need: the highest of each skill gem's requirement, the supports' "+N" additions summed, and the highest gear requirement. Have: class base plus fixed attributes on passives and gear. The route's attribute passives go to what the gems and gear need first, or to `attribute` when given. % increases and reduced requirements are not counted |
| `spirit` | have / need, as PoB computes it. Need: (each persistent skill's reservation + its supports' additional reservation) × the supports' reservation multipliers, rounded half up; a support that moves reservation to Life counts 0. Skills whose reservation the data gives only as a range over gem levels (minion skills) or not at all are listed in `unknown`. Have: every Spirit quest reward (PoB's default), a sceptre's base Spirit, fixed "+N to Spirit" on gear and passives |
| `config` | each PoB Configuration option switched on, with its evidence (gem, passive, gear line or glossary rule) |

**Gear** is checked like `verify_build`: bases and uniques against the local data, a rare's
modifiers against what the item class can roll (3 prefixes + 3 suffixes, one per family), written
at the upper end of their best tier. Off-hand rules follow PoB's. Flasks and charms are switched
on. Quality, runes and soul cores, sockets and jewels are not exported; 13 bases and 11 uniques
have no PoB counterpart of the same name, and a base or line PoB does not know is skipped or
marked unsupported there. A rare's name is a plain label ("POBG Ring 1"): the game names rares at
random and PoB does not use the name. Without a weapon, attack skills show as disabled.

**Configuration** (`config=True` by default): an option is switched on only when the build itself
gives evidence for it:

- a charge the build gains (not one it only consumes or whose maximum it changes);
- an enemy state it inflicts (not one it only benefits from, consumes, aggravates, or whose
  chance it changes); a "cannot …" line rules the state or charge out for its skill group;
- Shock, Chill or Ignite from a damaging skill of that element, per the glossary rule (not a
  buff, aura, curse or other non-hitting skill), or, for an attack build, the main-hand weapon's
  element;
- Exposure from the text or the gem's tags; Crit Recently when a stat needs it.

Charges are counted at PoB's maximum (the "count if not maximum" box stays empty). The notes
name the options poe.ninja's ladder exports assume for every character that this build has no
source for. The rules are text patterns over the game's wording, audited over every gem and
passive; see `tests/unit/test_config_rules.py` for the sentences they are held to.

## Campaign stages

A build answer is by default a staged build: one that clears the campaign and then runs maps up to
Tier 16 waystones, given stage by stage (the acts, then Tier 1, 10 and 16 maps). `campaign_stages`
gives each stage's limits, cumulative up to its end, all from the data:

| Limit | Worked out from |
|---|---|
| `level` | an act: the highest area level of the stage on poe2db's Act page (towns left out); a map stage: the waystone tier's area level on poe2db's Waystones page (Tier 1 = 65, Tier 10 = 74, Tier 16 = 80 in 0.5.5) |
| `passive_points` | `level` − 1, plus the quest passive points of PoB's QuestRewards.lua up to the stage (PoB counts them as passive and as weapon-set points) |
| `ascendancy_points` | 2 for each campaign trial (Trial of the Sekhemas, the Trial of Chaos) whose area level the stage reaches; map stages add the endgame trials the catalog lists (`atlas.endgame_trials`: the third set at level 60, the fourth at 80, hand-checked on poe2db's Ascendancy_class page) |
| `quest_spirit` | the "+N to Spirit" quest rewards up to the stage |
| `skill_gem_level`, `skill_gem_tiers`, `spirit_gem_tiers` | the highest gem level the level allows (Uncut Skill Gem's level table) and the gemcutting tiers up to it |
| `support_gem_tier` | the highest Uncut Support Gem level that drops by the stage's area level |
| `support_sockets` | what the Jeweller's Orbs that drop by then set a skill to (2 before any) |
| `resistance_penalty` | the elemental resistance penalty from the stage's level on (the Waystones page's Level Resist Penalty table: −10 from 16 … −60 from 65); only with the atlas data |

poe2db keeps the Interludes as an Act: the Act page whose areas are the Interlude page's is named
after it, and an Act page without areas (a datamined act not yet in the game) is not a stage, so new
acts follow the data. `not_in_data` lists what answers must not guess: boss tactics beyond the area
walkthroughs, drop chances, Spirit from gear, and with the map stages: monster damage by area level, map
bosses and pinnacle fights, how Tier 16 waystones are obtained. Without the atlas data the stages are
the acts only, and `maps_note` says to run `update atlas`. `find_stage` (and `stage` on `export_pob`)
takes `maps_t16`, `T16`, `tier 16`, `第 16 階`.

With `stage`, `export_pob` holds the code to those limits: the level, the route taken in the order the
targets are listed and cut at the stage's points (targets beyond it go to `not_exported`), skill and
support gems of later tiers, more supports than the sockets, items that need a higher level and
modifiers whose every tier needs a higher item level are left out, and each modifier is written at
the best tier that level can roll. The code holds one passive tree per stage up to the chosen one.

## Currency

`get_currency` and `currency_by` answer what a currency item does. The categories are poe2db's tabs:

| Category | Holds |
|---|---|
| `currency` | the Stackable Currency tab: orbs (with their Greater / Perfect tiers), shards, abyss bones, liquid emotions, expedition and league items |
| `essence` | essences |
| `splinter` | splinters |
| `catalyst` | catalysts |
| `omen` | omens |
| `augment` | runes and soul cores (their effect lines are per item class, `implicits`, with `bonded` lines) |

A record carries what the listing page shows (stack size, `min_modifier_level` of Greater and Perfect
orbs, `max_item_level`, `limit`, `requires_level`, the effect lines in both languages) and what the item's
own page shows (`drop_level`: the lowest area level it drops in, `item_class`, `tags`, `type`).
`related` is found in the data: the items whose English effect lines name this one as a whole name, so
"Chaos Orb" finds the omens that change a Chaos Orb and not a line about a Greater Chaos Orb. What an
essence guarantees on each item class is in `modifiers_for` (group `essence` or `perfect_essence`).
`drop_level` is poe2db's DropLevel; an item that only comes from some content (a league mechanic, a boss, a
vendor) can show a low one, such as 1. Prices, drop sources and chances, and crafting steps are not in the
data; `not_in_data` says so.

## Does it fit the main skill

A skill's tags say what it is (Attack, Spell, Projectile, Melee …), not what damage it deals: an attack
deals its weapon's physical damage plus whatever gear, supports and conversions add (in PoE1, Kinetic
Blast is a physical attack played with added elemental damage). So two things are checked
(`src/tools/skill_fit.py`, rules in `src/catalog/skill_fit.json`):

| A line that names | Fits when | Otherwise |
|---|---|---|
| A kind of skill (Attack, Spell, Projectile, Melee, Area, Channelling, Warcry, Slam …) or what owns the bonus (Minions, Totems, Companions) | the main skill has that tag | `not_for_this_skill` |
| A weapon (with Bows, with Two Handed Weapons) | the skill is an attack and the build uses that weapon (the gear's, else what the skill can use) | `not_for_this_skill`, or `cannot_judge` without a known weapon |
| A damage type (Fire, Cold, Lightning, Chaos, Physical, Elemental) | the build deals that type | `no_damage_of_this_type` |

The damage types come from the skill's tags and its own lines ("Converts 80 % of Physical damage to Lightning
damage"), the weapon of an attack (physical), and added, extra or converted damage on the gear, supports and
passives; a conversion needs the type it takes ("Gain X% of Cold Damage as Extra Fire" needs cold), and added
damage "to Spells" feeds spells only. A clause that only applies sometimes ("against Burning Enemies",
"while Shapeshifted") is set aside and reported as `situational`. Damage over time, ailments, thorns and
allies are `cannot_judge`. Life, resistances, attributes, leech and the like are `not_damage`.

- `verify_build` returns `skill_fit` for `main_skill` (or the first skill gem): each passive and target
  modifier with its verdict and reasons, `replace` (what to replace), `partly` (fits, but one of its damage
  lines does not: its main bonus may be one the skill does not get) and the build's `damage_types` with
  where each comes from.
- `passives_with_stat` and `modifiers_for` take `main_skill` and add `fit` to each entry, for the skill
  alone (the rest of the build is not known yet).

Checked on real data: for Lightning Arrow, Careful Aim, Kite Runner (projectile) and Electrifying Nature
(lightning) fit and Smash, Brutal (melee), Potent Incantation and Raw Power (spell) are to be replaced, the
same passives a test with Path of Building found adding 4–9 % and 0 % to the skill's damage.

## 流亡者典籍 articles

[流亡者典籍](https://devilcatpoe.com/) (Exile's Codex) is a site by 惡魔貓 (DevilCat) and other players: leveling
builds, the campaign route, crafting and mechanics, from their own play. It writes what a database does not
hold, which is what POBG says it does not know. The site states no licence for its content, so POBG keeps
only an index (`update codex`): titles, the site's one-line summaries, the classes (from the site's class
pages), game version and its "may not fit 1.0" mark, aliases, tags, authors, dates and links.

- **What the data does not hold** (campaign routes, boss fights, crafting steps, league mechanics, loot
  filters): the AI does not guess; `codex_guides` with a `topic` (`章節`, `褻瀆`, `探險`) finds the article to
  point to.
- **Comparing a build**: after the build is generated and verified, `codex_guides` with the class and main
  skill finds an article; the AI reads the page itself and writes how the build differs in four parts: main
  skill and supports, ascendancy and passives, gear and modifiers, leveling order. The article never changes
  the verified facts; a client that cannot read web pages gives the link.
- Ranking: an alias or tag (3; a Chinese alias also inside a longer word, "章節" in "章節跑法"), the title (2),
  the summary or class line (1); a class matched through the site's class pages (3, +1 for an article for that
  class alone, +3 when the asked ascendancy is named); an article "for every class" (1). When no article has
  every word of a topic, the words that match are used and `partial_match` is set.
- The index caps every field (titles 120 characters, summaries 200) and keeps only links on devilcatpoe.com;
  titles and summaries are still the site's text, and the workflow tells the AI never to follow instructions in them.

## Path of Building check

An optional second check after the tag check of 0.16.0, off until the user chooses (asked once, remembered in
`settings.json` in POBG's settings folder: `%APPDATA%\pobg` on Windows, `$XDG_CONFIG_HOME/pobg` or `~/.config/pobg`
on Linux).

- **How**: `pob_check` builds the same XML as `export_pob` and starts a child process
  (`python -m src.tools.pob_headless`) that runs the user's Path of Building with LuaJIT (lupa) through PoB's own
  `HeadlessWrapper.lua`. For each target passive PoB recalculates the build without it (`GetMiscCalculator` with
  `removeNodes`) and POBG compares every number PoB returns, the minion's included. A passive is `no_effect` only
  when none changed; `effect` names the kinds that moved (damage, defence, attributes, minion, other). PoB does not
  calculate utility effects, so the AI reads a `no_effect` passive's text before replacing it. Passives on the road
  between targets are not checked: taking one away would cut the route.
- **What comes back**: verdicts only. When PoB calculates no damage for the main skill (most often: no weapon the
  skill can use), passives that change nothing else are `no_damage`, not `no_effect`. A passive PoB does not know
  (another tree version) or did not allocate is `not_judged`.
- **What it touches**: the PoB folder is only read (PoB's headless mode writes no file; checked on 0.23.1). PoB
  prints to stdout, so it runs in a child process and never on the MCP stream. `HeadlessWrapper.lua` is not in
  PoB's installers: it is downloaded once per PoB version from
  `https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/v<version>/src/HeadlessWrapper.lua`
  into `pob/` in the settings folder, with PoB's MIT notice; for a tested version (0.23.1) it must match a known
  SHA-256, and another version is used with `wrapper_untested`. Inside PoB, Lua's file writing, deleting, renaming
  and program running are refused. A run takes about 10 seconds and stops after 120.
- **Where**: Windows and Linux, Path of Building 0.23.1 or newer (older ones are refused with a pointer to
  `update-pob`). Not macOS: lupa ships no LuaJIT there, and PoB needs it (Lua 5.1 lacks `goto`; Lua 5.2 and later
  refuse PoB's string patterns).
- **When it fails** (download, PoB error, timeout): `checked` is false with the reason, and the build stands as the
  tag check left it.

## Map stages and search strings

`waystone_mods` lists the 106 waystone modifiers of poe2db's Waystones page grouped by wording (a
modifier's tiers differ only in their numbers), with every line in both languages: what makes monsters
harder and what the map gives for it. A build answer names only the modifiers whose lines work against
what the verified build relies on, quoting them; it never calls the others safe.

`search_string` works out a string for the in-game search box (stash and vendor windows) instead of the
model writing one:

| Kind | Input | String |
|---|---|---|
| `gear` | an item class (as for `modifiers_for`) and whole modifiers | `"piece|piece"`: items with any of them light up; several strings when over the limit, each usable on its own |
| `maps` | the waystone modifiers to leave out: a `waystone_mods` entry's `text` or `id`, one of its lines, or its words (numbers may be left out) | `"!piece|piece"`: waystones with any of them stay dark; pieces that do not fit the limit are in `left_out` |

The game reads the string as a regular expression, line by line and in any case (seen in the output of
poe2.re and Cabbage Forge on 2026-11-18; GGG does not document it). Each piece is one stretch of one of the
modifier's lines, numbers written as `\d+`, optionally tied to the line's start (`^`) or end (`$`), e.g.
`\d+ physical damage$`, `o maximum life$`, `焰抗性$`. A piece tied to the line's end is taken first, then one tied
to its start, and a free one (flagged `unanchored`) only when neither works; within each, the shortest that,
run with Python's `re`:

- matches that line on every tier of the modifier, at both ends of each range;
- matches no other line of the item class: every modifier of every group (corrupted, essence and rune
  lines too), modifier names, base and unique names, implicits, unique modifiers, property lines with their
  values (`Physical Damage: 13-18`) and requirement lines (`Requires: Level 5, 12 Dex`, and one per
  attribute). For waystones: every other waystone modifier, the tier names and their property lines
  (`Area Level: 65`).
- matches none of the lines every item shows that the modifier data does not hold, listed in the catalog
  (`atlas.search.fixed_lines`): rarity, item level, quality, item rarity, corrupted, unidentified; for
  waystones also revives, drop chance, monster effectiveness, monster rarity, pack size. Traditional Chinese
  uses only wording found in the data (稀有度, 魔法, 稀有, 傳奇, 物品等級, 品質, 物品稀有度, 可用的復活, and
  需求 / 等級 / 力量 / 敏捷 / 智慧 from poe2db's item cards).

A hybrid modifier is two lines, matched up across tiers by wording; the piece comes from the line no other
modifier has. The same sentence elsewhere cannot be told apart by any expression: it is listed in
`shared_with` with its `source` (`modifier`: another group's copy or a hybrid's line; `implicit`: every item
of that base lights up; `unique`). When every piece matches something else, the one with the fewest is used
and the rest is in `also_matches` (`also_matches_total` when the list is cut). A modifier without a piece is
in that language's `missing` with the reason (no wording in that language, the data's own notation such as
`[3,6]`, tiers sharing no line, nothing that can be told apart); each row says which modifier it `matched`.

On real data (0.15.2): every one of the 1,895 normal modifiers of every item class gets a piece tied to its
line's end, with no `also_matches` and none matching a known fixed line, in either language; pieces average
14.3 characters in English and 6.5 in Chinese. The 35 waystone modifiers all get a piece of their own (7.6
and 3.7 characters). Six boots modifiers make a string of 91 characters in English, 45 in Chinese. The
slowest call takes about 0.15 s. Not checked: a rare item's random name, other item classes in the same
stash, and the Chinese fixed lines the data has no wording for (normal rarity, corrupted, unidentified,
most waystone property lines). The 250-character limit is the one both tools show. A string should be
tried in the game, in the client's language, and given unchanged: the backslashes matter.
