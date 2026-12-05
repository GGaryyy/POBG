"""skill_fit in verify_build, passives_with_stat and modifiers_for, on synthetic data (tests/kg_support.py,
tests/item_support.py). Leap Slam is an attack (Attack, AoE); Unearth a spell (Spell, Minion); Heart of Ice
gives cold and spell damage; Attack Speed gives attack speed."""

from __future__ import annotations

import asyncio
import json

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.catalog.spec import load_spec
from src.tools import mcp_server
from src.tools.build_tools import BuildTools
from src.tools.lookup import BadArgument, LookupService
from tests.item_support import write_item_data
from tests.kg_support import GRAPH_REL, build_full_environment

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    base = build_full_environment(tmp_path_factory.mktemp("fit_env"), load_spec())
    write_item_data(base)
    return base


@pytest.fixture
def tools(env):
    return BuildTools(LookupService(base_dir=env, graph_path=env / GRAPH_REL))


def by_name(entries: list[dict]) -> dict:
    return {e.get("name") or e.get("input"): e for e in entries}


def test_verify_build_says_which_passives_fit_the_first_skill_gem(tools):
    fit = tools.verify_build(gems=["Leap Slam", "Added Fire Damage"], passives=["Heart of Ice", "5"])["skill_fit"]
    assert fit["main_skill"] == "Leap Slam" and fit["tags"] == ["AoE", "Attack"]
    passives = by_name(fit["passives"])
    assert passives["Attack Speed"]["verdict"] == "fits"
    heart = passives["Heart of Ice"]
    assert heart["verdict"] == "not_for_this_skill" and fit["replace"] == ["Heart of Ice"]
    assert {row["verdict"] for row in heart["lines"]} == {"no_damage_of_this_type", "not_for_this_skill"}
    assert fit["damage_types"] == {"physical": ["the weapon's base damage (an attack uses the weapon)"]}


def test_main_skill_picks_another_gem_and_changes_the_verdicts(tools):
    fit = tools.verify_build(gems=["Leap Slam", "Contagion"], passives=["Heart of Ice", "5"],
                             main_skill="Contagion")["skill_fit"]
    passives = by_name(fit["passives"])
    assert fit["main_skill"] == "Contagion"
    assert passives["Heart of Ice"]["verdict"] == "fits" and passives["Heart of Ice"]["partly"] == ["20% increased Cold Damage"]
    assert passives["Attack Speed"]["verdict"] == "not_for_this_skill"
    assert fit["replace"] == ["Attack Speed"] and fit["partly"] == ["Heart of Ice"]


def test_gear_adds_damage_types_and_the_weapon(tools):
    fit = tools.verify_build(gems=["Leap Slam"], passives=["Heart of Ice"],
                             affixes=["Bows: Adds # to # Fire Damage", "Bows: #% increased Attack Speed"])["skill_fit"]
    assert fit["weapons"] == ["Bows"] and "fire" in fit["damage_types"]
    assert fit["damage_types"]["fire"][0].startswith("gear Bows: Adds")
    assert all(entry["verdict"] == "fits" for entry in fit["affixes"])


def test_a_minion_skill_does_not_get_your_own_damage(tools):
    fit = tools.verify_build(gems=["Unearth"], passives=["Heart of Ice", "5"])["skill_fit"]
    assert {p["name"]: p["verdict"] for p in fit["passives"]} == {"Heart of Ice": "cannot_judge",
                                                                  "Attack Speed": "cannot_judge"}
    assert fit["replace"] == []


def test_a_weapon_adds_nothing_to_a_spell(tools):
    fit = tools.verify_build(gems=["Contagion"], affixes=["Bows: Adds # to # Fire Damage"])["skill_fit"]
    assert "fire" not in fit["damage_types"] and fit["affixes"][0]["verdict"] == "not_for_this_skill"


def test_no_skill_gem_means_no_skill_fit_and_a_wrong_main_skill_says_so(tools):
    assert "skill_fit" not in tools.verify_build(passives=["Heart of Ice"])
    assert tools.verify_build(gems=["Leap Slam"], main_skill="Added Fire Damage")["skill_fit"] == {
        "main_skill": "Added Fire Damage", "error": "the main skill is not a verified skill gem"}
    with pytest.raises(BadArgument, match="longer than"):
        tools.verify_build(gems=["Leap Slam"], main_skill="x" * 200)


def test_passives_with_stat_marks_each_node_for_the_main_skill(tools):
    result = tools.fit_marks(tools.lookup.passives_with_stat("spell damage", include_without_page=True), "Leap Slam",
                             "passives")
    assert result["main_skill"]["name"] == "Leap Slam"
    assert result["with_page"] and all(e["fit"]["verdict"] == "not_for_this_skill" for e in result["with_page"])
    assert "Spell" in result["with_page"][0]["fit"]["reason"]


def test_modifiers_for_marks_each_modifier_for_the_main_skill(tools):
    result = tools.fit_marks(tools.items.modifiers_for("Bows"), "Contagion", "modifiers")
    fits = {f["family"]: f["fit"]["verdict"] for f in result["families"]}
    assert fits["IncreasedAttackSpeed"] == "not_for_this_skill" and fits["FireDamage"] == "not_for_this_skill"
    assert fits["Dexterity"] == "not_damage"


def test_fit_marks_refuse_a_main_skill_that_is_not_a_skill_gem(tools):
    with pytest.raises(BadArgument, match="must be a skill gem"):
        tools.fit_marks({"with_page": []}, "Added Fire Damage", "passives")


def test_the_tools_take_main_skill_through_the_server(env, monkeypatch):
    monkeypatch.setattr(mcp_server, "_service", LookupService(base_dir=env, graph_path=env / GRAPH_REL))
    monkeypatch.setattr(mcp_server, "_tools", None)
    verified = asyncio.run(mcp_server.server.call_tool("verify_build", {"gems": ["Leap Slam"], "passives": ["Heart of Ice"]}))
    assert json.loads(verified.content[0].text)["skill_fit"]["replace"] == ["Heart of Ice"]
    mods = asyncio.run(mcp_server.server.call_tool("modifiers_for", {"item": "Bows", "main_skill": "Leap Slam"}))
    assert json.loads(mods.content[0].text)["main_skill"]["name"] == "Leap Slam"
    with pytest.raises(ToolError, match="must be a skill gem"):
        asyncio.run(mcp_server.server.call_tool("passives_with_stat", {"query": "damage", "main_skill": "Nope"}))
