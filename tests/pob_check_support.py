"""A made-up Path of Building for the PoB check tests: a folder with manifest.xml and a fake
HeadlessWrapper.lua (Lua) that loads the build XML, allocates every node it lists, and answers
GetMiscCalculator like PoB: taking node 105 away lowers TotalDPS, 107 Life, 111 the area of effect,
110 the minion's damage; anything else changes nothing. Node 9999 exists but is never allocated.
It prints to stdout, as PoB does, and tries to write and delete files in its folder."""

from __future__ import annotations

from pathlib import Path

DAMAGE_NODE, DEFENCE_NODE, IDLE_NODE, UNALLOCATED_NODE = 105, 107, 112, 9999
AREA_NODE, MINION_NODE = 111, 110          # change only an output POBG has no name for, or the minion's
STDOUT_MARK = "fake PoB says hello on stdout"
VERSION = "0.24.0"                         # not a tested version: its wrapper has no known SHA-256

FAKE_WRAPPER = r"""
-- a stand-in for PoB's HeadlessWrapper.lua (it defines SetMainObject too)
function SetMainObject() end
print("__MARK__")
-- a PoB that tries to write into its own folder: POBG must refuse it
local f = io.open("written_by_pob.txt", "w")
if f then f:write("x") f:close() end
os.remove("manifest.xml")
local BASE_DPS = __DPS__
local function outputs()
  -- hit chance and speed stay above 0 even when there is no damage, as in PoB without a weapon
  return { TotalDPS = BASE_DPS, HitChance = 100, Speed = 1.2, Life = 50, Str = 10, AreaOfEffectRadius = 10,
           Minion = { TotalDPS = BASE_DPS / 20 } }   -- no damage means no minion damage either
end
function loadBuildFromXML(xml, name)
  local nodes, alloc = {}, {}
  for id in xml:match('nodes="([^"]*)"'):gmatch("%d+") do
    local node = { id = tonumber(id) }
    nodes[node.id] = node
    alloc[node.id] = node
  end
  nodes[__UNALLOCATED__] = { id = __UNALLOCATED__ }
  build = { spec = { nodes = nodes, allocNodes = alloc },
            calcsTab = { mainEnv = { player = { mainSkill = { activeEffect = { grantedEffect = { name = "Unearth" } } } } } } }
  function build.calcsTab:GetMiscCalculator()
    return function(opts)
      local out = outputs()
      for node in pairs(opts.removeNodes) do
        if node.id == __DAMAGE__ and BASE_DPS > 0 then out.TotalDPS = BASE_DPS - 10 end
        if node.id == __DEFENCE__ then out.Life = 40 end
        if node.id == __AREA__ then out.AreaOfEffectRadius = 8 end
        if node.id == __MINION__ and BASE_DPS > 0 then out.Minion.TotalDPS = 4 end
      end
      return out
    end, outputs()
  end
end
"""
BROKEN_WRAPPER = "function SetMainObject() end\nerror('this PoB is broken')\n"
SILENT_WRAPPER = "function SetMainObject() end\n"      # starts, but never defines loadBuildFromXML


def wrapper_text(dps: int = 100) -> str:
    return (FAKE_WRAPPER.replace("__MARK__", STDOUT_MARK).replace("__DPS__", str(dps))
            .replace("__DAMAGE__", str(DAMAGE_NODE)).replace("__DEFENCE__", str(DEFENCE_NODE))
            .replace("__UNALLOCATED__", str(UNALLOCATED_NODE)).replace("__AREA__", str(AREA_NODE))
            .replace("__MINION__", str(MINION_NODE)))


def make_pob(folder: Path, version: str = VERSION) -> Path:
    """A Path of Building folder: manifest.xml with `version`, and the folders PoB's Lua path uses."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.xml").write_text(f'<?xml version="1.0"?>\n<PoBVersion><Version number="{version}" />'
                                         "</PoBVersion>\n", encoding="utf-8")
    (folder / "lua").mkdir(exist_ok=True)
    return folder


def make_poecharm(folder: Path, version: str = VERSION) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "PoeCharm3.exe").write_bytes(b"")
    make_pob(folder / "PathOfBuildingCommunity-PoE2-Portable", version)
    return folder


def build_xml(node_ids: list[int]) -> str:
    return (f'<PathOfBuilding2><Tree><Spec nodes="{",".join(map(str, node_ids))}"/></Tree></PathOfBuilding2>')


class Fetcher:
    """Answers every URL with `text` and records the URLs."""

    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.text = wrapper_text() if text is None else text
        self.error = error
        self.urls: list[str] = []

    def __call__(self, url: str) -> str:
        self.urls.append(url)
        if self.error:
            raise self.error
        return self.text
