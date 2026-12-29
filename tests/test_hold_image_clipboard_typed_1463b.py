"""Ordinary Hold delivery with generated images and synthetic Win32 input."""

import ast
import ctypes
import struct
from io import BytesIO
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from samsara import clipboard as cb, clipboard_preflight_worker as worker
from samsara import kept_session_draft, paste, recent_privacy, tutorial_capture, typed_delivery
from samsara.session_modes import SessionModeManager
from samsara.typed_dispatch import READBACK_CHECKPOINT, VK_RETURN, VK_SHIFT
from tests.test_hold_only_clipboard_fence_1304i import _method, delivery, fake, target  # noqa: F401
from tests.test_t84_unicode_delivery_1166s import Clock, Keyboard


WORDS = 'Synthetic delivery test. ' * 4 + 'End.'
DIMENSIONS = {
    '1080p': (1920, 1080),
    '1440p': (2560, 1440),
    '4k': (3840, 2160),
    'oversized': (6144, 6144),
}
REFUSALS = {
    **dict.fromkeys(DIMENSIONS, cb.UnsaveableKind.TOO_LARGE),
    'unsupported': cb.UnsaveableKind.COMPLEX,
    'nonrendering': cb.UnsaveableKind.IMAGE,
    'backup_failed': cb.UnsaveableKind.UNREADABLE,
    'backup_timeout': cb.UnsaveableKind.STARTUP_TIMEOUT,  # 1554b: no helper readiness frame
    'late_read': cb.UnsaveableKind.TIMEOUT,
    'busy': cb.UnsaveableKind.BUSY,
}
ACTUAL_CAPTURE = worker.capture


def install_clipboard(d, monkeypatch, case):
    width, height = (4, 2) if case in DIMENSIONS else (640, 480)
    pixels = b'\x24\x75\xcb' * (width * height)
    header = struct.pack('<IiiHHIIiiII', 40, width, height, 1, 24, 0, len(pixels), 0, 0, 0, 0)
    original = {cb.CF_DIB: header + pixels, cb.CF_BITMAP: pixels}
    if case in DIMENSIONS:
        image_width, image_height = DIMENSIONS[case]
        image_bytes = len(header) + 3 * image_width * image_height
        # 1536f: model the sizes of fitting fixtures without allocating full screenshots.
        d.fake.size_override[cb.CF_DIB] = image_bytes if case == 'oversized' else len(original[cb.CF_DIB])
    if case == 'unsupported':
        original[0x0201] = b'synthetic unsupported format'
    d.fake.formats = dict(original)
    if case == 'nonrendering':
        d.fake.no_data_formats.update((cb.CF_DIB, cb.CF_DIBV5))
    elif case == 'backup_failed':
        monkeypatch.setattr(worker, 'capture', ACTUAL_CAPTURE)
        monkeypatch.setattr(worker, '_window_station', lambda: None)
    elif case == 'backup_timeout':
        monkeypatch.setattr(worker, 'capture', ACTUAL_CAPTURE)
        monkeypatch.setattr(worker, '_window_station', lambda: 'synthetic station')
        pipe = NS()
        pipe.poll = lambda: 0 if pipe.kill.called else None
        pipe.kill = Mock()

        # 1536f: simulate a helper that fails to send readiness before the startup limit.
        class SlowStartup(BytesIO):
            def read(self, size=-1):
                cb.time.sleep(worker._STARTUP_TIMEOUT_S)
                return super().read(size)

        pipe.stdout = SlowStartup()
        pipe.wait = Mock(return_value=0)
        monkeypatch.setattr(worker.subprocess, 'Popen', Mock(return_value=pipe))
    elif case == 'late_read':
        def timed_read(fmt):
            cb.time.sleep(1)
            return d.fake.GetClipboardData(fmt)

        monkeypatch.setattr(cb._user32, 'GetClipboardData', timed_read)
    elif case == 'busy':
        d.fake.open_failures_remaining = 12
    return original


@pytest.fixture
def hold(delivery, monkeypatch, fake_delivery_target):
    d = delivery
    d.app.history_db = d.history
    # A field can expose its privacy metadata without exposing its text.
    monkeypatch.setattr(recent_privacy, 'focused_target', lambda: recent_privacy.TargetPrivacy(''))
    keyboard = Keyboard(Clock())
    keyboard.focus['value'] = (42, 7, 43)
    monkeypatch.setattr(cb, '_paste_target', lambda: keyboard.focus['value'])
    monkeypatch.setattr(cb, 'time', keyboard.clock)
    monkeypatch.setattr(ctypes.windll.user32, 'SendInput', keyboard)
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState', lambda _: 0)
    monkeypatch.setattr(paste, 'foreground_process_name', lambda *_: 'editor.exe')
    fields = {43: '', 44: '', 100: ''}
    d.mode = 'readable'

    def accept(index, count):
        if d.mode == 'refused':
            return 0
        control = keyboard.focus['value'][2]
        keys = keyboard.calls[-1].events
        if d.mode != 'lossy' or index < 3:
            fields[control] += '\n' if any(key[1] == VK_RETURN for key in keys) else chr(keys[0][2])
        if d.mode == 'moves_while_typing' and index == 6:
            keyboard.focus['value'] = (42, 7, 44)
        return count

    keyboard.accept = accept
    d.target.after_paste.append(lambda: fields.__setitem__(43, fields[43] + d.target.pasted[-1]))

    def snapshot():
        if d.mode == 'unreadable':
            return None
        hwnd, _, control = keyboard.focus['value']
        data = fields[control].encode('utf-16-le')
        units = len(data) // 2
        return (hwnd, control, data, units, units, 1), True

    monkeypatch.setattr(paste.delivery_verify, 'snapshot', snapshot)
    sender = Mock(wraps=cb.type_text_unicode)
    foreground = lambda: keyboard.focus['value'][0]
    wrapper = _method(d.tree, '_paste_preserving_clipboard', {
        'typed_delivery': typed_delivery, '_paste': paste, 'type_text_unicode': sender,
        'paste_with_preservation': cb.paste_with_preservation, '_get_foreground_hwnd': foreground,
    })
    d.app._paste_preserving_clipboard = wrapper.__get__(d.app)
    d.app._arm_undo_timer = Mock()
    d.app.play_sound = Mock()
    d.app._on_unconfirmed_delivery = Mock()
    manager = SessionModeManager(
        abort_phrases=['abort'], live_surface_enabled=True, foreground_hwnd_resolver=foreground,
        inject_fn=Mock(), remove_chars_fn=Mock(), command_dispatch_fn=Mock(), agent_dispatch_fn=Mock(),
        foreground_exe_resolver=lambda: 'editor.exe',
    )
    d.app._session_mode_manager = manager
    d.app._ensure_session_mode_manager = lambda: manager
    d.app._live_surface_hold_parking_enabled = lambda: True
    d.app._park_hold_feedback = Mock()
    d.app.live_surface = NS(sync_draft=Mock())
    d.sender, d.keyboard, d.fields, d.manager = sender, keyboard, fields, manager
    return d


def finish_hold(d, text=WORDS):
    """Exercise the actual Hold History write, delivery and Full draft branch."""
    transcribe = next(node for node in ast.walk(d.tree)
                      if isinstance(node, ast.FunctionDef) and node.name == 'transcribe')
    for node in ast.walk(transcribe):
        if isinstance(node, ast.If) and ast.unparse(node.test) == "self.config['auto_paste'] or tutorial_waiting":
            send = node
            break
    body = next(node.body for node in ast.walk(transcribe)
                if isinstance(node, ast.If) and send in node.body)
    index = next(i for i, stmt in enumerate(body)
                 if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                 and ast.unparse(stmt.value.func) == 'self.add_to_history')
    namespace = dict(self=d.app, text=text, raw=text, audio_duration=0.5,
                     capture_target_hwnd=42,
                     tutorial_waiting=None, tutorial_capture=tutorial_capture, _paste=paste,
                     kept_session_draft=kept_session_draft, hold_continuation=NS(remember=Mock()))
    code = ast.Module(body=[*body[index:index + 3], send], type_ignores=[])
    exec(compile(code, '<ordinary Hold delivery>', 'exec'), namespace)
    return namespace['delivered']


def assert_untouched(d, original, sequence, *, no_return=True):
    assert d.fake.formats == original
    assert d.fake.seq == sequence and d.fake.empties == 0
    assert d.target.pasted == []
    assert not d.fields[44] and not d.fields[100]
    if no_return:
        assert all(key[1] != VK_RETURN for call in d.keyboard.calls for key in call.events)


def assert_hold_result(d, delivered, text=WORDS, *, recovered=False):
    records = d.history.recent()
    assert [(row['display_text'], row['status']) for row in records] == [
        (text, 'recovered' if recovered else 'success'),
    ]
    assert d.manager._parked_hold is not delivered
    assert d.manager.dictate_pending_buffer == ('' if delivered else text)
    assert d.app.live_surface.sync_draft.call_count == int(not delivered)
    d.manager._inject_fn.assert_not_called()
    assert not any('removed' in str(call).lower() for call in d.app._show_outcome_chip.call_args_list)
    if delivered:
        d.app._show_outcome_chip.assert_called_once_with('typed', 'success', 900)
        d.app._park_hold_feedback.assert_not_called()
    else:
        d.app._park_hold_feedback.assert_called_once_with('Delivery failed; draft kept')
        d.app.play_sound.assert_not_called()
        d.app._on_unconfirmed_delivery.assert_not_called()
        assert d.app._undo_unit is None


@pytest.mark.parametrize('case', REFUSALS)
@pytest.mark.parametrize('mode', ['readable', 'refused'])
def test_image_preflight_gets_one_typed_attempt(hold, monkeypatch, case, mode):
    d = hold
    original = install_clipboard(d, monkeypatch, case)
    sequence = d.fake.seq
    d.mode = mode
    # 1536f: fitting screenshots paste once, even if keyboard typing would fail.
    if case in ('1080p', '1440p', '4k'):
        assert finish_hold(d) is True
        assert d.target.pasted == [WORDS] and d.fields[43] == WORDS
        d.sender.assert_not_called()
        assert d.fake.formats[cb.CF_DIB] == original[cb.CF_DIB] and d.fake.empties == 2
        assert_hold_result(d, True)
        return
    preflight = cb.preflight_clipboard

    def refuse():
        refusal = preflight()
        assert refusal.kind == REFUSALS[case]
        return refusal

    monkeypatch.setattr(cb, 'preflight_clipboard', refuse)
    delivered = mode == 'readable'
    assert finish_hold(d) is delivered
    assert d.sender.call_count == 1
    assert d.fields[43] == (WORDS if delivered else '')
    assert len(d.keyboard.calls) == (len(WORDS) if delivered else 1)
    assert_hold_result(d, delivered)
    assert_untouched(d, original, sequence)


@pytest.mark.parametrize('focus', [(99, 8, 100), (42, 7, 44)], ids=['new-window', 'same-window'])
def test_target_changed_during_preflight_never_types(hold, monkeypatch, focus):
    d = hold
    original = install_clipboard(d, monkeypatch, '1080p')
    sequence = d.fake.seq
    preflight = cb.preflight_clipboard

    def change_target():
        saved = preflight()
        d.keyboard.focus['value'] = focus
        return saved

    monkeypatch.setattr(cb, 'preflight_clipboard', change_target)
    assert finish_hold(d) is False
    d.sender.assert_not_called()
    assert_hold_result(d, False)
    assert not d.fields[43]
    assert_untouched(d, original, sequence)


@pytest.mark.parametrize(('mode', 'received', 'calls'), [
    pytest.param('lossy', WORDS[:3], READBACK_CHECKPOINT, id='lossy'),
    pytest.param('unreadable', WORDS, len(WORDS), id='unreadable'),
    pytest.param('moves_while_typing', WORDS[:7], 7, id='focus-changes'),
])
def test_unconfirmed_input_keeps_one_full_history_row_and_draft(hold, monkeypatch, mode, received, calls):
    d = hold
    # 1536f: keep exercising typed fallback with an image over the new cap.
    original = install_clipboard(d, monkeypatch, 'oversized')
    sequence = d.fake.seq
    d.mode = mode
    assert finish_hold(d) is False
    assert d.sender.call_count == 1 and len(d.keyboard.calls) == calls
    assert d.fields[43] == received
    assert_hold_result(d, False, recovered=True)
    d.app._show_outcome_chip.assert_called_once_with(paste.TYPED_RECOVERY_WARNING, 'warning')
    assert_untouched(d, original, sequence)


def test_clipboard_refusal_after_staging_does_not_type(hold, monkeypatch):
    d = hold
    original = install_clipboard(d, monkeypatch, 'small')
    monkeypatch.setattr(cb, 'wait_for_clipboard_ready', lambda *_: 'busy')
    assert finish_hold(d) is False
    d.sender.assert_not_called()
    assert d.target.pasted == [] and d.fake.empties == 2
    assert d.fake.formats[cb.CF_DIB] == original[cb.CF_DIB]
    assert_hold_result(d, False)


def test_non_image_preflight_refusal_does_not_type(hold):
    d = hold
    original = {0x0201: b'synthetic unsupported format'}
    d.fake.formats = dict(original)
    sequence = d.fake.seq
    assert finish_hold(d) is False
    d.sender.assert_not_called()
    assert_hold_result(d, False)
    assert_untouched(d, original, sequence)


def test_failed_typed_first_attempt_is_not_repeated(hold, monkeypatch):
    d = hold
    # 1536f: keep the image unsaveable so a second typing attempt would be visible.
    original = install_clipboard(d, monkeypatch, 'oversized')
    sequence = d.fake.seq
    d.mode = 'refused'
    d.app._foreground_wants_typed_injection = lambda: True
    assert finish_hold(d) is False
    assert d.sender.call_count == 1 and len(d.keyboard.calls) == 1
    assert_hold_result(d, False)
    assert_untouched(d, original, sequence)


@pytest.mark.parametrize('process', ['slack.exe', 'windowsterminal.exe'])
def test_multiline_never_submits(hold, monkeypatch, process):
    d = hold
    # 1536f: keep the typed multiline safety check on an image over the cap.
    original = install_clipboard(d, monkeypatch, 'oversized')
    sequence = d.fake.seq
    monkeypatch.setattr(paste, 'foreground_process_name', lambda *_: process)
    monkeypatch.setattr(cb._user32, 'GetClassNameW',
                        lambda _, buf, __: setattr(buf, 'value', 'Synthetic') or 1, raising=False)
    text = 'First line.\nSecond line.'
    delivered = process == 'slack.exe'
    assert finish_hold(d, text) is delivered
    assert d.sender.call_count == 1
    assert d.fields[43] == (text if delivered else '')
    return_events = [[key[1] for key in call.events] for call in d.keyboard.calls
                     if any(key[1] == VK_RETURN for key in call.events)]
    assert return_events == ([[VK_SHIFT, VK_RETURN, VK_RETURN, VK_SHIFT]] if delivered else [])
    assert_hold_result(d, delivered, text)
    assert_untouched(d, original, sequence, no_return=not delivered)
