"""The fit rules (src/tools/skill_fit.py, src/catalog/skill_fit.json) on hand-made skills and lines."""

from __future__ import annotations

import json

import pytest

from src.tools import skill_fit as sf

RULES = sf.load_rules()
LIGHTNING_ARROW = {"name": "Lightning Arrow", "tags": ["Attack", "AoE", "Projectile", "Lightning", "Chaining"],
                   "requires_weapons": ["Bows"],
                   "extra_properties": ["Converts 80 % of Physical damage to Lightning damage"]}
LEAP_SLAM = {"name": "Leap Slam", "tags": ["Attack", "AoE", "Melee", "Slam"], "requires_weapons": ["One Hand Maces",
                                                                                                    "Two Hand Maces"]}
SPARK = {"name": "Spark", "tags": ["Spell", "Projectile", "Lightning"]}
RAISE = {"name": "Raise Zombie", "tags": ["Spell", "Minion"]}


def verdict(line: str, record: dict, sources=None, weapons=None) -> str:
    skill = sf.skill_from(record, RULES, weapons, sources)
    return sf.judge_line(sf.read_line(line, RULES), skill, RULES)["verdict"]


# -- the rules file --------------------------------------------------------------------------------------------

def test_every_rule_says_why_and_every_pattern_compiles():
    raw = json.loads(sf.RULES_FILE.read_text(encoding="utf-8"))
    for key in ("offensive", "defensive", "not_judged", "situational", "owners", "skill_tags", "weapons",
                "damage_types", "sources"):
        assert raw[key]["why"], key
    assert RULES["skill_tags"] and RULES["weapons"] and RULES["from_type"].pattern


# -- reading a line --------------------------------------------------------------------------------------------

def test_a_line_names_skill_tags_weapons_and_damage_types():
    needs = sf.read_line("15% increased Projectile Lightning Damage with Bows", RULES)
    assert needs.offensive and needs.tags == ["Projectile"] and needs.types == ["lightning"]
    assert needs.weapons == [["Bows"]]


@pytest.mark.parametrize("line", ["+15% of Armour also applies to Cold Damage", "3% of Damage taken Recouped as Life",
                                  "Take 30% less Damage from Hits while Dodge Rolling", "+10 to Strength",
                                  "Leeches 9% of Physical Damage as Life", "3% increased Movement Speed"])
def test_defence_and_other_lines_are_not_judged_as_damage(line):
    assert not sf.read_line(line, RULES).offensive


def test_a_situational_clause_is_set_aside_and_kept():
    needs = sf.read_line("120% increased Damage with Hits against Enemies that are on Low Life", RULES)
    assert needs.situational == "against Enemies that are on Low Life" and needs.tags == [] and needs.types == []


def test_a_line_owned_by_minions_or_totems_ignores_its_other_words():
    needs = sf.read_line("Minions have 20% increased Attack Speed", RULES)
    assert needs.owner == "Minion" and needs.tags == []
    assert sf.read_line("15% increased Totem Damage", RULES).owner == "Totem"


def test_conversion_and_extra_damage_name_what_they_add_and_take():
    needs = sf.read_line("Gain 25% of Cold Damage as Extra Fire Damage", RULES)
    assert needs.adds == ["fire"] and needs.from_types == ["cold"]
    assert sf.read_line("Adds 5 to 9 Cold Damage to Attacks", RULES).adds == ["cold"]


# -- what the build deals --------------------------------------------------------------------------------------

def test_damage_types_come_from_tags_conversions_and_the_weapon_of_an_attack():
    skill = sf.skill_from(LIGHTNING_ARROW, RULES)
    assert set(skill.types) == {"lightning", "physical"} and skill.weapons == {"Bows"}
    assert any("Converts 80" in source for source in skill.types["lightning"])
    assert set(sf.skill_from(SPARK, RULES).types) == {"lightning"}          # a spell uses no weapon


def test_gear_and_passives_add_types_only_to_the_skills_they_name():
    sources = [("gear Rings", "Adds 5 to 9 Cold Damage to Attacks"), ("gear Wand", "Adds 3 to 4 Fire Damage to Spells"),
               ("passive A", "Minions gain 10% of Physical Damage as Chaos Damage")]
    skill = sf.skill_from(LEAP_SLAM, RULES, sources=sources)
    assert set(skill.types) == {"physical", "cold"}


def test_a_source_can_feed_another_and_needs_its_own_type_first():
    chain = [("passive B", "Gain 10% of Cold Damage as Extra Fire Damage"), ("gear Rings", "Adds 5 to 9 Cold Damage to Attacks")]
    assert set(sf.skill_from(LEAP_SLAM, RULES, sources=chain).types) == {"physical", "cold", "fire"}
    alone = [("passive B", "Gain 10% of Cold Damage as Extra Fire Damage")]
    assert set(sf.skill_from(LEAP_SLAM, RULES, sources=alone).types) == {"physical"}


# -- verdicts --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line, expected", [
    ("20% increased Projectile Damage", sf.FITS),
    ("25% increased Lightning Damage", sf.FITS),
    ("20% increased Elemental Damage", sf.FITS),
    ("20% increased Melee Damage", sf.NOT_FOR_SKILL),
    ("30% increased Spell Damage", sf.NOT_FOR_SKILL),
    ("5% reduced Cast Speed", sf.NOT_DAMAGE),          # a penalty the skill does not get
    ("12% increased Fire Damage", sf.NO_DAMAGE_TYPE),
    ("15% increased Damage with Bows", sf.FITS),
    ("15% increased Damage with Crossbows", sf.NOT_FOR_SKILL),
    ("Minions deal 10% increased Damage", sf.NOT_FOR_SKILL),
    ("30% increased Damage", sf.FITS),
    ("Ignites you inflict deal Damage 15% faster", sf.CANNOT_JUDGE),
    ("+10 to Strength", sf.NOT_DAMAGE),
])
def test_lightning_arrow(line, expected):
    assert verdict(line, LIGHTNING_ARROW) == expected


def test_a_physical_attack_gets_elemental_lines_only_with_a_source():
    # Kinetic Blast in PoE1: an attack that deals physical damage, played with added elemental damage
    assert verdict("10% increased Cold Damage", LEAP_SLAM) == sf.NO_DAMAGE_TYPE
    assert verdict("10% increased Cold Damage", LEAP_SLAM, [("gear Rings", "Adds 5 to 9 Cold Damage to Attacks")]) == sf.FITS
    assert verdict("20% increased Elemental Damage", LEAP_SLAM, [("support X", "Adds 3 to 5 Fire Damage")]) == sf.FITS


def test_weapon_lines_need_an_attack_and_a_known_weapon():
    assert verdict("15% increased Damage with Bows", SPARK) == sf.NOT_FOR_SKILL
    assert verdict("15% increased Damage with Bows", {"name": "Strike", "tags": ["Attack", "Melee"]}) == sf.CANNOT_JUDGE
    assert verdict("15% increased Damage with Two Handed Weapons", LEAP_SLAM) == sf.FITS


def test_minion_lines_fit_a_minion_skill():
    assert verdict("Minions deal 10% increased Damage", RAISE) == sf.FITS
    assert verdict("Minions gain 10% of Physical Damage as Chaos Damage", RAISE) == sf.ADDS_TYPE


def test_a_conversion_needs_the_type_it_takes():
    assert verdict("Gain 25% of Cold Damage as Extra Fire Damage", LIGHTNING_ARROW) == sf.NO_DAMAGE_TYPE
    assert verdict("Gain 6% of Lightning damage as Extra Cold damage", LIGHTNING_ARROW) == sf.ADDS_TYPE
    assert verdict("Adds 3 to 4 Fire Damage to Spells", LEAP_SLAM) == sf.NOT_FOR_SKILL


def test_a_situational_line_keeps_its_clause_in_the_verdict():
    skill = sf.skill_from(LEAP_SLAM, RULES)
    row = sf.judge_line(sf.read_line("30% increased Melee Damage when on Full Life", RULES), skill, RULES)
    assert row["verdict"] == sf.FITS and row["situational"] == "when on Full Life"


# -- a whole passive ------------------------------------------------------------------------------------------

def test_a_passive_fits_when_one_damage_line_fits_and_says_what_does_not():
    skill = sf.skill_from(LEAP_SLAM, RULES)
    careful_aim = sf.judge(["15% increased Accuracy Rating", "20% increased Projectile Damage"], skill, RULES)
    assert careful_aim["verdict"] == sf.FITS and careful_aim["partly"] == ["20% increased Projectile Damage"]


def test_a_passive_without_a_fitting_damage_line_is_flagged_with_its_other_effects():
    skill = sf.skill_from(LIGHTNING_ARROW, RULES)
    brutal = sf.judge(["10% increased Stun Buildup", "16% increased Melee Damage", "+10 to Strength"], skill, RULES)
    assert brutal["verdict"] == sf.NOT_FOR_SKILL and brutal["other_effects"] == ["10% increased Stun Buildup",
                                                                                 "+10 to Strength"]
    heart = sf.judge(["20% increased Cold Damage"], skill, RULES)
    assert heart["verdict"] == sf.NO_DAMAGE_TYPE


@pytest.mark.parametrize("lines, expected", [
    (["+10 to Strength", "3% increased Movement Speed"], sf.NOT_DAMAGE),
    (["Bleeding you inflict deals Damage 10% faster"], sf.CANNOT_JUDGE),
    (["20% increased Melee Damage", "12% increased Fire Damage"], sf.NOT_FOR_SKILL),     # the stronger flag wins
    ([], sf.NOT_DAMAGE),
])
def test_the_verdict_of_a_passive(lines, expected):
    assert sf.judge(lines, sf.skill_from(LIGHTNING_ARROW, RULES), RULES)["verdict"] == expected


# -- real wording from the 0.5.5 tree and modifiers (the independent review's findings) -------------------------

GALVANIC_SHARDS = {"name": "Galvanic Shards", "tags": ["Attack", "Projectile", "Lightning", "Ammunition"],
                   "requires_weapons": ["Crossbows"]}
ICE_STRIKE = {"name": "Ice Strike", "tags": ["Attack", "Melee", "Strike", "Cold"], "requires_weapons": ["Quarterstaves"]}
FLAME_WALL = {"name": "Flame Wall", "tags": ["Spell", "Fire", "AoE"],
              "description": "Creates a wall of fire. Projectiles passing through it also add Lightning damage"}
FULL_CONVERSION = {"name": "Molten Crash", "tags": ["Attack", "Melee", "Fire"],
                   "extra_properties": ["Converts 100 % of Physical damage to Fire damage"]}


@pytest.mark.parametrize("record, line, expected", [
    # conversion passives are their own source ("Converted to")
    (LEAP_SLAM, "10% of Physical Damage Converted to Cold Damage", sf.ADDS_TYPE),
    (LEAP_SLAM, "15% of Physical Damage Converted to Fire Damage while you have at least 150 Devotion", sf.ADDS_TYPE),
    # "Attack and Cast Speed" is either kind
    (LEAP_SLAM, "8% increased Attack and Cast Speed", sf.FITS),
    (SPARK, "8% increased Attack and Cast Speed", sf.FITS),
    (LEAP_SLAM, "3% increased Attack and Cast Speed with Lightning Skills", sf.NOT_FOR_SKILL),
    (SPARK, "3% increased Attack and Cast Speed with Elemental Skills", sf.FITS),
    # "Cold Skills" is a tag, not a damage type dealt
    (LEAP_SLAM, "+1 to Level of all Cold Skills", sf.NOT_FOR_SKILL),
    (ICE_STRIKE, "+1 to Level of all Cold Skills", sf.FITS),
    # a crossbow skill is not a bow skill; a quarterstaff skill is not a staff skill
    (GALVANIC_SHARDS, "15% increased Damage with Bows", sf.NOT_FOR_SKILL),
    (GALVANIC_SHARDS, "15% increased Damage with Crossbows", sf.FITS),
    (ICE_STRIKE, "15% increased Damage with Quarterstaves", sf.FITS),
    # a minion skill does not get your own damage
    (RAISE, "10% increased Damage", sf.CANNOT_JUDGE),
    (RAISE, "Minions deal 10% increased Damage", sf.FITS),
    # a weapon or "next attack" inside a situational clause still decides
    (SPARK, "20% more Damage against Heavy Stunned Enemies with Maces", sf.NOT_FOR_SKILL),
    (SPARK, "Grants 40% increased Damage to your next Melee Attack", sf.NOT_FOR_SKILL),
    (LEAP_SLAM, "When you Shapeshift to Human form, gain 10% increased Spell Damage", sf.NOT_FOR_SKILL),
    # damage or crit only inside the condition is not a damage line
    (LEAP_SLAM, "Gain 10 Rage when Critically Hit", sf.NOT_DAMAGE),
    (SPARK, "10% chance to Gain Arcane Surge when you deal a Critical Hit", sf.NOT_DAMAGE),
    # defence is not judged as damage
    (SPARK, "Hits against you have 12% reduced Critical Damage Bonus", sf.NOT_DAMAGE),
    (SPARK, "(3—4)% additional Physical Damage Reduction", sf.NOT_DAMAGE),
    (SPARK, "50% of Evasion Rating also grants Elemental Damage reduction", sf.NOT_DAMAGE),
    (SPARK, "+1% to Maximum Resistances of each Elemental Damage Type you have been Hit with Recently", sf.NOT_DAMAGE),
    (SPARK, "-5% to amount of Damage Prevented by Deflection", sf.NOT_DAMAGE),
    (SPARK, "Enemies have an Accuracy Penalty against you based on Distance", sf.NOT_DAMAGE),
    # thorns and "Attacks gain" are not a spell's damage
    (SPARK, "Gain 15% of your maximum Mana as Lightning Thorns Damage", sf.CANNOT_JUDGE),
    (SPARK, "Attacks Gain 25% of Physical Damage as Extra Lightning Damage", sf.NOT_FOR_SKILL),
    # added damage wording
    (LEAP_SLAM, "On Hitting an enemy, gains maximum added Cold damage", sf.ADDS_TYPE),
    # penalties never ask for a replacement
    (SPARK, "15% reduced Spell Damage", sf.PENALTY),
    (LEAP_SLAM, "15% reduced Spell Damage", sf.NOT_DAMAGE),
    # a bonus to companions that also applies to you
    (SPARK, "Increases and Reductions to Companion Damage also apply to you", sf.FITS),
    # debuffs on enemies depend on another effect
    (SPARK, "Enemies you Mark take 10% increased Damage", sf.CANNOT_JUDGE),
    (LEAP_SLAM, "Enemies standing on Chilled Ground take 25% increased Fire Damage", sf.CANNOT_JUDGE),
    # damage with this weapon is attack damage
    (SPARK, "Attacks with this Weapon Penetrate 15% Lightning Resistance", sf.NOT_FOR_SKILL),
    # a fully converted skill: physical bonuses cannot be judged
    (FULL_CONVERSION, "20% increased Physical Damage", sf.CANNOT_JUDGE),
])
def test_real_wording(record, line, expected):
    assert verdict(line, record) == expected


def test_a_skill_description_is_not_a_damage_source():
    assert set(sf.skill_from(FLAME_WALL, RULES).types) == {"fire"}


def test_a_situational_source_is_marked_conditional():
    skill = sf.skill_from(LEAP_SLAM, RULES, sources=[("passive C", "Gain 10% of Damage as Extra Cold Damage while Shapeshifted")])
    assert skill.types["cold"] == ["passive C: Gain 10% of Damage as Extra Cold Damage while Shapeshifted (only while Shapeshifted)"]


def test_extra_damage_of_all_elements_adds_each_element():
    assert sf.read_line("Gain 5% of Damage as Extra Damage of all Elements", RULES).adds == ["cold", "fire", "lightning"]


def test_a_passive_with_a_cannot_judge_line_is_never_replaced():
    skill = sf.skill_from(LIGHTNING_ARROW, RULES)
    result = sf.judge(["16% increased Melee Damage", "15% increased Magnitude of Bleeding you inflict"], skill, RULES)
    assert result["verdict"] == sf.CANNOT_JUDGE and result["partly"] == ["16% increased Melee Damage"]


def test_weapon_requirements_are_whole_names():
    assert sf.skill_from(GALVANIC_SHARDS, RULES).weapons == {"Crossbows"}
    assert sf.skill_from(ICE_STRIKE, RULES).weapons == {"Quarterstaves"}
    assert sf.skill_from({"name": "X", "tags": ["Attack"], "requires_weapons": ["Two Hand Sword"]}, RULES).weapons == {
        "Two Hand Swords"}
