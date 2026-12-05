"""
pob_headless.py — Runs the user's Path of Building without its window (LuaJIT through lupa) and says,
for each passive asked about, whether taking it away changes anything PoB calculates.

Always run as a child process by src/tools/pob_check.py:

    python -m src.tools.pob_headless <result file>      (the request as JSON on stdin)

PoB prints to stdout; in a child process that never reaches the MCP protocol stream. The result
(JSON) goes to the result file. Only which kinds of output changed is reported, never PoB's numbers.
Every number PoB's calculation returns is compared (the minion's too), so a passive is "no_effect"
only when nothing at all changed. Lua's file writing, deleting and program running are refused
before PoB is loaded, so the user's PoB folder stays as it was.
"""

from __future__ import annotations

import importlib
import json
import os
import sys
from pathlib import Path

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

LUAJIT_MODULE = "lupa.luajit21"
MAX_ERROR = 500
# The outputs that say the main skill deals damage at all; without them a damage passive cannot be
# told from a useless one. Speed, hit and critical chance are not damage.
DAMAGE_TOTALS = ("TotalDPS", "CombinedDPS", "TotalDot", "AverageHit", "FullDPS",
                 "Minion.TotalDPS", "Minion.CombinedDPS", "Minion.TotalDot", "Minion.AverageHit")
# Changed outputs are reported by kind; an output not named here counts as "other".
KIND_KEYS = {
    "damage": {"TotalDPS", "CombinedDPS", "TotalDot", "AverageHit", "AverageDamage", "FullDPS", "Speed",
               "CritChance", "CritMultiplier", "HitChance", "WithPoisonDPS", "WithBleedDPS", "WithIgniteDPS",
               "TotalDotDPS", "ImpaleDPS"},
    "defence": {"Life", "EnergyShield", "Mana", "Armour", "Evasion", "FireResist", "ColdResist", "LightningResist",
                "ChaosResist", "BlockChance", "SpellBlockChance", "Ward", "TotalEHP", "LifeRegenRecovery",
                "ManaRegenRecovery", "EnergyShieldRecharge", "EffectiveMovementSpeedMod"},
    "attributes": {"Str", "Dex", "Int", "Spirit"},
}
KIND_ORDER = (*KIND_KEYS, "minion", "other")
MINION_PREFIX = "Minion."
LUA_SETUP = r"""
package.path = "./?.lua;./lua/?.lua;./lua/?/init.lua;" .. package.path
package.preload["lua-utf8"] = function()
  return { find = string.find, gsub = string.gsub, match = string.match, sub = string.sub,
           reverse = string.reverse, len = string.len, lower = string.lower, upper = string.upper,
           next = function() return nil end }
end
package.preload["lzip"] = function() return {} end
arg = {}
-- PoB only reads here: opening a file to write, deleting, renaming and running programs are refused.
local open = io.open
io.open = function(path, mode)
  if mode and mode:find("[wa+]") then return nil, "POBG: writing is not allowed" end
  return open(path, mode)
end
os.remove = function() return nil, "POBG: deleting is not allowed" end
os.rename = function() return nil, "POBG: renaming is not allowed" end
os.execute = function() return nil end
io.popen = function() return nil, "POBG: running programs is not allowed" end
"""
LUA_CHECK = r"""
local TOLERANCE = 1e-9
local function differs(a, b)
  return math.abs(a - b) > TOLERANCE * math.max(1, math.abs(a), math.abs(b))
end
local function changed(base, without, prefix, out)
  for key, value in pairs(base) do
    local other = without[key]
    if type(value) == "number" then
      if type(other) ~= "number" or differs(value, other) then out[#out + 1] = prefix .. key end
    elseif key == "Minion" and prefix == "" and type(value) == "table" and type(other) == "table" then
      changed(value, other, "Minion.", out)
    end
  end
  for key, other in pairs(without) do
    if type(other) == "number" and base[key] == nil then out[#out + 1] = prefix .. key end
  end
  return out
end
function pobgMainSkill()
  local env = build and build.calcsTab and build.calcsTab.mainEnv
  local skill = env and env.player and env.player.mainSkill
  return skill and skill.activeEffect and skill.activeEffect.grantedEffect and skill.activeEffect.grantedEffect.name
end
local calcFunc, base
function pobgPrepare(keys)
  calcFunc, base = build.calcsTab:GetMiscCalculator()
  for i = 1, #keys do
    local key = keys[i]
    local value = base[key]
    if key:sub(1, 7) == "Minion." then value = type(base.Minion) == "table" and base.Minion[key:sub(8)] or nil end
    if type(value) == "number" and value ~= 0 then return true end
  end
  return false
end
function pobgChanged(id)
  local node = build.spec.nodes[tonumber(id)]
  if not node then return "missing" end
  if not build.spec.allocNodes[tonumber(id)] then return "not_allocated" end
  return changed(base, calcFunc({ removeNodes = { [node] = true } }), "", {})
end
"""


class HeadlessError(Exception):
    """PoB could not be started or the build not loaded."""


# ---------------------------------------------------------------------------
# FUNCTIONS
# ---------------------------------------------------------------------------


def kinds_of(keys: list[str]) -> list[str]:
    """The kinds of the changed outputs: damage, defence, attributes, minion, other (in that order)."""
    found = set()
    for key in keys:
        if key.startswith(MINION_PREFIX):
            found.add("minion")
        else:
            found.add(next((kind for kind, names in KIND_KEYS.items() if key in names), "other"))
    return [kind for kind in KIND_ORDER if kind in found]


def verdict(changed: list[str], has_damage: bool) -> dict:
    """"effect" with the kinds that changed; "no_effect" when nothing PoB calculates changed;
    "no_damage" when nothing changed but PoB calculated no damage for the main skill (most often: no
    weapon the skill can use), so a damage passive cannot be told from a useless one."""
    if changed:
        return {"status": "effect", "changes": kinds_of(changed)}
    return {"status": "no_effect" if has_damage else "no_damage", "changes": []}


def load_luajit():
    try:
        return importlib.import_module(LUAJIT_MODULE)
    except ImportError as exc:
        raise HeadlessError(f"LuaJIT is not available on this system ({exc})") from exc


def run(request: dict, luajit) -> dict:
    """{"main_skill", "nodes": {id: {"status", "changes"}}} for the request's PoB folder, wrapper,
    build XML and node ids."""
    os.chdir(request["pob_dir"])
    lua = luajit.LuaRuntime(unpack_returned_tuples=True)
    lua.execute(LUA_SETUP)
    lua.globals().dofile(str(Path(request["wrapper"])))
    load = lua.globals().loadBuildFromXML
    if load is None:
        raise HeadlessError("Path of Building did not start (no loadBuildFromXML); see the PoB messages")
    load(request["xml"], "pobg")
    if lua.eval("build") is None or lua.eval("build.calcsTab") is None:
        raise HeadlessError("Path of Building did not load the build; see the PoB messages")
    lua.execute(LUA_CHECK)
    has_damage = bool(lua.globals().pobgPrepare(lua.table_from(list(DAMAGE_TOTALS))))
    nodes = {}
    for node_id in request["nodes"]:
        changed = lua.globals().pobgChanged(str(node_id))
        if isinstance(changed, str):
            nodes[str(node_id)] = {"status": changed, "changes": []}
        else:
            nodes[str(node_id)] = verdict([str(changed[i]) for i in range(1, len(changed) + 1)], has_damage)
    return {"main_skill": lua.globals().pobgMainSkill(), "nodes": nodes}


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    result_path = Path(argv[0])
    lua_error: type[Exception] = HeadlessError
    try:
        luajit = load_luajit()
        lua_error = luajit.LuaError
        result = {"ok": True, **run(json.load(sys.stdin), luajit)}
    except HeadlessError as exc:
        result = {"ok": False, "error": str(exc)}
    except (lua_error, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        result = {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:MAX_ERROR]}"}
    result_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
