"""
skill_fit.py — Does a passive line or a gear modifier fit the main skill? Read from the data only:
the skill's tags, weapon requirements and conversions, and the build's other damage sources. No
damage is calculated.

Two kinds of words decide it (rules in src/catalog/skill_fit.json):

- words naming a kind of skill (Attack, Spell, Projectile, Melee, Area, Cold Skills ...) or a weapon
  (with Bows): the main skill must carry that tag, or the build must use that weapon for its attacks;
- words naming a damage type (Fire, Cold, Lightning, Chaos, Physical, Elemental): the build must deal
  that type. Tags say what a skill is, not what it deals: a physical attack deals elemental damage
  once gear adds it or a conversion turns it, so the damage types come from the skill's own lines,
  the weapon of an attack, gear, supports and passives.

When the rules cannot tell (damage over time, debuffs on enemies, a minion skill's own damage, a
fully converted skill's physical bonuses), the verdict is cannot_judge, never "replace". A line
that lowers something is a penalty and never a reason to replace a passive.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

RULES_FILE = Path(__file__).resolve().parent.parent / "catalog" / "skill_fit.json"
FITS = "fits"
NOT_FOR_SKILL = "not_for_this_skill"
NO_DAMAGE_TYPE = "no_damage_of_this_type"
NOT_DAMAGE = "not_damage"
CANNOT_JUDGE = "cannot_judge"
PENALTY = "penalty"                      # a cost that applies to the skill
ADDS_TYPE = "adds_damage_type"           # the line itself makes the build deal a type (conversion, added damage)
FLAGGED = (NOT_FOR_SKILL, NO_DAMAGE_TYPE)
NUMBER_RE = re.compile(r"[+-]?\(?\d+(?:\.\d+)?(?:\s*[—–-]\s*\d+(?:\.\d+)?)?\)?")
ATTACK, SPELL, MINION = "Attack", "Spell", "Minion"
DAMAGE_TYPE_TAGS = {"Fire": "fire", "Cold": "cold", "Lightning": "lightning", "Chaos": "chaos", "Physical": "physical"}
ALL_ELEMENTS = ("fire", "cold", "lightning")
UNARMED = "Unarmed"
WEAPON_SOURCE = "the weapon's base damage (an attack uses the weapon)"


@dataclass
class LineNeeds:
    """What one line needs to raise the main skill's damage."""
    line: str
    offensive: bool = False
    judged: bool = True
    debuff: bool = False
    penalty: bool = False
    situational: str | None = None
    owner: str | None = None                 # a tag the line belongs to (Minion, Totem ...)
    tags: list[str] = field(default_factory=list)
    any_tags: list[list[str]] = field(default_factory=list)  # each entry: the skill needs one of these tags
    weapons: list[list[str]] = field(default_factory=list)   # each entry: the classes one weapon word allows
    types: list[str] = field(default_factory=list)
    adds: list[str] = field(default_factory=list)            # types the line itself makes the build deal
    from_types: list[str] = field(default_factory=list)      # types a conversion or extra damage is taken from


@dataclass
class Skill:
    """The main skill as the rules see it."""
    name: str
    tags: set[str]
    weapons: set[str]                        # weapon classes the build attacks with (from the gear, else the skill)
    types: dict[str, list[str]]              # damage type -> where the build gets it
    fully_converted: set[str] = field(default_factory=set)   # types the skill converts all of


def _compiled(patterns: list[str]) -> list[re.Pattern]:
    return [re.compile(p, re.IGNORECASE) for p in patterns]


def _pairs(rules: list[dict], key: str) -> list[tuple[re.Pattern, object]]:
    return [(re.compile(r["pattern"], re.IGNORECASE), r[key]) for r in rules]


def load_rules(path: Path = RULES_FILE) -> dict:
    rules = json.loads(path.read_text(encoding="utf-8"))
    return {
        "offensive": _compiled(rules["offensive"]["patterns"]),
        "defensive": _compiled(rules["defensive"]["patterns"]),
        "debuffs": _compiled(rules["debuffs"]["patterns"]),
        "not_judged": _compiled(rules["not_judged"]["patterns"]),
        "situational": _compiled(rules["situational"]["patterns"]),
        "clause_tags": _pairs(rules["clause_tags"]["rules"], "tag"),
        "owners": _pairs(rules["owners"]["rules"], "tag"),
        "owner_ignore": re.compile(rules["owners"]["ignore_if"], re.IGNORECASE),
        "tag_phrases": _pairs(rules["tag_phrases"]["rules"], "any"),
        "skill_tags": _pairs(rules["skill_tags"]["rules"], "tag"),
        "weapons": _pairs(rules["weapons"]["rules"], "classes"),
        "damage_types": _pairs(rules["damage_types"]["rules"], "type"),
        "elemental": set(rules["damage_types"]["elemental"]),
        "sources": _compiled(rules["sources"]["patterns"]),
        "all_elements": re.compile(rules["sources"]["all_elements"], re.IGNORECASE),
        "from_type": re.compile(rules["sources"]["from_type"], re.IGNORECASE),
        "only_for": _pairs(rules["sources"]["only_for"], "tag"),
        "penalty": re.compile(rules["penalty"]["pattern"], re.IGNORECASE),
        "full_conversion": re.compile(rules["full_conversion"]["pattern"], re.IGNORECASE),
        "weapon_classes": set(rules["weapon_classes"]),
    }


# ---------------------------------------------------------------------------
# READING A LINE
# ---------------------------------------------------------------------------


def read_line(line: str, rules: dict) -> LineNeeds:
    """What a stat line needs: skill tags, weapons and damage types, read from its words."""
    text = NUMBER_RE.sub("#", line or "").strip()
    needs = LineNeeds(line=line, penalty=bool(rules["penalty"].search(text)))
    core, clause = _split_situational(text, rules)
    needs.situational = clause
    needs.owner = None if rules["owner_ignore"].search(text) else \
        next((tag for pattern, tag in rules["owners"] if pattern.search(core)), None)
    needs.adds = damage_types_added(text, rules)
    if needs.adds:
        needs.from_types = sorted({m.group(1).casefold() for m in rules["from_type"].finditer(text)})
        _read_requirements(needs, core, clause, rules)
        return needs
    if any(p.search(text) for p in rules["debuffs"]):
        needs.offensive, needs.judged, needs.debuff = True, False, True
        return needs
    if any(p.search(text) for p in rules["defensive"]) or not any(p.search(core) for p in rules["offensive"]):
        return needs
    needs.offensive = True
    if any(p.search(text) for p in rules["not_judged"]):
        needs.judged = False
        return needs
    rest = _read_requirements(needs, core, clause, rules)
    if needs.owner is None:
        needs.types = sorted({kind for pattern, kind in rules["damage_types"] if pattern.search(rest)})
    return needs


def _split_situational(text: str, rules: dict) -> tuple[str, str | None]:
    """The line without its situational clause, and the clause. A clause at the very start is kept."""
    core, clause = text, None
    for pattern in rules["situational"]:
        match = pattern.search(core)
        if match and match.start() > 0:
            clause = clause or match.group().strip()
            core = core[:match.start()]
    return core, clause


def _read_requirements(needs: LineNeeds, core: str, clause: str | None, rules: dict) -> str:
    """Fill the tag and weapon requirements; returns the core with the tag phrases taken out, for
    reading damage types (in "Cold Skills", cold is a tag, not a damage type)."""
    if needs.owner is not None:
        return core
    rest = core
    for pattern, any_of in rules["tag_phrases"]:
        if pattern.search(rest):
            needs.any_tags.append(list(any_of))
            rest = pattern.sub(" ", rest)
    needs.tags = sorted({tag for pattern, tag in rules["skill_tags"] if pattern.search(rest)})
    needs.weapons = [classes for pattern, classes in rules["weapons"] if pattern.search(rest)]
    if clause:
        needs.weapons += [classes for pattern, classes in rules["weapons"] if pattern.search(clause)]
        needs.tags = sorted(set(needs.tags) | {tag for pattern, tag in rules["clause_tags"] if pattern.search(clause)})
    return rest


def damage_types_added(text: str, rules: dict) -> list[str]:
    """Damage types a line makes the build deal (a conversion, added or extra damage)."""
    found = {match.group(1).casefold() for pattern in rules["sources"] for match in pattern.finditer(text)}
    if rules["all_elements"].search(text):
        found |= set(ALL_ELEMENTS)
    return sorted(found)


def applies_to(text: str, skill_tags: set[str], rules: dict) -> bool:
    """A source line that names "to Attacks" or "to Spells" only feeds that kind of skill."""
    return all(tag in skill_tags for pattern, tag in rules["only_for"] if pattern.search(text))


# ---------------------------------------------------------------------------
# THE BUILD
# ---------------------------------------------------------------------------


def skill_from(record: dict, rules: dict, weapon_classes: set[str] | None = None,
               sources: list[tuple[str, str]] | None = None) -> Skill:
    """The main skill and the damage types the build deals. `sources`: (label, line) pairs from the
    rest of the build (supports, gear modifiers, weapon lines, passives). The skill's own lines are
    its `extra_properties` (not its description, which can describe damage it gives other skills)."""
    tags = set(record.get("tags") or [])
    weapons = set(weapon_classes or set()) or _required_weapons(record, rules)
    name = record.get("name") or record.get("slug") or "main skill"
    skill = Skill(name=name, tags=tags, weapons=weapons, types={})
    for tag, kind in DAMAGE_TYPE_TAGS.items():
        if tag in tags:
            skill.types.setdefault(kind, []).append(f"{name}: tag {tag}")
    own = [str(line) for line in record.get("extra_properties") or []]
    for line in own:
        for kind in damage_types_added(line, rules):
            skill.types.setdefault(kind, []).append(f"{name}: {line}")
    if any(rules["full_conversion"].search(line) for line in own):
        skill.fully_converted.add("physical")
    if ATTACK in tags:
        skill.types.setdefault("physical", []).append(WEAPON_SOURCE)
    pending = [(label, line, read_line(line, rules)) for label, line in sources or []]
    for _ in range(len(pending) + 1):          # a source can feed another (physical → cold → fire)
        added = False
        for item in list(pending):
            label, line, needs = item
            if not needs.adds or _judge_source(needs, skill, rules, {})["verdict"] != ADDS_TYPE:
                continue
            note = f" (only {needs.situational})" if needs.situational else ""
            for kind in needs.adds:
                skill.types.setdefault(kind, []).append(f"{label}: {line}{note}")
            pending.remove(item)
            added = True
        if not added:
            break
    return skill


def _required_weapons(record: dict, rules: dict) -> set[str]:
    """The weapon classes the skill can use, matched as whole names ("Bows" is not in "Crossbows")."""
    names = rules["weapon_classes"] | {UNARMED}
    found = set()
    for requirement in record.get("requires_weapons") or []:
        wanted = str(requirement).strip().casefold()
        found |= {name for name in names if wanted in (name.casefold(), name.casefold().rstrip("s"))}
    return found


# ---------------------------------------------------------------------------
# JUDGING
# ---------------------------------------------------------------------------


def judge_line(needs: LineNeeds, skill: Skill, rules: dict) -> dict:
    """The verdict on one line, with the reason."""
    row = {"line": needs.line}
    situational = {"situational": needs.situational} if needs.situational else {}
    if needs.adds and not needs.types:
        return {**_judge_source(needs, skill, rules, row), **situational}
    if not needs.offensive:
        return {**row, "verdict": NOT_DAMAGE}
    if not needs.judged:
        why = ("raises the damage enemies take from you, through another effect (a curse, a mark, ground)"
               if needs.debuff else "damage over time, ailments, thorns or allies: not decided by the skill's tags")
        return {**row, "verdict": CANNOT_JUDGE, "reason": why}
    verdict = _requirements_verdict(needs, skill, rules, row)
    if needs.penalty:
        if verdict["verdict"] == FITS:
            return {**row, "verdict": PENALTY, "reason": "lowers something the skill uses", **situational}
        if verdict["verdict"] in FLAGGED:
            return {**row, "verdict": NOT_DAMAGE, "reason": "a penalty the skill does not get", **situational}
    return {**verdict, **situational}


def _missing_tags(needs: LineNeeds, skill: Skill) -> list[str]:
    missing = [tag for tag in needs.tags if tag not in skill.tags]
    return missing + ["/".join(group) for group in needs.any_tags if not set(group) & skill.tags]


def _requirements_verdict(needs: LineNeeds, skill: Skill, rules: dict, row: dict) -> dict:
    if needs.owner:
        if needs.owner in skill.tags:
            return {**row, "verdict": FITS, "reason": f"{skill.name} is a {needs.owner} skill"}
        return {**row, "verdict": NOT_FOR_SKILL, "reason": f"only for {needs.owner} skills; {skill.name} has no "
                                                           f"{needs.owner} tag"}
    if MINION in skill.tags:
        return {**row, "verdict": CANNOT_JUDGE, "reason": f"raises your own damage; {skill.name}'s damage is dealt "
                                                          "by its minions"}
    missing = _missing_tags(needs, skill)
    if missing:
        return {**row, "verdict": NOT_FOR_SKILL, "reason": f"needs the {', '.join(missing)} tag; {skill.name} has "
                                                           f"{', '.join(sorted(skill.tags)) or 'no tags'}"}
    for classes in needs.weapons:
        if ATTACK not in skill.tags:
            return {**row, "verdict": NOT_FOR_SKILL, "reason": f"damage with {', '.join(classes)} is attack damage; "
                                                               f"{skill.name} is not an attack"}
        if not skill.weapons:
            return {**row, "verdict": CANNOT_JUDGE, "reason": "the build's weapon is not known"}
        if not set(classes) & skill.weapons:
            return {**row, "verdict": NOT_FOR_SKILL, "reason": f"only with {', '.join(classes)}; the build uses "
                                                               f"{', '.join(sorted(skill.weapons))}"}
    for kind in needs.types:
        if kind in skill.fully_converted and _dealt(kind, skill, rules) == [WEAPON_SOURCE]:
            return {**row, "verdict": CANNOT_JUDGE, "reason": f"{skill.name} converts all of its {kind} damage; "
                                                              "whether converted damage keeps this bonus is not in "
                                                              "the data"}
        if not _dealt(kind, skill, rules):
            return {**row, "verdict": NO_DAMAGE_TYPE, "reason": f"the build deals no {kind} damage yet: add a source "
                                                                "(added or converted damage on gear, a support, a "
                                                                "passive) or pick another line"}
    sources = sorted({source for kind in needs.types for source in _dealt(kind, skill, rules)})
    return {**row, "verdict": FITS, **({"because": sources[:3]} if sources else {})}


def _judge_source(needs: LineNeeds, skill: Skill, rules: dict, row: dict) -> dict:
    """A line that makes the build deal a type: it must belong to the skill and, for a conversion or
    extra damage, the build must already deal the type it is taken from."""
    if any(p.search(needs.line) for p in rules["not_judged"]):
        return {**row, "verdict": CANNOT_JUDGE, "reason": "thorns or damage over time: not the skill's hits"}
    if needs.owner and needs.owner not in skill.tags:
        return {**row, "verdict": NOT_FOR_SKILL, "reason": f"only for {needs.owner} skills; {skill.name} has no "
                                                           f"{needs.owner} tag"}
    missing = [] if needs.owner else _missing_tags(needs, skill)
    if missing or not applies_to(needs.line, skill.tags, rules):
        kinds = missing or [_only_for(needs.line, rules)]
        return {**row, "verdict": NOT_FOR_SKILL, "reason": f"only for {', '.join(kinds)} skills; {skill.name} is not one"}
    # a minion's or totem's own damage is not the skill's: what it converts is not checked here
    lacking = [] if needs.owner else [kind for kind in needs.from_types if not _dealt(kind, skill, rules)]
    if lacking:
        return {**row, "verdict": NO_DAMAGE_TYPE, "reason": f"takes {', '.join(lacking)} damage the build does not "
                                                            "deal yet"}
    return {**row, "verdict": ADDS_TYPE, "reason": f"makes the build deal {', '.join(needs.adds)} damage"}


def judge(lines: list[str], skill: Skill, rules: dict) -> dict:
    """The verdict on a passive or modifier with all its lines. It fits when one of its damage lines
    fits; it is flagged only when it has damage lines, none fits and none is cannot_judge. A fitting
    (or cannot_judge) one whose other damage lines do not fit lists them in `partly`."""
    rows = [judge_line(read_line(line, rules), skill, rules) for line in lines if line]
    verdicts = [row["verdict"] for row in rows]
    if any(v in (FITS, ADDS_TYPE) for v in verdicts):
        verdict = FITS
    elif CANNOT_JUDGE in verdicts:
        verdict = CANNOT_JUDGE
    elif NOT_FOR_SKILL in verdicts:
        verdict = NOT_FOR_SKILL
    elif NO_DAMAGE_TYPE in verdicts:
        verdict = NO_DAMAGE_TYPE
    elif PENALTY in verdicts:
        verdict = PENALTY
    else:
        verdict = NOT_DAMAGE
    result = {"verdict": verdict, "lines": rows}
    if verdict in (FITS, CANNOT_JUDGE) and any(v in FLAGGED for v in verdicts):
        result["partly"] = [row["line"] for row in rows if row["verdict"] in FLAGGED]
    if verdict in FLAGGED and NOT_DAMAGE in verdicts:
        result["other_effects"] = [row["line"] for row in rows if row["verdict"] == NOT_DAMAGE]
    return result


def _dealt(kind: str, skill: Skill, rules: dict) -> list[str]:
    if kind == "elemental":
        return [source for element in sorted(rules["elemental"]) for source in skill.types.get(element, [])]
    return skill.types.get(kind, [])


def _only_for(text: str, rules: dict) -> str:
    return " or ".join(tag for pattern, tag in rules["only_for"] if pattern.search(text))
