"""pob_check.py: where the settings live, the stored choice, the PoB folder and version, the wrapper
download, and the child process (with a fake runner; the real child is in test_pob_headless.py)."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from src.tools import pob_check as pc
from src.tools.lookup import BadArgument
from src.tools.pob_check import CheckUnavailable, PobCheck, config_dir, parse_version
from tests.pob_check_support import Fetcher, make_poecharm, make_pob, wrapper_text

# -- where the settings live --------------------------------------------------------------------------


def test_config_dir_on_windows_uses_appdata(tmp_path):
    assert config_dir("win32", {"APPDATA": str(tmp_path)}, tmp_path / "home") == tmp_path / "pobg"


def test_config_dir_on_windows_without_appdata_falls_back_to_the_home_folder(tmp_path):
    assert config_dir("win32", {}, tmp_path) == tmp_path / "AppData" / "Roaming" / "pobg"


def test_config_dir_on_linux_follows_xdg_then_dot_config(tmp_path):
    assert config_dir("linux", {"XDG_CONFIG_HOME": str(tmp_path / "x")}, tmp_path) == tmp_path / "x" / "pobg"
    assert config_dir("linux", {}, tmp_path) == tmp_path / ".config" / "pobg"


def test_config_dir_is_none_on_macos(tmp_path):
    assert config_dir("darwin", {"HOME": str(tmp_path)}, tmp_path) is None


def test_macos_check_is_unsupported_and_writes_nothing():
    check = PobCheck(platform="darwin")
    assert check.supported is False
    assert check.status() == {"supported": False, "state": "not_asked", "pob_folder": None, "reason": pc.UNSUPPORTED}
    with pytest.raises(CheckUnavailable, match="not on macOS"):
        check.settings_action("disable")


@pytest.mark.parametrize("text, expected", [("0.23.1", (0, 23, 1)), ("0.24", (0, 24, 0)), ("1.2.3-beta", (1, 2, 3)),
                                            ("", None), (None, None), ("v0.23.1", None)])
def test_parse_version(text, expected):
    assert parse_version(text) == expected


# -- the stored choice --------------------------------------------------------------------------------


def test_never_asked_until_a_choice_is_saved(tmp_path):
    check = PobCheck(folder=tmp_path / "cfg", supported=True)
    assert check.settings() == {}
    assert check.status()["state"] == "not_asked"
    assert not (tmp_path / "cfg").exists()


def test_disable_is_remembered(tmp_path):
    check = PobCheck(folder=tmp_path / "cfg", supported=True)
    assert check.settings_action("disable")["state"] == "off"
    assert json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8")) == {"pob_check": "off"}
    assert PobCheck(folder=tmp_path / "cfg", supported=True).status()["state"] == "off"


def test_enable_with_a_pob_folder_saves_it_and_reports_the_version(tmp_path):
    pob = make_pob(tmp_path / "PoB", "0.23.4")
    out = PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", f"  {pob}  ")
    assert json.loads((tmp_path / "cfg" / "settings.json").read_text(encoding="utf-8")) == {
        "pob_check": "on", "pob_folder": str(pob)}
    assert out["state"] == "on" and out["pob_version"] == "0.23.4"
    assert out["pob_folder"] == str(pob) and out["pob_dir"] == str(pob)


def test_enable_with_a_poecharm_folder_uses_the_pob_inside(tmp_path):
    charm = make_poecharm(tmp_path / "PoeCharm2")
    out = PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", str(charm))
    assert out["pob_dir"] == str(charm / "PathOfBuildingCommunity-PoE2-Portable")
    assert out["pob_folder"] == str(charm)


def test_enable_refuses_an_old_pob_and_saves_nothing(tmp_path):
    pob = make_pob(tmp_path / "PoB", "0.11.2")
    check = PobCheck(folder=tmp_path / "cfg", supported=True)
    with pytest.raises(CheckUnavailable, match=r"0\.11\.2 is older than 0\.23\.1.*update-pob"):
        check.settings_action("enable", str(pob))
    assert check.settings() == {}


def test_enable_refuses_a_folder_that_is_not_pob(tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(CheckUnavailable, match="neither manifest.xml"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", str(tmp_path / "empty"))


def test_enable_refuses_an_unreadable_version(tmp_path):
    pob = tmp_path / "PoB"
    pob.mkdir()
    (pob / "manifest.xml").write_text("<PoBVersion/>", encoding="utf-8")
    with pytest.raises(CheckUnavailable, match="could not be read"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", str(pob))


@pytest.mark.parametrize("folder", [None, "", "   "])
def test_enable_needs_a_folder(tmp_path, folder):
    with pytest.raises(BadArgument, match="needs the Path of Building"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", folder)


def test_enable_refuses_a_very_long_folder(tmp_path):
    with pytest.raises(BadArgument, match="longer than"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", "x" * (pc.MAX_FOLDER_LEN + 1))


def test_unknown_action_is_refused(tmp_path):
    with pytest.raises(BadArgument, match="status, enable, disable"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("delete")


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", '{"pob_check": "maybe"}', '{"pob_check": "on"}',
                                     '{"pob_check": "on", "pob_folder": 3}', '{"pob_check": "on", "pob_folder": " "}'])
def test_a_damaged_settings_file_counts_as_never_asked(tmp_path, content):
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "settings.json").write_text(content, encoding="utf-8")
    assert PobCheck(folder=tmp_path / "cfg", supported=True).status()["state"] == "not_asked"


def test_settings_that_cannot_be_saved_are_reported(tmp_path):
    (tmp_path / "cfg").write_text("a file where the folder should be", encoding="utf-8")
    with pytest.raises(CheckUnavailable, match="could not be saved"):
        PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("disable")


def test_a_relative_folder_is_stored_as_an_absolute_one(tmp_path, monkeypatch):
    make_pob(tmp_path / "PoB")
    monkeypatch.chdir(tmp_path)
    out = PobCheck(folder=tmp_path / "cfg", supported=True).settings_action("enable", "PoB")
    assert out["pob_folder"] == str(tmp_path / "PoB")


def test_status_reports_a_pob_folder_that_went_away(tmp_path):
    pob = make_pob(tmp_path / "PoB")
    check = PobCheck(folder=tmp_path / "cfg", supported=True)
    check.settings_action("enable", str(pob))
    (pob / "manifest.xml").unlink()
    out = check.status()
    assert out["state"] == "on" and "pob_version" not in out and "set the folder again" in out["problem"]


# -- the wrapper --------------------------------------------------------------------------------------


def test_wrapper_is_downloaded_once_per_version_with_the_licence(tmp_path):
    fetch = Fetcher()
    check = PobCheck(folder=tmp_path / "cfg", fetch=fetch, supported=True)
    first = check.wrapper((0, 24, 0))
    again = check.wrapper((0, 24, 0))
    path = tmp_path / "cfg" / "pob" / "HeadlessWrapper-0.24.0.lua"
    assert first == again == (path, False)              # an untested version: no known copy to compare
    assert fetch.urls == ["https://raw.githubusercontent.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/"
                          "v0.24.0/src/HeadlessWrapper.lua"]
    assert path.read_text(encoding="utf-8") == wrapper_text()
    assert "MIT License" in (path.parent / "LICENSE-PathOfBuilding.txt").read_text(encoding="utf-8")
    check.wrapper((0, 25, 0))
    assert fetch.urls[-1].endswith("/v0.25.0/src/HeadlessWrapper.lua")


def known(monkeypatch, version: str, text: str) -> None:
    monkeypatch.setitem(pc.KNOWN_WRAPPERS, version, hashlib.sha256(text.encode("utf-8")).hexdigest())


def test_a_tested_version_matching_its_known_copy_is_used(tmp_path, monkeypatch):
    known(monkeypatch, "0.24.0", wrapper_text())
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True)
    assert check.wrapper((0, 24, 0))[1] is True


def test_a_tested_version_with_a_different_download_is_refused_and_not_kept(tmp_path, monkeypatch):
    known(monkeypatch, "0.24.0", "something else")
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True)
    with pytest.raises(CheckUnavailable, match="not the known copy"):
        check.wrapper((0, 24, 0))
    assert not (tmp_path / "cfg" / "pob").exists()


def test_a_cached_wrapper_that_changed_is_refused(tmp_path, monkeypatch):
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True)
    path, _ = check.wrapper((0, 24, 0))
    known(monkeypatch, "0.24.0", wrapper_text())
    path.write_text(wrapper_text() + "-- changed\n", encoding="utf-8")
    with pytest.raises(CheckUnavailable, match="SHA-256 differs"):
        check.wrapper((0, 24, 0))


def test_the_known_copy_of_0_23_1_is_listed():
    assert pc.KNOWN_WRAPPERS["0.23.1"] == "39b47bc372ae2a96e8d719b1ae2a0c778218f2144b5225253cab0a1c0d9dfc63"


def test_an_oversized_download_is_refused(tmp_path):
    big = wrapper_text() + "-- " + "x" * pc.MAX_WRAPPER_BYTES
    with pytest.raises(CheckUnavailable, match="did not return"):
        PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(text=big), supported=True).wrapper((0, 24, 0))


def test_a_wrapper_folder_that_cannot_be_written_is_reported(tmp_path):
    (tmp_path / "cfg").mkdir()
    (tmp_path / "cfg" / "pob").write_text("a file where the folder should be", encoding="utf-8")
    with pytest.raises(CheckUnavailable, match="could not be kept"):
        PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), supported=True).wrapper((0, 24, 0))


def test_wrapper_download_failure_is_reported_and_nothing_is_cached(tmp_path):
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(error=requests.ConnectionError("offline")), supported=True)
    with pytest.raises(CheckUnavailable, match="could not be downloaded.*offline"):
        check.wrapper((0, 24, 0))
    assert not (tmp_path / "cfg" / "pob").exists()


def test_a_page_that_is_not_the_wrapper_is_refused(tmp_path):
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(text="<html>404</html>"), supported=True)
    with pytest.raises(CheckUnavailable, match="did not return"):
        check.wrapper((0, 24, 0))
    assert not (tmp_path / "cfg" / "pob").exists()


# -- the check and the child process --------------------------------------------------------------


class Runner:
    """Stands in for subprocess.run: writes `result` to the result file (unless None) and records the call."""

    def __init__(self, result: dict | None = None, stdout: str = "", timeout: bool = False) -> None:
        self.result, self.stdout, self.timeout = result, stdout, timeout
        self.calls: list[dict] = []

    def __call__(self, args, **kwargs):
        self.calls.append({"args": args, **kwargs})
        if self.timeout:
            raise subprocess.TimeoutExpired(args, kwargs["timeout"])
        if self.result is not None:
            Path(args[-1]).write_text(json.dumps(self.result), encoding="utf-8")
        return SimpleNamespace(stdout=self.stdout, stderr="", returncode=0 if (self.result or {}).get("ok") else 1)


def enabled(tmp_path, runner) -> PobCheck:
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), runner=runner, supported=True)
    check.settings_action("enable", str(make_pob(tmp_path / "PoB")))
    return check


def test_check_refuses_when_never_set_up_or_turned_off(tmp_path):
    runner = Runner({"ok": True, "nodes": {}})
    check = PobCheck(folder=tmp_path / "cfg", fetch=Fetcher(), runner=runner, supported=True)
    with pytest.raises(CheckUnavailable, match="never set up"):
        check.check("<x/>", ["1"])
    check.settings_action("disable")
    with pytest.raises(CheckUnavailable, match="turned the Path of Building check off"):
        check.check("<x/>", ["1"])
    assert runner.calls == []


def test_check_runs_the_child_with_the_request_on_stdin(tmp_path):
    runner = Runner({"ok": True, "main_skill": "Unearth", "nodes": {"105": {"status": "effect", "changes": ["damage"]}}})
    out = enabled(tmp_path, runner).check("<PathOfBuilding2/>", [105])
    assert out == {"pob_version": "0.24.0", "wrapper_known": False, "main_skill": "Unearth",
                   "nodes": {"105": {"status": "effect", "changes": ["damage"]}}}
    call = runner.calls[0]
    assert call["args"][1:3] == ["-m", "src.tools.pob_headless"]
    assert call["capture_output"] is True and call["timeout"] == pc.TIMEOUT_SECONDS
    assert call["creationflags"] == pc.NO_WINDOW
    assert json.loads(call["input"]) == {"pob_dir": str(tmp_path / "PoB"),
                                         "wrapper": str(tmp_path / "cfg" / "pob" / "HeadlessWrapper-0.24.0.lua"),
                                         "xml": "<PathOfBuilding2/>", "nodes": ["105"]}


def test_a_timeout_is_reported(tmp_path):
    with pytest.raises(CheckUnavailable, match=f"longer than {pc.TIMEOUT_SECONDS} s"):
        enabled(tmp_path, Runner(timeout=True)).check("<x/>", ["1"])


def test_a_child_without_a_result_reports_pobs_error_lines(tmp_path):
    runner = Runner(None, stdout="Loading...\n^1Error: ^0In 'OnFrame': Modules/Calc.lua:3: boom\nok\n")
    with pytest.raises(CheckUnavailable, match=r"without a result \(Error: In 'OnFrame': Modules/Calc.lua:3: boom\)"):
        enabled(tmp_path, runner).check("<x/>", ["1"])


def test_a_failed_child_reports_its_error(tmp_path):
    with pytest.raises(CheckUnavailable, match="Path of Building failed: no loadBuildFromXML"):
        enabled(tmp_path, Runner({"ok": False, "error": "no loadBuildFromXML"})).check("<x/>", ["1"])


def test_an_unsupported_system_never_starts_the_child(tmp_path):
    runner = Runner({"ok": True})
    check = PobCheck(folder=tmp_path / "cfg", runner=runner, supported=False)
    with pytest.raises(CheckUnavailable, match="LuaJIT"):
        check.check("<x/>", ["1"])
    assert runner.calls == []


def test_a_child_that_cannot_start_is_reported(tmp_path):
    def runner(args, **kwargs):
        raise FileNotFoundError("no python")
    check = enabled(tmp_path, Runner())
    check.runner = runner
    with pytest.raises(CheckUnavailable, match="could not start.*no python"):
        check.check("<x/>", ["1"])


def test_no_window_flag_is_zero_off_windows():
    assert pc.NO_WINDOW == getattr(subprocess, "CREATE_NO_WINDOW", 0)
