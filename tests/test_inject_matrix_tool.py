import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, call, patch

import pytest

MODULE_PATH = Path(__file__).parents[1] / "tools" / "probes" / "inject_matrix.py"
spec = importlib.util.spec_from_file_location("inject_matrix", MODULE_PATH)
inject_matrix = importlib.util.module_from_spec(spec)
# 1175: pure helper tests do not use the probe's live UIA client; no module leak.
with patch.dict(sys.modules, {"uiautomation": ModuleType("uiautomation")}):
    spec.loader.exec_module(inject_matrix)


@pytest.fixture(autouse=True)
def stub_pyautogui(monkeypatch):
    # Importing the real Windows backend can call desktop APIs.
    monkeypatch.setitem(sys.modules, "pyautogui", ModuleType("pyautogui"))


def test_sentence_comparison_is_exact():
    assert inject_matrix.compare_sentence(inject_matrix.TEXT)
    assert not inject_matrix.compare_sentence(inject_matrix.TEXT + " ")
    assert inject_matrix.summarize(inject_matrix.TEXT) == "PASS"
    assert inject_matrix.summarize("wrong") == "FAIL"

def test_strategy_table_has_production_and_experiments():
    table = inject_matrix.build_strategy_table("sample")
    assert "prod_paste_with_preservation" in table
    assert "prod_type_text_unicode" in table
    assert "experiment_clipboard_ctrl_v" in table
    assert all(name.startswith(("prod_", "experiment_")) for name in table)

def test_gate_selects_only_production_clipboard():
    assert inject_matrix.strategy_names(True, "experiment_uni_char_gap0") == ("prod_paste_with_preservation",)

def test_browser_path_detection_uses_existing_candidate(monkeypatch):
    expected = inject_matrix._BROWSER_CANDIDATES["chrome"][1]
    monkeypatch.setattr(inject_matrix.os.path, "exists", lambda path: path == expected)
    assert inject_matrix.detect_browser_path("chrome") == expected

def test_browser_auto_detection_order(monkeypatch):
    expected = inject_matrix._BROWSER_CANDIDATES["edge"][0]
    monkeypatch.setattr(inject_matrix.os.path, "exists", lambda path: path == expected)
    assert inject_matrix.detect_browser_path("auto") == expected

def test_hold_hotkey_abort_detects_ctrl(monkeypatch):
    monkeypatch.setattr(inject_matrix.user32, "GetAsyncKeyState", lambda key: 0x8000 if key == inject_matrix.VK_CONTROL else 0)
    assert inject_matrix.hold_hotkey_down()


def test_window_lookup_without_uiautomation_findwindow(monkeypatch):
    uiautomation_2_0_29 = ModuleType("uiautomation")
    uiautomation_2_0_29.ControlFromHandle = Mock()
    monkeypatch.setattr(inject_matrix, "auto", uiautomation_2_0_29)
    win32gui = ModuleType("win32gui")
    win32gui.FindWindow = Mock(side_effect=[0, 123])
    monkeypatch.setitem(sys.modules, "win32gui", win32gui)
    clock = SimpleNamespace(monotonic=lambda: 0, sleep=Mock())
    monkeypatch.setattr(inject_matrix, "time", clock)

    assert inject_matrix._find_window(inject_matrix._window_lookup()) == 123
    assert win32gui.FindWindow.call_args_list == [
        call("Chrome_WidgetWin_1", "inject_matrix_probe"),
        call("Chrome_WidgetWin_1", "inject_matrix_probe"),
    ]
    clock.sleep.assert_called_once_with(0.25)


def test_window_lookup_prefers_legacy_findwindow(monkeypatch):
    legacy = Mock(return_value=123)
    win32gui = ModuleType("win32gui")
    win32gui.FindWindow = Mock()
    monkeypatch.setattr(inject_matrix.auto, "FindWindow", legacy, raising=False)
    monkeypatch.setitem(sys.modules, "win32gui", win32gui)

    assert inject_matrix._find_window(inject_matrix._window_lookup()) == 123
    legacy.assert_called_once_with("Chrome_WidgetWin_1", "inject_matrix_probe")
    win32gui.FindWindow.assert_not_called()


def test_window_lookup_stops_at_existing_deadline(monkeypatch):
    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 14.75, 15]), sleep=Mock())
    monkeypatch.setattr(inject_matrix, "time", clock)
    lookup = Mock(return_value=0)

    with pytest.raises(RuntimeError, match="^probe browser window did not appear$"):
        inject_matrix._find_window(lookup)
    assert lookup.call_count == 2
    assert clock.sleep.call_args_list == [call(0.25), call(0.25)]


@pytest.mark.parametrize("argv", [[], ["--gate"]], ids=["manual", "gate"])
def test_missing_window_apis_fail_plainly_before_browser_launch(monkeypatch, capsys, argv):
    monkeypatch.setitem(sys.modules, "win32gui", None)
    monkeypatch.setattr(inject_matrix, "_ensure_hotkey_up", Mock())
    monkeypatch.setattr(inject_matrix, "detect_browser_path", Mock(return_value="browser.exe"))
    clipboard = Mock()
    browser_launch = Mock()
    monkeypatch.setattr(inject_matrix, "pyperclip", clipboard)
    monkeypatch.setattr(inject_matrix.subprocess, "Popen", browser_launch)

    assert inject_matrix.main(argv) == 1
    message = (
        "probe browser window lookup unavailable: uiautomation.FindWindow and "
        "win32gui.FindWindow are missing"
    )
    if argv:
        assert capsys.readouterr() == (f"INJECT_MATRIX_GATE FAIL ({message})\n", "")
    else:
        assert capsys.readouterr() == ("", f"{message}\n")
    clipboard.paste.assert_not_called()
    browser_launch.assert_not_called()
