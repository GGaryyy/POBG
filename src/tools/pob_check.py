"""
pob_check.py — The optional second check with the user's own Path of Building: whether each target
passive of a build changes anything PoB calculates (main skill damage, defences, attributes).

Off until the user turns it on. The choice and the PoB folder are kept in the user's config folder
(Windows %APPDATA%\\pobg, Linux $XDG_CONFIG_HOME/pobg or ~/.config/pobg), so the question is asked
once. PoB's installers do not ship HeadlessWrapper.lua; it is downloaded once per PoB version from
PoB's GitHub repository (MIT) into the config folder. The user's PoB folder is only read. PoB runs
in a child process (src/tools/pob_headless.py): it prints to stdout, which belongs to the MCP protocol.
macOS is not supported: lupa ships no LuaJIT there, and PoB needs LuaJIT (goto, Lua 5.1 string rules).
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

import requests

from src.scrapers.common import atomic_write_text, fetch_html
from src.tools.lookup import BadArgument, LookupFailed
from src.tools.pob_update import UpdateError, find_install

# ---------------------------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent.parent
CONFIG_FOLDER = "pobg"
SETTINGS_FILE = "settings.json"
WRAPPER_FOLDER = "pob"
ON, OFF = "on", "off"
MIN_VERSION = (0, 23, 1)              # the oldest PoB release the check was tested with
WRAPPER_URL = ("https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/"
               "v{version}/src/HeadlessWrapper.lua")
WRAPPER_LICENCE = ("HeadlessWrapper.lua is part of Path of Building Community (PoE2), "
                   "https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2, MIT License.\n")
WRAPPER_MARK = "SetMainObject"        # a real wrapper defines it; anything else is not the file
MAX_WRAPPER_BYTES = 64 * 1024         # the 0.23.1 wrapper is under 6 KB
# SHA-256 of HeadlessWrapper.lua for the PoB versions the check was tested with. A tested version whose
# download differs is refused; another version is used and reported as not checked against a known copy.
KNOWN_WRAPPERS = {"0.23.1": "39b47bc372ae2a96e8d719b1ae2a0c778218f2144b5225253cab0a1c0d9dfc63"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)     # Windows: no console window for the child
TIMEOUT_SECONDS = 120
MAX_MESSAGE = 400
MAX_FOLDER_LEN = 400
VERSION_PARTS = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?")
POB_COLOUR = re.compile(r"\^(?:\d|x[0-9A-Fa-f]{6})")
ACTIONS = ("status", "enable", "disable")
UNSUPPORTED = ("the Path of Building check needs LuaJIT, which POBG has on Windows and Linux only "
               "(not on macOS)")
NOT_ON = ("the Path of Building check was never set up: ask the user once whether to use their own Path of "
          "Building as a second check, then call pob_check_settings (enable with the folder, or disable)")
TURNED_OFF = "the user turned the Path of Building check off"

Fetcher = Callable[[str], str]


class CheckUnavailable(LookupFailed):
    """The check cannot run now; the message says why and what to do."""


# ---------------------------------------------------------------------------
# WHERE THINGS ARE
# ---------------------------------------------------------------------------


def config_dir(platform: str = sys.platform, env: dict[str, str] | None = None, home: Path | None = None) -> Path | None:
    """The user's config folder for POBG; None on macOS (not supported)."""
    env = os.environ if env is None else env
    home = Path.home() if home is None else home
    if platform == "darwin":
        return None
    if platform.startswith("win"):
        return Path(env["APPDATA"]) / CONFIG_FOLDER if env.get("APPDATA") else home / "AppData" / "Roaming" / CONFIG_FOLDER
    base = Path(env["XDG_CONFIG_HOME"]) if env.get("XDG_CONFIG_HOME") else home / ".config"
    return base / CONFIG_FOLDER


def luajit_available() -> bool:
    try:
        return importlib.util.find_spec("lupa.luajit21") is not None
    except ImportError:
        return False


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = VERSION_PARTS.match(text or "")
    if not match:
        return None
    return int(match.group(1)), int(match.group(2)), int(match.group(3) or 0)


def _version_text(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))


# ---------------------------------------------------------------------------
# THE CHECK
# ---------------------------------------------------------------------------


class PobCheck:
    """Settings, the wrapper and the child process. `folder` is where the settings live (tests pass a
    temporary one); `fetch` downloads the wrapper; `runner` runs the child process."""

    def __init__(self, folder: Path | None = None, fetch: Fetcher | None = None, runner=None,
                 supported: bool | None = None, platform: str = sys.platform) -> None:
        self.folder = folder if folder is not None else config_dir(platform)
        self.fetch = fetch or (lambda url: fetch_html(url))
        self.runner = runner or subprocess.run
        self.supported = (self.folder is not None and luajit_available()) if supported is None else supported

    # -- settings ---------------------------------------------------------------

    def settings(self) -> dict:
        """The stored choice, or {} when the user was never asked (also when the file is unreadable)."""
        path = self._settings_path()
        if path is None or not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict) or data.get("pob_check") not in (ON, OFF):
            return {}
        if data["pob_check"] == ON and not (isinstance(data.get("pob_folder"), str) and data["pob_folder"].strip()):
            return {}
        return data

    def status(self) -> dict:
        stored = self.settings()
        out = {"supported": self.supported, "state": stored.get("pob_check", "not_asked"),
               "pob_folder": stored.get("pob_folder")}
        if not self.supported:
            out["reason"] = UNSUPPORTED
            return out
        if out["state"] == ON:
            try:
                out["pob_version"] = _version_text(self._install(stored["pob_folder"])[1])
            except CheckUnavailable as exc:
                out["problem"] = str(exc)
        return out

    def settings_action(self, action: str, folder: str | None = None) -> dict:
        if action not in ACTIONS:
            raise BadArgument(f"action must be one of {', '.join(ACTIONS)}")
        if action == "status":
            return self.status()
        if not self.supported:
            raise CheckUnavailable(UNSUPPORTED)
        if action == "disable":
            self._save({"pob_check": OFF})
            return self.status()
        if folder in (None, "") or not str(folder).strip():
            raise BadArgument("enable needs the Path of Building (or PoeCharm2) folder")
        if len(str(folder)) > MAX_FOLDER_LEN:
            raise BadArgument(f"folder is longer than {MAX_FOLDER_LEN} characters")
        install = self._find(str(folder).strip())
        pob_dir, _ = self._install(str(install.folder))
        self._save({"pob_check": ON, "pob_folder": str(install.folder)})
        return {**self.status(), "pob_dir": str(pob_dir)}

    def _save(self, data: dict) -> None:
        path = self._settings_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
        except OSError as exc:
            raise CheckUnavailable(f"the settings could not be saved in {path.parent} ({exc})") from exc

    def _settings_path(self) -> Path | None:
        return self.folder / SETTINGS_FILE if self.folder is not None else None

    # -- PoB --------------------------------------------------------------------

    def _find(self, folder: str):
        try:
            return find_install(Path(folder))
        except UpdateError as exc:
            raise CheckUnavailable(f"{exc}; set the folder again with pob_check_settings enable") from exc

    def _install(self, folder: str) -> tuple[Path, tuple[int, int, int]]:
        """(the folder PoB's Lua files are in, its version), or CheckUnavailable."""
        install = self._find(folder)
        version = parse_version(install.version)
        if version is None:
            raise CheckUnavailable(f"the Path of Building version in {install.pob_dir} could not be read")
        if version < MIN_VERSION:
            raise CheckUnavailable(f"Path of Building {_version_text(version)} is older than "
                                   f"{_version_text(MIN_VERSION)}, the oldest this check was tested with; "
                                   "update it with /pobg:update-pob")
        return install.pob_dir, version

    def wrapper(self, version: tuple[int, int, int]) -> tuple[Path, bool]:
        """(HeadlessWrapper.lua of this PoB version, whether it matches a known copy), downloaded once
        into the config folder. A cached copy is checked again on every use."""
        name = _version_text(version)
        target = self.folder / WRAPPER_FOLDER / f"HeadlessWrapper-{name}.lua"
        try:
            if target.exists():
                return target, _known(name, target.read_text(encoding="utf-8"), target)
            url = WRAPPER_URL.format(version=name)
            try:
                text = self.fetch(url)
            except requests.RequestException as exc:
                raise CheckUnavailable(f"HeadlessWrapper.lua could not be downloaded from {url} ({exc})") from exc
            if WRAPPER_MARK not in text or len(text.encode("utf-8")) > MAX_WRAPPER_BYTES:
                raise CheckUnavailable(f"{url} did not return PoB's HeadlessWrapper.lua")
            known = _known(name, text, url)
            target.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(target.parent / "LICENSE-PathOfBuilding.txt", WRAPPER_LICENCE)
            atomic_write_text(target, text)
        except OSError as exc:
            raise CheckUnavailable(f"HeadlessWrapper.lua could not be kept in {target.parent} ({exc})") from exc
        return target, known

    def check(self, xml: str, node_ids: list[str]) -> dict:
        """{"pob_version", "main_skill", "nodes"} from the user's PoB; CheckUnavailable when the check
        is off, not supported or fails."""
        if not self.supported:
            raise CheckUnavailable(UNSUPPORTED)
        stored = self.settings()
        if stored.get("pob_check") != ON:
            raise CheckUnavailable(NOT_ON if not stored else TURNED_OFF)
        pob_dir, version = self._install(stored["pob_folder"])
        wrapper, known = self.wrapper(version)
        request = {"pob_dir": str(pob_dir), "wrapper": str(wrapper), "xml": xml, "nodes": [str(n) for n in node_ids]}
        return {"pob_version": _version_text(version), "wrapper_known": known, **self._run(request)}

    def _run(self, request: dict) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            result_file = Path(tmp) / "result.json"
            try:
                done = self.runner([sys.executable, "-m", "src.tools.pob_headless", str(result_file)],
                                   input=json.dumps(request), capture_output=True, text=True, encoding="utf-8",
                                   errors="replace", timeout=TIMEOUT_SECONDS, cwd=str(BASE_DIR),
                                   creationflags=NO_WINDOW)
            except subprocess.TimeoutExpired as exc:
                raise CheckUnavailable(f"Path of Building took longer than {TIMEOUT_SECONDS} s") from exc
            except OSError as exc:
                raise CheckUnavailable(f"the Path of Building check could not start ({exc})") from exc
            try:
                result = json.loads(result_file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise CheckUnavailable("Path of Building stopped without a result" + _messages(done)) from exc
        if not result.get("ok"):
            raise CheckUnavailable(f"Path of Building failed: {result.get('error')}" + _messages(done))
        return {"main_skill": result.get("main_skill"), "nodes": result.get("nodes") or {}}


def _known(version: str, text: str, where) -> bool:
    """True when the wrapper is the known copy of a tested version, False for an untested version;
    CheckUnavailable when a tested version's wrapper differs."""
    expected = KNOWN_WRAPPERS.get(version)
    if expected is None:
        return False
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != expected:
        raise CheckUnavailable(f"HeadlessWrapper.lua for Path of Building {version} from {where} is not the known "
                               "copy (SHA-256 differs); not run")
    return True


def _messages(done) -> str:
    """PoB's own error lines from the child's output, colour codes removed."""
    text = POB_COLOUR.sub("", f"{getattr(done, 'stdout', '') or ''}\n{getattr(done, 'stderr', '') or ''}")
    lines = [line.strip() for line in text.splitlines() if "error" in line.casefold()]
    return f" ({' | '.join(lines)[:MAX_MESSAGE]})" if lines else ""

