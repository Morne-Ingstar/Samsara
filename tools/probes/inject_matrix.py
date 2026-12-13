"""Measure text delivery strategies against browser UI targets."""
from __future__ import annotations
import argparse, ctypes, json, os, subprocess, sys, time
from datetime import datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
import psutil, pyperclip, uiautomation as auto
from samsara.clipboard import paste_with_preservation, type_text_unicode

TEXT = "Will the Witcher 3 Remastered include the DLCs?"
TARGETS = ("omnibox", "textarea", "ce", "cetb")
_CONTENTEDITABLE_TARGETS = {"ce", "cetb"}
PROBE_TITLE = "inject_matrix_probe"
BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"
VK_CONTROL, VK_SHIFT = 0x11, 0x10
user32 = ctypes.windll.user32
_BROWSER_CANDIDATES = {
    "brave": (r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe", r"C:\Program Files (x86)\BraveSoftware\Brave-Browser\Application\brave.exe", r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application\brave.exe"),
    "chrome": (r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe", r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
    "edge": (r"C:\Program Files\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"%LOCALAPPDATA%\Microsoft\Edge\Application\msedge.exe"),
}

def compare_sentence(got: str, expected: str = TEXT) -> bool:
    return got == expected

def summarize(got: str, expected: str = TEXT) -> str:
    return "PASS" if compare_sentence(got, expected) else "FAIL"

def _experimental_strategies(text: str):
    """Original low-level experiments, retained for diagnosis only."""
    import pyautogui
    def char_gap(gap):
        for char in text:
            pyautogui.write(char)
            if gap: time.sleep(gap)
    return {
        "experiment_uni_char_gap0": lambda: char_gap(0),
        "experiment_uni_char_gap5ms": lambda: char_gap(.005),
        "experiment_uni_char_gap15ms": lambda: char_gap(.015),
        "experiment_clipboard_ctrl_v": lambda: (pyperclip.copy(text), time.sleep(.05), pyautogui.hotkey("ctrl", "v")),
    }

def build_strategy_table(text: str = TEXT):
    return {"prod_paste_with_preservation": partial(paste_with_preservation, text),
            "prod_type_text_unicode": lambda: type_text_unicode(text),
            **_experimental_strategies(text)}

def strategy_names(gate: bool, requested: str | None, table=None):
    table = table or build_strategy_table()
    if gate: return ("prod_paste_with_preservation",)
    return tuple(name for name in (requested or ",".join(table)).split(",") if name in table)

def detect_browser_path(browser: str = "auto", exists=None) -> str:
    exists = exists or os.path.exists
    names = ("brave", "chrome", "edge") if browser == "auto" else (browser.lower(),)
    for name in names:
        for raw in _BROWSER_CANDIDATES.get(name, ()):
            path = os.path.expandvars(raw)
            if exists(path): return path
    raise FileNotFoundError(f"No browser executable found for --browser {browser}")

def hold_hotkey_down(get_state=None) -> bool:
    get_state = get_state or user32.GetAsyncKeyState
    return bool(get_state(VK_CONTROL) & 0x8000 or get_state(VK_SHIFT) & 0x8000)

def _ensure_hotkey_up():
    if hold_hotkey_down(): raise SystemExit("aborted: Ctrl+Shift hold hotkey is physically down")

def _close_probe_browser(browser_process):
    if browser_process.poll() is not None:
        return
    try:
        children = psutil.Process(browser_process.pid).children(recursive=True)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        children = []

    # Stop the launched process before its children so it cannot replace them.
    browser_process.kill()
    for child in children:
        try:
            child.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    browser_process.wait(timeout=5)
    psutil.wait_procs(children, timeout=5)

def _write_probe_page(path: Path):
    path.write_text(r"""<!doctype html><title>inject_matrix_probe</title>
<style>[contenteditable] { min-height: 1.5em; border: 1px solid; }</style>
<textarea id=textarea></textarea>
<div id=ce contenteditable=true></div>
<div id=cetb contenteditable=true role=textbox></div>
<script>
const probeTitle = document.title;
let resetCount = 0;

function reportEditorState() {
    const editor = document.activeElement;
    const prefix = probeTitle + ' - editor:' + resetCount + ':';
    if (!document.hasFocus() || !editor?.matches('[contenteditable]')) {
        document.title = prefix + ':blurred';
        return;
    }
    const children = editor.children;
    const onlyPlaceholder = children.length === 0 ||
        (children.length === 1 && children[0].tagName === 'BR');
    const blankText = editor.textContent.replace(/[\s\u200b\u200c\u200d\u2060\ufeff]/g, '') === '';
    document.title = prefix + editor.id + ':' +
        (onlyPlaceholder && blankText ? 'empty' : 'filled');
}

for (const editor of document.querySelectorAll('[contenteditable]')) {
    editor.addEventListener('keydown', (event) => {
        if (event.key !== 'F2' || document.activeElement !== editor) return;
        event.preventDefault();
        editor.focus();
        editor.replaceChildren();
        editor.focus();
        window.getSelection().collapse(editor, 0);
        resetCount++;
        reportEditorState();
    });
    editor.addEventListener('input', reportEditorState);
}
document.addEventListener('focusin', reportEditorState);
document.addEventListener('focusout', reportEditorState);
window.addEventListener('focus', reportEditorState);
window.addEventListener('blur', reportEditorState);
</script>""", encoding="utf-8")

class _WindowLookupUnavailable(RuntimeError):
    pass


class _ForegroundUnavailable(RuntimeError):
    pass


# PLACEHOLDER COPY (1476b)
_FOREGROUND_ERROR = (
    "Windows blocked foreground activation for the probe browser. "
    "Run the gate from an interactive console on the unlocked desktop."
)


def _probe_pids(browser_pid):
    try:
        children = psutil.Process(browser_pid).children(recursive=True)
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        children = []
    return {browser_pid} | {child.pid for child in children}


def _window_lookup():
    try:
        from pywintypes import error as WindowError
        from win32gui import EnumWindows, FindWindow, GetClassName, GetWindowText, IsWindowVisible
        from win32process import GetWindowThreadProcessId
    except ImportError as exc:
        # PLACEHOLDER COPY (1470b)
        raise _WindowLookupUnavailable(
            "probe browser window lookup unavailable: Win32 window APIs are missing"
        ) from exc

    find_exact = getattr(auto, "FindWindow", None)
    if not callable(find_exact):
        find_exact = FindWindow

    def find_owned_window(browser_pid):
        browser_pids = _probe_pids(browser_pid)

        def is_owned(hwnd):
            return GetWindowThreadProcessId(hwnd)[1] in browser_pids and IsWindowVisible(hwnd)

        exact = find_exact(BROWSER_WINDOW_CLASS, PROBE_TITLE)
        if exact:
            try:
                if is_owned(exact):
                    return exact
            except WindowError:
                pass  # The window may have closed since FindWindow.

        match = None

        def visit(hwnd, _):
            nonlocal match
            try:
                if match is None and is_owned(hwnd) and GetClassName(hwnd) == BROWSER_WINDOW_CLASS:
                    title = GetWindowText(hwnd)
                    if title == PROBE_TITLE or title.startswith(PROBE_TITLE + " - "):
                        match = hwnd
            except WindowError:
                pass  # A window may close during enumeration.
            return True

        EnumWindows(visit, None)
        return match

    return find_owned_window


def _find_window(find_window, browser_process):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and browser_process.poll() is None:
        hwnd = find_window(browser_process.pid)
        if hwnd and browser_process.poll() is None:
            return hwnd
        time.sleep(.25)
    raise RuntimeError("probe browser window did not appear")

def _poll_until(check, timeout):
    deadline = time.monotonic() + timeout
    while not check():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(.05, remaining))
    return True


def _wait_for(check, timeout, error):
    if not _poll_until(check, timeout):
        raise RuntimeError(error)


def _require_probe_window(browser_process, hwnd):
    from pywintypes import error as WindowError
    from win32process import GetWindowThreadProcessId

    try:
        _, pid = GetWindowThreadProcessId(hwnd)
    except WindowError:
        pid = 0
    browser_pid = browser_process.pid
    if browser_process.poll() is None and pid and (
        pid == browser_pid or pid in _probe_pids(browser_pid)
    ):
        return
    # PLACEHOLDER COPY (1476b)
    raise _ForegroundUnavailable("The probe browser window closed or changed owners.")


def _acquire_foreground(browser_process, hwnd):
    from win32con import SW_RESTORE
    from win32gui import IsIconic

    def is_foreground():
        return auto.GetForegroundWindow() == hwnd and not IsIconic(hwnd)

    # Use a window-specific switch when Windows denies ordinary background activation.
    switch = auto.SwitchToThisWindow
    for activate in (auto.SetForegroundWindow, switch, switch, switch):
        _require_probe_window(browser_process, hwnd)
        if is_foreground():
            return
        _ensure_hotkey_up()
        if IsIconic(hwnd):
            user32.ShowWindowAsync(ctypes.c_void_p(hwnd), SW_RESTORE)
            if not _poll_until(lambda: not IsIconic(hwnd), .5):
                continue
            _require_probe_window(browser_process, hwnd)
            if is_foreground():
                return
            _ensure_hotkey_up()
        activate(hwnd)
        if _poll_until(is_foreground, .5):
            _require_probe_window(browser_process, hwnd)
            if is_foreground():
                return

    raise _ForegroundUnavailable(_FOREGROUND_ERROR)


def _target_has_focus(hwnd, control):
    if auto.GetForegroundWindow() != hwnd:
        return False
    focused = auto.GetFocusedControl()
    return (
        focused is not None and auto.ControlsAreSame(focused, control)
        and auto.GetForegroundWindow() == hwnd
    )


def _is_omnibox(control, _depth):
    # Chromium exposes the shortcut through UIA, independent of the UI language.
    return control.AcceleratorKey == "Ctrl+L" or control.Name == "Address and search bar"


def _focus_target(browser_process, hwnd, target):
    window = auto.ControlFromHandle(hwnd)
    if target == "omnibox":
        control = window.EditControl(Compare=_is_omnibox)
    else:
        # The HTML id is exposed as AutomationId, including for non-Edit controls.
        control = window.Control(AutomationId=target)
    if not control.Exists(5):
        # PLACEHOLDER COPY (1476)
        raise RuntimeError(f"target not found: {target}")

    _acquire_foreground(browser_process, hwnd)
    if target == "omnibox":
        _ensure_hotkey_up()
        if auto.GetForegroundWindow() != hwnd:
            raise _ForegroundUnavailable(_FOREGROUND_ERROR)
        auto.SendKeys("{Ctrl}l")
    else:
        control.SetFocus()
    # PLACEHOLDER COPY (1476)
    _wait_for(
        lambda: _target_has_focus(hwnd, control), 2,
        f"target did not receive keyboard focus: {target}",
    )
    return control


def _read_target(control):
    value = control.GetPattern(auto.PatternId.ValuePattern)
    if value is not None:
        return value.Value
    text = control.GetPattern(auto.PatternId.TextPattern)
    if text is not None:
        return text.DocumentRange.GetText(-1)
    # PLACEHOLDER COPY (1476)
    raise RuntimeError("target does not expose a readable text value")


def _editor_state(hwnd):
    from win32gui import GetWindowText

    # The owned page reports DOM state without depending on the editor's UIA role.
    parts = GetWindowText(hwnd).split(" - ", 2)
    if len(parts) >= 2 and parts[0] == PROBE_TITLE:
        marker, _, state = parts[1].partition(":")
        fields = state.split(":")
        if marker == "editor" and len(fields) == 3 and fields[0].isascii() and fields[0].isdigit():
            reset, editor, contents = fields
            return int(reset), editor, contents
    return 0, None, None


def _measure_rep(browser_process, hwnd, target, name, deliver):
    _ensure_hotkey_up()
    if browser_process.poll() is not None:
        # PLACEHOLDER COPY (1476)
        raise RuntimeError("probe browser exited before target setup")
    control = _focus_target(browser_process, hwnd, target)
    contenteditable = target in _CONTENTEDITABLE_TARGETS

    def focused():
        if not contenteditable:
            return _target_has_focus(hwnd, control)
        return (
            auto.GetForegroundWindow() == hwnd and _editor_state(hwnd)[1] == target
            and auto.GetForegroundWindow() == hwnd
        )

    def ready():
        return (
            browser_process.poll() is None and not hold_hotkey_down()
            and focused()
        )

    if contenteditable:
        previous_reset = _editor_state(hwnd)[0]

        def cleared():
            reset, editor, state = _editor_state(hwnd)
            return reset > previous_reset and editor == target and state == "empty" and ready()

    else:
        def cleared():
            return ready() and _read_target(control) == ""

    # PLACEHOLDER COPY (1476)
    if browser_process.poll() is not None or hold_hotkey_down() or not _target_has_focus(hwnd, control):
        raise RuntimeError(f"target lost keyboard focus before clearing: {target}")
    auto.SendKeys("{F2}" if contenteditable else "{Ctrl}a{Delete}")

    # PLACEHOLDER COPY (1476)
    _wait_for(
        cleared, 2,
        f"target did not clear or retain focus: {target}",
    )

    if name == "prod_paste_with_preservation":
        deliver(before_paste=ready)
    else:
        deliver()
    # PLACEHOLDER COPY (1476)
    if not focused():
        raise RuntimeError(f"target lost keyboard focus during delivery: {target}")
    return _read_target(control)

def _run_matrix(browser, targets, strats, reps, quiet=False):
    find_window = _window_lookup()
    saved_clipboard = pyperclip.paste()
    results = []
    foreground_failure_reported = False
    try:
        _ensure_hotkey_up()
        with TemporaryDirectory(prefix=PROBE_TITLE + "_") as temp_dir:
            root = Path(temp_dir)
            page = root / f"{PROBE_TITLE}.html"
            _write_probe_page(page)
            browser_process = subprocess.Popen([
                browser,
                f"--user-data-dir={root / 'profile'}",
                "--new-window",
                "--no-first-run",
                "--no-default-browser-check",
                page.as_uri(),
            ])
            try:
                hwnd = _find_window(find_window, browser_process)
                table = build_strategy_table()
                for target in targets:
                    for name in strats:
                        for rep in range(reps):
                            started = time.perf_counter()
                            try:
                                got = _measure_rep(browser_process, hwnd, target, name, table[name])
                                verdict, error = summarize(got), None
                            except _ForegroundUnavailable as exc:
                                got, verdict, error = "", "FAIL", str(exc)
                                if not foreground_failure_reported:
                                    print(error, file=sys.stderr)
                                    foreground_failure_reported = True
                            except Exception as exc: got, verdict, error = "", "FAIL", repr(exc)
                            row = {"target": target, "strategy": name, "rep": rep, "ms": round((time.perf_counter()-started)*1000, 1), "got": got, "verdict": verdict}
                            if error: row["error"] = error
                            results.append(row)
                            if not quiet: print(f"{target:8} {name:35} {verdict}")
            finally:
                _close_probe_browser(browser_process)
    finally:
        pyperclip.copy(saved_clipboard)
    return results

def _result_path(gate, label):
    result_dir = Path(__file__).resolve().parent / "results"; result_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return result_dir / f"inject_matrix_{'gate' if gate else label}_{stamp}.json"

def main(argv=None):
    parser = argparse.ArgumentParser(); parser.add_argument("--browser", default="auto", choices=("auto", "brave", "chrome", "edge")); parser.add_argument("--strats"); parser.add_argument("--targets", default=",".join(TARGETS)); parser.add_argument("--reps", type=int, default=2); parser.add_argument("--label", default="manual"); parser.add_argument("--gate", action="store_true")
    args = parser.parse_args(argv)
    try:
        _ensure_hotkey_up(); browser = detect_browser_path(args.browser); table = build_strategy_table()
        targets = TARGETS if args.gate else tuple(args.targets.split(",")); strats = strategy_names(args.gate, args.strats, table)
        results = _run_matrix(browser, targets, strats, args.reps, quiet=args.gate)
    except SystemExit: raise
    except Exception as exc:
        if args.gate: print(f"INJECT_MATRIX_GATE FAIL ({exc})"); return 1
        if isinstance(exc, _WindowLookupUnavailable):
            print(exc, file=sys.stderr)
            return 1
        raise
    output = _result_path(args.gate, args.label)
    output.write_text(json.dumps({"expected": TEXT, "browser": browser, "gate": args.gate, "targets": list(targets), "strategies": list(strats), "results": results}, indent=2), encoding="utf-8")
    passed = bool(results) and all(row["verdict"] == "PASS" for row in results)
    if args.gate: print(f"INJECT_MATRIX_GATE {'PASS' if passed else 'FAIL'}"); return 0 if passed else 1
    print(f"wrote {output}"); return 0

if __name__ == "__main__": sys.exit(main())
