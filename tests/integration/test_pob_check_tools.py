"""pob_check and pob_check_settings on the synthetic routing tree of tests/kg_support.py (Witch:
Heart of Ice 105, Chaos Inoculation 107) with the made-up Path of Building of
tests/pob_check_support.py, through BuildTools and through the MCP server."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import xml.etree.ElementTree as ET

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from src.catalog.spec import load_spec
from src.tools import build_tools as bt
from src.tools import mcp_server
from src.tools.build_tools import BuildTools
from src.tools.build_workflow import BUILD_WORKFLOW, SERVER_INSTRUCTIONS
from src.tools.lookup import BadArgument, LookupService
from src.tools.pob_check import PobCheck
from tests.kg_support import GRAPH_REL, build_full_environment, routing_classes_doc, routing_tree
from tests.pob_check_support import Fetcher, make_pob, wrapper_text

pytestmark = pytest.mark.integration
HAS_LUAJIT = importlib.util.find_spec("lupa") is not None and importlib.util.find_spec("lupa.luajit21") is not None
needs_luajit = pytest.mark.skipif(not HAS_LUAJIT, reason="lupa has no LuaJIT on this system")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    return build_full_environment(tmp_path_factory.mktemp("pob_check_env"), load_spec(), tree=routing_tree(),
                                  classes=routing_classes_doc())


@pytest.fixture
def tools(env, tmp_path):
    out = BuildTools(LookupService(base_dir=env, graph_path=env / GRAPH_REL))
    out.pob = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True)
    return out


class FakeCheck(PobCheck):
    """Records what PoB would be given and answers with `nodes`."""

    def __init__(self, folder, nodes: dict) -> None:
        super().__init__(folder=folder, supported=True)
        self.nodes, self.seen = nodes, []

    def check(self, xml, node_ids):
        self.seen.append((xml, list(node_ids)))
        return {"pob_version": "0.23.1", "wrapper_known": True, "main_skill": "Unearth", "nodes": self.nodes}


def test_off_until_the_user_chooses(tools):
    out = tools.pob_check("Witch", ["Heart of Ice"], ["Unearth"])
    assert out["checked"] is False and "never set up" in out["reason"]
    assert out["settings"]["state"] == "not_asked"


def test_turned_off_is_reported_and_nothing_runs(tools):
    tools.pob.settings_action("disable")
    out = tools.pob_check("Witch", ["Heart of Ice"], ["Unearth"])
    assert out == {"checked": False, "reason": "the user turned the Path of Building check off",
                   "settings": {"supported": True, "state": "off", "pob_folder": None}}


def test_unsupported_system_is_reported(tools, tmp_path):
    tools.pob = PobCheck(folder=tmp_path / "cfg", supported=False)
    out = tools.pob_check("Witch", ["Heart of Ice"], ["Unearth"])
    assert out["checked"] is False and "not on macOS" in out["reason"]


def test_verdicts_name_the_targets_as_the_user_wrote_them(tools, tmp_path):
    fake = FakeCheck(tmp_path / "cfg", {"105": {"status": "effect", "changes": ["damage"]},
                                        "107": {"status": "no_effect", "changes": []}})
    fake.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    tools.pob = fake
    out = tools.pob_check("女巫", ["冰之心", "Chaos Inoculation"], ["Unearth"])
    assert out["checked"] is True and out["pob_version"] == "0.23.1"
    assert out["no_effect"] == ["Chaos Inoculation"]
    assert out["effect"] == [{"name": "冰之心", "changes": ["damage"]}]
    assert out["not_judged"] == [] and "no_damage" not in out and "wrapper_untested" not in out
    assert "give none of PoB's numbers" in out["note"] and "Read its text first" in out["note"]
    xml, ids = fake.seen[0]
    assert ids == ["105", "107"]                         # targets only, not the road between them
    spec = ET.fromstring(xml).find("Tree/Spec").attrib
    assert {"105", "107"} <= set(spec["nodes"].split(","))


def test_no_damage_and_unknown_nodes_are_listed_apart(tools, tmp_path):
    fake = FakeCheck(tmp_path / "cfg", {"105": {"status": "no_damage", "changes": []},
                                        "107": {"status": "missing", "changes": []}})
    fake.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    tools.pob = fake
    out = tools.pob_check("Witch", ["Heart of Ice", "Chaos Inoculation"], ["Unearth"])
    assert out["no_effect"] == [] and out["not_judged"] == ["Chaos Inoculation"]
    assert out["no_damage"] == ["Heart of Ice"] and "weapon" in out["no_damage_reason"]


def test_an_unknown_status_is_not_judged_never_dropped(tools, tmp_path):
    fake = FakeCheck(tmp_path / "cfg", {"105": {"status": "something_new"}})
    fake.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    tools.pob = fake
    out = tools.pob_check("Witch", ["Heart of Ice", "Chaos Inoculation"], ["Unearth"])
    assert out["not_judged"] == ["Heart of Ice", "Chaos Inoculation"]       # 107 had no row at all
    assert out["no_effect"] == [] and out["effect"] == []


def test_config_reaches_the_build_pob_judges(tools, tmp_path):
    fake = FakeCheck(tmp_path / "cfg", {})
    fake.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    tools.pob = fake
    tools.pob_check("Witch", ["Heart of Ice"], ["Unearth"], config=False)
    assert ET.fromstring(fake.seen[0][0]).find("Config") is None or \
        not ET.fromstring(fake.seen[0][0]).findall("Config/ConfigSet/Input")


def test_a_failed_run_is_reported_and_the_build_stands(tools, tmp_path):
    tools.pob.fetch = Fetcher(text="not the wrapper")
    tools.pob.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    out = tools.pob_check("Witch", ["Heart of Ice"], ["Unearth"])
    assert out == {"checked": False, "reason": "https://raw.githubusercontent.com/PathOfBuildingCommunity/"
                   "PathOfBuilding-PoE2/v0.24.0/src/HeadlessWrapper.lua did not return PoB's HeadlessWrapper.lua"}


def test_targets_are_needed(tools, tmp_path):
    tools.pob.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    with pytest.raises(BadArgument, match="target passives"):
        tools.pob_check("Witch", None, ["Unearth"])


def test_export_pob_is_unchanged_by_the_split(tools):
    out = tools.export_pob("Witch", ["Heart of Ice"], ["Unearth"])
    assert set(out) >= {"code", "summary", "notes", "not_exported"} and out["summary"]["main_skill"] == "Unearth"


@needs_luajit
def test_the_whole_way_with_the_fake_pob(tools, tmp_path):
    tools.pob.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    out = tools.pob_check("Witch", ["Heart of Ice", "Chaos Inoculation"], ["Unearth"])
    assert out["checked"] is True and out["main_skill_in_pob"] == "Unearth"
    assert out["effect"] == [{"name": "Heart of Ice", "changes": ["damage"]},
                             {"name": "Chaos Inoculation", "changes": ["defence"]}]
    assert out["no_effect"] == [] and out["pob_version"] == "0.24.0"
    assert "not tested with POBG" in out["wrapper_untested"]
    assert (tmp_path / "cfg" / "pob" / "HeadlessWrapper-0.24.0.lua").read_text(encoding="utf-8") == wrapper_text()


# -- through the MCP server ---------------------------------------------------------------------------


def call(name, args):
    return asyncio.run(mcp_server.server.call_tool(name, args))


@pytest.fixture
def served(tools, monkeypatch):
    monkeypatch.setattr(mcp_server, "build_tools", lambda: tools)
    return tools


def test_mcp_settings_status_and_enable(served, tmp_path):
    status = json.loads(call("pob_check_settings", {}).content[0].text)
    assert status["state"] == "not_asked"
    on = call("pob_check_settings", {"action": "enable", "folder": str(make_pob(tmp_path / "PoB"))})
    assert on.is_error is False and json.loads(on.content[0].text)["state"] == "on"


def test_mcp_settings_errors_reach_the_model(served, tmp_path):
    with pytest.raises(ToolError, match="is not a folder; set the folder again"):
        call("pob_check_settings", {"action": "enable", "folder": str(tmp_path / "nowhere")})


def test_mcp_pob_check_when_off(served):
    res = call("pob_check", {"class_name": "Witch", "targets": ["Heart of Ice"], "skills": ["Unearth"]})
    assert res.is_error is False and json.loads(res.content[0].text)["checked"] is False


def test_workflow_and_instructions_mention_the_optional_check():
    assert "pob_check_settings" in BUILD_WORKFLOW and "ask the user once" in BUILD_WORKFLOW
    assert "only if pob_check_settings says on" in SERVER_INSTRUCTIONS
    assert bt.POB_CHECK_NOTE.startswith("no_effect: taking the passive away changed nothing")
    assert "whose text does nothing PoB leaves out" in BUILD_WORKFLOW
