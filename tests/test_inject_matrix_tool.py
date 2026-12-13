import importlib.util
import json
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


@pytest.fixture
def window_apis(monkeypatch):
    win32gui = ModuleType("win32gui")
    win32gui.FindWindow = Mock(return_value=0)
    win32gui.EnumWindows = Mock()
    win32gui.GetClassName = Mock(return_value="Chrome_WidgetWin_1")
    win32gui.GetWindowText = Mock()
    win32gui.IsWindowVisible = Mock(return_value=True)
    win32gui.IsIconic = Mock(return_value=False)
    win32process = ModuleType("win32process")
    win32process.GetWindowThreadProcessId = Mock(return_value=(1, 42))
    monkeypatch.setitem(sys.modules, "win32gui", win32gui)
    monkeypatch.setitem(sys.modules, "win32process", win32process)
    monkeypatch.setattr(inject_matrix.psutil, "Process", Mock(side_effect=inject_matrix.psutil.NoSuchProcess(42)))
    return win32gui, win32process


@pytest.fixture
def probe_process():
    process = Mock(pid=42)
    process.poll.return_value = None
    return process


def test_window_lookup_without_uiautomation_findwindow(monkeypatch, window_apis, probe_process):
    uiautomation_2_0_29 = ModuleType("uiautomation")
    uiautomation_2_0_29.ControlFromHandle = Mock()
    monkeypatch.setattr(inject_matrix, "auto", uiautomation_2_0_29)
    win32gui, _ = window_apis
    win32gui.FindWindow.side_effect = [0, 123]
    clock = SimpleNamespace(monotonic=lambda: 0, sleep=Mock())
    monkeypatch.setattr(inject_matrix, "time", clock)

    assert inject_matrix._find_window(inject_matrix._window_lookup(), probe_process) == 123
    assert win32gui.FindWindow.call_args_list == [
        call("Chrome_WidgetWin_1", "inject_matrix_probe"),
        call("Chrome_WidgetWin_1", "inject_matrix_probe"),
    ]
    clock.sleep.assert_called_once_with(0.25)


def test_window_lookup_prefers_legacy_findwindow(monkeypatch, window_apis, probe_process):
    legacy = Mock(return_value=123)
    win32gui, _ = window_apis
    monkeypatch.setattr(inject_matrix.auto, "FindWindow", legacy, raising=False)

    assert inject_matrix._find_window(inject_matrix._window_lookup(), probe_process) == 123
    legacy.assert_called_once_with("Chrome_WidgetWin_1", "inject_matrix_probe")
    win32gui.FindWindow.assert_not_called()


def test_window_lookup_stops_at_existing_deadline(monkeypatch, probe_process):
    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 14.75, 15]), sleep=Mock())
    monkeypatch.setattr(inject_matrix, "time", clock)
    lookup = Mock(return_value=0)

    with pytest.raises(RuntimeError, match="^probe browser window did not appear$"):
        inject_matrix._find_window(lookup, probe_process)
    assert lookup.call_args_list == [call(42), call(42)]
    assert clock.sleep.call_args_list == [call(0.25), call(0.25)]


def test_window_lookup_accepts_browser_suffix_only_for_the_launched_process(window_apis):
    win32gui, win32process = window_apis
    owner_exact, owner_suffix, probe_other, probe_window = 10, 20, 30, 40
    win32gui.FindWindow.return_value = owner_exact
    win32process.GetWindowThreadProcessId.side_effect = (
        lambda hwnd: (1, 99 if hwnd in (owner_exact, owner_suffix) else 42)
    )
    win32gui.GetWindowText.side_effect = {
        probe_other: "inject_matrix_probe_other - Brave",
        probe_window: "inject_matrix_probe - Brave",
    }.__getitem__

    def enum_windows(visit, context):
        for hwnd in (owner_exact, owner_suffix, probe_other, probe_window):
            visit(hwnd, context)

    win32gui.EnumWindows.side_effect = enum_windows

    assert inject_matrix._window_lookup()(42) == probe_window
    assert win32gui.GetWindowText.call_args_list == [call(probe_other), call(probe_window)]


def test_window_lookup_rejects_a_match_if_the_browser_has_exited(probe_process):
    probe_process.poll.side_effect = [None, 0, 0]
    lookup = Mock(return_value=123)

    with pytest.raises(RuntimeError, match="^probe browser window did not appear$"):
        inject_matrix._find_window(lookup, probe_process)

    lookup.assert_called_once_with(42)


def test_window_lookup_accepts_a_descendant_and_rejects_an_unrelated_exact_title(monkeypatch, window_apis):
    win32gui, win32process = window_apis
    win32gui.FindWindow.return_value = 10

    def enum_windows(visit, context):
        for hwnd in (10, 20):
            visit(hwnd, context)

    win32gui.EnumWindows.side_effect = enum_windows
    win32gui.GetWindowText.return_value = "inject_matrix_probe - Brave"
    win32process.GetWindowThreadProcessId.side_effect = {10: (1, 99), 20: (2, 44)}.__getitem__
    parent = Mock()
    parent.children.return_value = [SimpleNamespace(pid=43), SimpleNamespace(pid=44)]
    monkeypatch.setattr(inject_matrix.psutil, "Process", Mock(return_value=parent))

    assert inject_matrix._window_lookup()(42) == 20
    parent.children.assert_called_once_with(recursive=True)
    win32gui.GetWindowText.assert_called_once_with(20)


@pytest.fixture
def desktop(monkeypatch, window_apis):
    state = SimpleNamespace(
        hwnd=123, foreground=999, focused=object(), value="old text", now=0,
        exists=True, activate=True, focus=True, clear=True, clear_pending=False,
        cleared_value="", blur_on_clear=False,
        iconic=False, restore_pending=False, activation_pending=False,
        editor=None, resets=0, page_empty=False, page_empty_after_reset=True,
        drop_uia_focus_on_clear=False, uia_focused=None,
    )
    win32gui, _ = window_apis
    win32gui.IsIconic.side_effect = lambda hwnd: state.iconic
    control = Mock()
    control.AcceleratorKey = "Ctrl+L"
    control.Name = "Localized address bar"
    control.Exists.side_effect = lambda timeout: state.exists

    def focus_control():
        if state.focus:
            state.focused = control

    control.SetFocus.side_effect = focus_control
    control.GetPattern.side_effect = lambda pattern: SimpleNamespace(Value=state.value)

    def find_edit(*, Compare):
        assert Compare(control, 1)
        return control

    def find_control(*, AutomationId):
        state.editor = AutomationId
        return control

    def window_title(hwnd):
        assert hwnd == state.hwnd
        editor = state.editor if state.focused is control else ""
        contents = "empty" if state.page_empty else "filled"
        return f"inject_matrix_probe - editor:{state.resets}:{editor}:{contents} - Brave"

    win32gui.GetWindowText.side_effect = window_title
    window = SimpleNamespace(EditControl=Mock(side_effect=find_edit), Control=Mock(side_effect=find_control))

    def activate_window(hwnd):
        assert hwnd == state.hwnd
        if state.activate:
            state.foreground = hwnd

    def send_keys(keys):
        assert state.foreground == state.hwnd
        if keys == "{Ctrl}l":
            focus_control()
        else:
            assert keys in ("{Ctrl}a{Delete}", "{F2}")
            assert state.focused is control
            state.clear_pending = state.clear

    def sleep(seconds):
        state.now += seconds
        if state.restore_pending:
            state.iconic = False
            state.restore_pending = False
        if state.activation_pending:
            state.foreground = state.hwnd
            state.activation_pending = False
        if state.clear_pending:
            state.value = state.cleared_value
            state.resets += 1
            state.page_empty = state.page_empty_after_reset
            if state.blur_on_clear:
                state.focused = object()
            if state.drop_uia_focus_on_clear:
                state.uia_focused = object()
            state.clear_pending = False

    auto = SimpleNamespace(
        ControlFromHandle=Mock(return_value=window),
        ControlsAreSame=lambda first, second: first is second,
        GetForegroundWindow=lambda: state.foreground,
        GetFocusedControl=lambda: state.uia_focused or state.focused,
        SetForegroundWindow=Mock(side_effect=activate_window),
        SwitchToThisWindow=Mock(side_effect=activate_window),
        SendKeys=Mock(side_effect=send_keys),
        PatternId=SimpleNamespace(ValuePattern="value", TextPattern="text"),
    )
    clock = SimpleNamespace(monotonic=lambda: state.now, sleep=sleep)
    monkeypatch.setattr(inject_matrix, "auto", auto)
    monkeypatch.setattr(inject_matrix, "hold_hotkey_down", lambda: False)
    monkeypatch.setattr(inject_matrix, "time", clock)
    return state, auto, window, control


def test_background_probe_restores_then_retries_targeted_switch(monkeypatch, desktop, probe_process, window_apis):
    state, auto, _, _ = desktop
    _, win32process = window_apis
    win32process.GetWindowThreadProcessId.return_value = (2, 44)
    parent = Mock()
    parent.children.return_value = [SimpleNamespace(pid=44)]
    monkeypatch.setattr(inject_matrix.psutil, "Process", Mock(return_value=parent))
    state.iconic = True
    state.activate = False

    def restore(hwnd, mode):
        assert hwnd.value == state.hwnd
        assert mode == 9  # SW_RESTORE
        state.restore_pending = True

    def switch(hwnd):
        assert hwnd == state.hwnd
        if auto.SwitchToThisWindow.call_count == 2:
            state.activation_pending = True

    restore_window = Mock(side_effect=restore)
    monkeypatch.setattr(inject_matrix.user32, "ShowWindowAsync", restore_window)
    auto.SwitchToThisWindow.side_effect = switch
    activation = Mock()
    activation.attach_mock(restore_window, "restore")
    activation.attach_mock(auto.SetForegroundWindow, "direct")
    activation.attach_mock(auto.SwitchToThisWindow, "switch")

    inject_matrix._acquire_foreground(probe_process, state.hwnd)

    assert [entry[0] for entry in activation.mock_calls] == ["restore", "direct", "switch", "switch"]
    assert auto.SetForegroundWindow.call_args_list == [call(state.hwnd)]
    assert state.foreground == state.hwnd
    assert not state.iconic


def test_foreground_retry_rejects_a_reused_window_handle(desktop, probe_process, window_apis):
    state, auto, _, _ = desktop
    _, win32process = window_apis
    state.activate = False
    win32process.GetWindowThreadProcessId.side_effect = [(1, 42), (2, 99)]

    with pytest.raises(RuntimeError, match="probe browser window closed or changed owners"):
        inject_matrix._acquire_foreground(probe_process, state.hwnd)

    auto.SetForegroundWindow.assert_called_once_with(state.hwnd)
    auto.SwitchToThisWindow.assert_not_called()
    auto.SendKeys.assert_not_called()


def test_rep_reacquires_foreground_lost_between_repetitions(desktop, probe_process):
    state, auto, _, _ = desktop

    def deliver(*, before_paste):
        assert before_paste()
        state.value = inject_matrix.TEXT

    for _ in range(2):
        assert inject_matrix._measure_rep(
            probe_process, state.hwnd, "ce", "prod_paste_with_preservation", deliver
        ) == inject_matrix.TEXT
        state.foreground = 999

    assert auto.SetForegroundWindow.call_args_list == [call(state.hwnd)] * 2
    auto.SwitchToThisWindow.assert_not_called()


@pytest.mark.parametrize("target", inject_matrix.TARGETS)
def test_each_rep_clears_the_owned_target_before_pasting(desktop, probe_process, target):
    state, auto, window, control = desktop

    def deliver(*, before_paste):
        assert before_paste()
        assert state.value == ""
        state.value += inject_matrix.TEXT

    for _ in range(2):
        got = inject_matrix._measure_rep(
            probe_process, state.hwnd, target, "prod_paste_with_preservation", deliver
        )
        assert got == inject_matrix.TEXT
    assert auto.ControlFromHandle.call_args_list == [call(state.hwnd)] * 2
    auto.SetForegroundWindow.assert_called_once_with(state.hwnd)
    assert control.Exists.call_args_list == [call(5)] * 2
    # 1476c: the probe page handles F2 on its contenteditable targets.
    clear = call("{F2}" if target in ("ce", "cetb") else "{Ctrl}a{Delete}")
    if target == "omnibox":
        assert auto.SendKeys.call_args_list == [call("{Ctrl}l"), clear] * 2
        assert window.EditControl.call_count == 2
        window.Control.assert_not_called()
    else:
        assert auto.SendKeys.call_args_list == [clear] * 2
        assert window.Control.call_args_list == [call(AutomationId=target)] * 2
        window.EditControl.assert_not_called()


@pytest.mark.parametrize("target", ("ce", "cetb"))
def test_contenteditable_clear_accepts_placeholder_line_break(desktop, probe_process, target):
    state, auto, _, control = desktop
    # The UIA text readback of a lone <br> can include a line break and blank markers.
    state.cleared_value = "\r\n \u200b\ufeff"
    text_range = SimpleNamespace(GetText=lambda _: state.value)
    control.GetPattern.side_effect = lambda pattern: (
        SimpleNamespace(DocumentRange=text_range) if pattern == "text" else None
    )

    def deliver(*, before_paste):
        assert before_paste()
        assert state.value == state.cleared_value
        state.value = inject_matrix.TEXT + "\u200b"

    got = inject_matrix._measure_rep(
        probe_process, state.hwnd, target, "prod_paste_with_preservation", deliver
    )

    auto.SendKeys.assert_called_once_with("{F2}")
    assert got == inject_matrix.TEXT + "\u200b"
    assert inject_matrix.summarize(got) == "FAIL"


@pytest.mark.parametrize("target", ("ce", "cetb"))
@pytest.mark.parametrize(("cleared_value", "blur_on_clear", "page_empty"), [
    pytest.param(" \u200b<br>\n", False, False, id="literal-text-remains"),
    pytest.param("\r\n", True, True, id="editor-loses-focus"),
])
def test_contenteditable_clear_requires_empty_and_focused(
    desktop, probe_process, target, cleared_value, blur_on_clear, page_empty
):
    state, auto, _, _ = desktop
    state.cleared_value = cleared_value
    state.blur_on_clear = blur_on_clear
    state.page_empty_after_reset = page_empty
    deliver = Mock()

    with pytest.raises(RuntimeError, match=f"target did not clear or retain focus: {target}"):
        inject_matrix._measure_rep(probe_process, state.hwnd, target, "prod_paste_with_preservation", deliver)

    auto.SendKeys.assert_called_once_with("{F2}")
    deliver.assert_not_called()


@pytest.mark.parametrize("target", ("ce", "cetb"))
def test_contenteditable_requires_fresh_reset_acknowledgment(desktop, probe_process, target):
    state, auto, _, _ = desktop
    state.resets = 1
    state.value = ""
    state.page_empty = True
    state.clear = False
    deliver = Mock()

    with pytest.raises(RuntimeError, match=f"target did not clear or retain focus: {target}"):
        inject_matrix._measure_rep(probe_process, state.hwnd, target, "prod_paste_with_preservation", deliver)

    auto.SendKeys.assert_called_once_with("{F2}")
    deliver.assert_not_called()


def test_plain_editor_reset_uses_dom_state_when_uia_is_stale(desktop, probe_process):
    state, _, _, _ = desktop
    state.cleared_value = "stale UIA readback"
    state.drop_uia_focus_on_clear = True

    def deliver(*, before_paste):
        assert before_paste()
        state.value = inject_matrix.TEXT

    assert inject_matrix._measure_rep(
        probe_process, state.hwnd, "ce", "prod_paste_with_preservation", deliver
    ) == inject_matrix.TEXT


@pytest.mark.parametrize(("flag", "error", "keys"), [
    ("exists", "target not found: omnibox", []),
    pytest.param(
        "activate", "Run the gate from an interactive console on the unlocked desktop", [],
        # Keep the existing node ID when updating its 1476 foreground error expectation.
        id="activate-probe browser did not come to the foreground-keys1",
    ),
    ("focus", "target did not receive keyboard focus: omnibox", [call("{Ctrl}l")]),
    ("clear", "target did not clear or retain focus: omnibox", [call("{Ctrl}l"), call("{Ctrl}a{Delete}")]),
])
def test_failed_setup_prevents_delivery(desktop, probe_process, flag, error, keys):
    state, auto, _, _ = desktop
    setattr(state, flag, False)
    deliver = Mock()

    with pytest.raises(RuntimeError, match=error):
        inject_matrix._measure_rep(probe_process, state.hwnd, "omnibox", "prod_paste_with_preservation", deliver)

    deliver.assert_not_called()
    assert auto.SendKeys.call_args_list == keys
    if flag == "activate":
        auto.SetForegroundWindow.assert_called_once_with(state.hwnd)
        assert auto.SwitchToThisWindow.call_args_list == [call(state.hwnd)] * 3
        assert state.now == pytest.approx(2)


def test_paste_guard_rejects_focus_switch_during_clipboard_preparation(desktop, probe_process):
    state, _, _, _ = desktop

    def deliver(*, before_paste):
        state.focused = object()
        assert not before_paste()

    with pytest.raises(RuntimeError, match="target lost keyboard focus during delivery: ce"):
        inject_matrix._measure_rep(probe_process, state.hwnd, "ce", "prod_paste_with_preservation", deliver)


def test_text_pattern_readback_preserves_every_character(desktop):
    _, _, _, control = desktop
    text = Mock(return_value=inject_matrix.TEXT + " ")
    control.GetPattern.side_effect = [None, SimpleNamespace(DocumentRange=SimpleNamespace(GetText=text))]

    got = inject_matrix._read_target(control)

    text.assert_called_once_with(-1)
    assert got == inject_matrix.TEXT + " "
    assert inject_matrix.summarize(got) == "FAIL"


@pytest.mark.parametrize("window_appears", [True, False, "denied"], ids=["success", "timeout", "denied"])
def test_run_matrix_isolates_and_cleans_up_only_its_browser(
    monkeypatch, window_apis, probe_process, window_appears, capsys, tmp_path
):
    clipboard = Mock()
    clipboard.paste.return_value = "saved"
    child = Mock(pid=43)
    owner = Mock(pid=99, info={"cmdline": ["brave.exe", "inject_matrix_probe"]})
    list_processes = Mock(return_value=[owner])
    parent = Mock()
    parent.children.return_value = [child]
    process_by_pid = Mock(side_effect={42: parent, 99: owner}.__getitem__)
    wait_for_children = Mock()
    monkeypatch.setattr(inject_matrix, "pyperclip", clipboard)
    monkeypatch.setattr(inject_matrix, "_ensure_hotkey_up", Mock())
    monkeypatch.setattr(inject_matrix.psutil, "process_iter", list_processes)
    monkeypatch.setattr(inject_matrix.psutil, "Process", process_by_pid)
    monkeypatch.setattr(inject_matrix.psutil, "wait_procs", wait_for_children)
    measure = Mock(return_value=inject_matrix.TEXT)
    deliver = Mock()
    strategy = "prod_paste_with_preservation"
    monkeypatch.setattr(inject_matrix, "_measure_rep", measure)
    monkeypatch.setattr(inject_matrix, "build_strategy_table", lambda: {strategy: deliver})
    win32gui, _ = window_apis
    win32gui.FindWindow.return_value = 123 if window_appears else 0
    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0, 15]), sleep=Mock(), perf_counter=lambda: 0)
    monkeypatch.setattr(inject_matrix, "time", clock)
    profile_paths = []

    def launch(args):
        assert args[0] == "brave.exe"
        assert set(args[2:-1]) == {"--new-window", "--no-first-run", "--no-default-browser-check"}
        switch, profile_path = args[1].split("=", 1)
        assert switch == "--user-data-dir"
        profile = Path(profile_path)
        assert profile.parent.name.startswith("inject_matrix_probe_")
        assert not profile.exists()
        profile.mkdir()
        page = profile.parent / "inject_matrix_probe.html"
        assert args[-1] == page.as_uri()
        html = page.read_text(encoding="utf-8")
        assert "<title>inject_matrix_probe</title>" in html
        assert "<div id=ce contenteditable=true></div>" in html
        assert "<div id=cetb contenteditable=true role=textbox></div>" in html
        assert "event.key !== 'F2'" in html
        profile_paths.append(profile.parent)
        return probe_process

    monkeypatch.setattr(inject_matrix.subprocess, "Popen", launch)

    if window_appears == "denied":
        message = (
            "Windows blocked foreground activation for the probe browser. "
            "Run the gate from an interactive console on the unlocked desktop."
        )
        measure.side_effect = inject_matrix._ForegroundUnavailable(message)
        result_path = tmp_path / "gate.json"
        monkeypatch.setattr(inject_matrix, "_result_path", Mock(return_value=result_path))
        monkeypatch.setattr(inject_matrix, "detect_browser_path", Mock(return_value="brave.exe"))

        assert inject_matrix.main(["--gate", "--browser", "brave"]) == 1
        assert capsys.readouterr() == ("INJECT_MATRIX_GATE FAIL\n", f"{message}\n")
        rows = json.loads(result_path.read_text(encoding="utf-8"))["results"]
        assert [(row["verdict"], row["error"]) for row in rows] == [("FAIL", message)] * 8
    elif window_appears:
        rows = inject_matrix._run_matrix("brave.exe", ("omnibox",), (strategy,), 2, quiet=True)
        assert [(row["rep"], row["verdict"]) for row in rows] == [(0, "PASS"), (1, "PASS")]
        assert measure.call_args_list == [call(probe_process, 123, "omnibox", strategy, deliver)] * 2
    else:
        with pytest.raises(RuntimeError, match="^probe browser window did not appear$"):
            inject_matrix._run_matrix("brave.exe", ("omnibox",), (strategy,), 1, quiet=True)
        measure.assert_not_called()

    assert len(profile_paths) == 1
    assert not profile_paths[0].exists()
    probe_process.kill.assert_called_once_with()
    probe_process.wait.assert_called_once_with(timeout=5)
    assert process_by_pid.call_args_list == [call(42)] * 2
    assert parent.children.call_args_list == [call(recursive=True)] * 2
    child.kill.assert_called_once_with()
    wait_for_children.assert_called_once_with([child], timeout=5)
    list_processes.assert_not_called()
    owner.kill.assert_not_called()
    clipboard.copy.assert_called_once_with("saved")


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
    # 1470b: PID validation and suffix matching require the Win32 APIs.
    message = "probe browser window lookup unavailable: Win32 window APIs are missing"
    if argv:
        assert capsys.readouterr() == (f"INJECT_MATRIX_GATE FAIL ({message})\n", "")
    else:
        assert capsys.readouterr() == ("", f"{message}\n")
    clipboard.paste.assert_not_called()
    browser_launch.assert_not_called()
