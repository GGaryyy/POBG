"""pob_headless.py: the verdict rules, and the child process on LuaJIT against the made-up PoB of
tests/pob_check_support.py (skipped where lupa has no LuaJIT, as on macOS)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys

import pytest

from src.tools import pob_headless as ph
from src.tools.pob_check import CheckUnavailable, PobCheck
from tests.pob_check_support import (
    AREA_NODE,
    BROKEN_WRAPPER,
    DAMAGE_NODE,
    DEFENCE_NODE,
    IDLE_NODE,
    MINION_NODE,
    SILENT_WRAPPER,
    STDOUT_MARK,
    UNALLOCATED_NODE,
    Fetcher,
    build_xml,
    make_pob,
    wrapper_text,
)

HAS_LUAJIT = importlib.util.find_spec("lupa") is not None and importlib.util.find_spec("lupa.luajit21") is not None
needs_luajit = pytest.mark.skipif(not HAS_LUAJIT, reason="lupa has no LuaJIT on this system")
NODES = [DAMAGE_NODE, DEFENCE_NODE, IDLE_NODE, AREA_NODE, MINION_NODE]


@pytest.fixture(autouse=True)
def quiet(capfd):
    """The fake PoB prints, as PoB does; in-process runs would show it in the test output."""
    return capfd

# -- verdicts -----------------------------------------------------------------------------------------


def test_kinds_of_names_every_kind_that_moved_in_a_fixed_order():
    assert ph.kinds_of(["Str", "TotalDPS"]) == ["damage", "attributes"]
    assert ph.kinds_of(["Minion.TotalDPS", "AreaOfEffectRadius", "Life"]) == ["defence", "minion", "other"]
    assert ph.kinds_of([]) == []


def test_verdicts():
    assert ph.verdict(["TotalDPS"], True) == {"status": "effect", "changes": ["damage"]}
    assert ph.verdict([], True) == {"status": "no_effect", "changes": []}
    # no damage at all: a damage passive cannot be told from a useless one
    assert ph.verdict([], False) == {"status": "no_damage", "changes": []}
    assert ph.verdict(["Life"], False) == {"status": "effect", "changes": ["defence"]}


def test_damage_is_decided_by_damage_totals_only():
    assert {"TotalDPS", "CombinedDPS", "TotalDot", "AverageHit", "Minion.TotalDPS"} <= set(ph.DAMAGE_TOTALS)
    assert not {"Speed", "HitChance", "CritChance"} & set(ph.DAMAGE_TOTALS)


def test_without_luajit_the_child_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(ph, "LUAJIT_MODULE", "lupa.no_such_runtime")
    monkeypatch.setattr(sys, "stdin", io.StringIO("{}"))
    assert ph.main([str(tmp_path / "r.json")]) == 1
    assert "LuaJIT is not available" in json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["error"]


# -- the child on LuaJIT ------------------------------------------------------------------------------


def request(tmp_path, wrapper: str, nodes=NODES) -> dict:
    pob = make_pob(tmp_path / "PoB")
    path = tmp_path / "wrapper.lua"
    path.write_text(wrapper, encoding="utf-8")
    return {"pob_dir": str(pob), "wrapper": str(path), "xml": build_xml(NODES), "nodes": [str(n) for n in nodes]}


def run_main(monkeypatch, tmp_path, req: dict) -> tuple[int, dict]:
    monkeypatch.chdir(tmp_path)          # main() changes folder; monkeypatch puts it back
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(req)))
    code = ph.main([str(tmp_path / "result.json")])
    return code, json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))


@needs_luajit
def test_each_node_gets_a_verdict(monkeypatch, tmp_path):
    req = request(tmp_path, wrapper_text(), [*NODES, UNALLOCATED_NODE, 4242])
    code, out = run_main(monkeypatch, tmp_path, req)
    assert code == 0
    assert out == {"ok": True, "main_skill": "Unearth", "nodes": {
        str(DAMAGE_NODE): {"status": "effect", "changes": ["damage"]},
        str(DEFENCE_NODE): {"status": "effect", "changes": ["defence"]},
        str(IDLE_NODE): {"status": "no_effect", "changes": []},
        str(AREA_NODE): {"status": "effect", "changes": ["other"]},
        str(MINION_NODE): {"status": "effect", "changes": ["minion"]},
        str(UNALLOCATED_NODE): {"status": "not_allocated", "changes": []},
        "4242": {"status": "missing", "changes": []}}}


@needs_luajit
def test_a_build_without_damage_leaves_damage_passives_unjudged(monkeypatch, tmp_path):
    # the fake keeps hit chance and speed above 0 with no damage, as PoB does without a weapon
    _, out = run_main(monkeypatch, tmp_path, request(tmp_path, wrapper_text(dps=0)))
    assert out["nodes"][str(DAMAGE_NODE)] == {"status": "no_damage", "changes": []}
    assert out["nodes"][str(IDLE_NODE)] == {"status": "no_damage", "changes": []}
    assert out["nodes"][str(DEFENCE_NODE)] == {"status": "effect", "changes": ["defence"]}


@needs_luajit
def test_pob_cannot_write_delete_or_run_programs(monkeypatch, tmp_path):
    probe = ("function SetMainObject() end\n"
             "local f, w = io.open('x.txt', 'w'); local a = io.open('manifest.xml', 'a+')\n"
             "local r = io.open('manifest.xml', 'r'); local ok = r ~= nil; if r then r:close() end\n"
             "local rm = os.remove('manifest.xml'); local mv = os.rename('manifest.xml', 'y'); local p = io.popen('ls')\n"
             "if f or a or rm or mv or p or not ok then error('POBG let PoB write') end\n")
    code, out = run_main(monkeypatch, tmp_path, request(tmp_path, probe))
    assert "did not start" in out["error"]                     # it got past every refusal
    assert sorted(p.name for p in (tmp_path / "PoB").iterdir()) == ["lua", "manifest.xml"]


@needs_luajit
def test_a_lua_error_is_reported_not_raised(monkeypatch, tmp_path):
    code, out = run_main(monkeypatch, tmp_path, request(tmp_path, BROKEN_WRAPPER))
    assert code == 1 and out["ok"] is False and "this PoB is broken" in out["error"]


@needs_luajit
def test_a_pob_that_never_starts_is_reported(monkeypatch, tmp_path):
    code, out = run_main(monkeypatch, tmp_path, request(tmp_path, SILENT_WRAPPER))
    assert code == 1 and "did not start" in out["error"]


@needs_luajit
def test_a_missing_pob_folder_is_reported(monkeypatch, tmp_path):
    req = {**request(tmp_path, wrapper_text()), "pob_dir": str(tmp_path / "gone")}
    code, out = run_main(monkeypatch, tmp_path, req)
    assert code == 1 and out["error"].startswith(("FileNotFoundError", "OSError"))


@needs_luajit
def test_the_real_child_process_keeps_pobs_output_off_our_stdout(tmp_path, capfd):
    pob = make_pob(tmp_path / "PoB")
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True)
    check.settings_action("enable", str(pob))
    out = check.check(build_xml(NODES), NODES)
    assert out["nodes"][str(IDLE_NODE)]["status"] == "no_effect"
    assert out["nodes"][str(DAMAGE_NODE)]["changes"] == ["damage"]
    assert STDOUT_MARK not in capfd.readouterr().out
    # the fake PoB tried to write a file and delete manifest.xml: both refused
    assert sorted(p.name for p in pob.iterdir()) == ["lua", "manifest.xml"]


@needs_luajit
def test_the_real_child_process_reports_a_broken_pob(tmp_path):
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(text=BROKEN_WRAPPER), supported=True)
    check.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    with pytest.raises(CheckUnavailable, match="this PoB is broken"):
        check.check(build_xml(NODES), NODES)
