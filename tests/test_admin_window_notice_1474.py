"""Hold and Wake Administrator refusals through fake Windows targets."""

import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from samsara import clipboard as cb, config_defaults, injection_safety as integrity, paste
from tests.test_hold_image_clipboard_typed_1463b import (
    assert_untouched,
    delivery,  # noqa: F401
    fake,  # noqa: F401
    finish_hold,
    hold,  # noqa: F401
    install_clipboard,
    target,  # noqa: F401
)
from tests.test_hold_only_clipboard_fence_1304i import _method


WORDS = 'Synthetic capture for History.'


@pytest.fixture
def windows(hold, monkeypatch):
    d = hold
    d.rids = {42: 0x2000, 100: 0x3000}
    d.foreground = lambda: d.keyboard.focus['value'][0]
    d.focus_admin = lambda: d.keyboard.focus.__setitem__('value', (100, 9, 100))
    d.primer = Mock()
    monkeypatch.setattr(sys.modules['pyautogui'], 'press', d.primer, raising=False)
    monkeypatch.setattr(paste, '_get_foreground_hwnd', d.foreground)
    monkeypatch.setattr(paste.time, 'sleep', lambda _: None)

    def verdict(hwnd=None):
        own, target_rid = 0x2000, d.rids[hwnd or d.foreground()]
        return integrity.IntegrityVerdict(
            integrity.HIGHER if target_rid > own else integrity.OK,
            own, target_rid, 'token', 'fake window', 0)

    monkeypatch.setattr(integrity, 'window_integrity', verdict)
    d.app._sound_cache = {'window_locked': object()}
    d.app._play_window_locked = _method(d.tree, '_play_window_locked', {}).__get__(d.app)
    d.app._deliver_text_to_focused_editor = _method(
        d.tree, '_deliver_text_to_focused_editor', {'_paste': paste}).__get__(d.app)
    d.app._apply_verbatim_if_active = lambda text: text
    d.app._output_dictation = _method(d.tree, '_output_dictation', {
        '_get_foreground_hwnd': d.foreground,
        'time': time,
        'logger': paste.logger,
        'config_defaults': config_defaults,
        'diagnostics': SimpleNamespace(record=Mock(), DiagRecord=SimpleNamespace),
        '_languages': SimpleNamespace(describe_diagnostics_language=lambda *_: 'en'),
    }).__get__(d.app)
    d.app._foreground_process_name = lambda: 'editor.exe'
    d.app.config['add_trailing_space'] = False
    original = install_clipboard(d, monkeypatch, 'nonrendering')
    sequence = d.fake.seq
    d.assert_untouched = lambda: assert_untouched(d, original, sequence)
    return d


def assert_refusal(d, mode):
    d.assert_untouched()
    d.primer.assert_not_called()
    d.sender.assert_not_called()
    assert not d.keyboard.calls
    assert [(row['display_text'], row['status'], row['mode'])
            for row in d.history.recent()] == [(WORDS, 'failed', mode)]
    d.app._show_outcome_chip.assert_called_once_with(paste.ADMIN_HISTORY_NOTICE, 'error', 5000)
    d.app.play_sound.assert_called_once_with('window_locked')
    d.app._park_hold_feedback.assert_not_called()


def test_hold_early_refusal_writes_history_before_notice(windows):
    d = windows
    d.rids[42] = 0x3000
    d.app._show_outcome_chip.side_effect = lambda *_: (
        d.history.recent()[0]['display_text'] == WORDS or pytest.fail('History was not saved'))
    assert paste.refuse_elevated_hold(d.app, WORDS, WORDS, .5, d.foreground, 42)
    assert_refusal(d, 'hold')


@pytest.mark.parametrize('change', ['after_initial_check', 'during_preflight'])
def test_hold_late_refusal_never_types_or_parks(windows, monkeypatch, change):
    d = windows
    assert not paste.refuse_elevated_hold(d.app, WORDS, WORDS, .5, d.foreground, 42)
    if change == 'after_initial_check':
        d.focus_admin()
    else:
        def preflight():
            d.focus_admin()
            return cb.Unsaveable(cb.UnsaveableKind.IMAGE, preflight_refusal=True)

        monkeypatch.setattr(cb, 'preflight_clipboard', preflight)
    assert finish_hold(d, WORDS) is False
    assert_refusal(d, 'hold')


def start_wake(d, *, profile=True, first=True):
    d.app.app_state = 'wake_session' if profile else 'long_dictation'
    d.app._wake_profile_active = profile
    d.app._wake_session_target_process = 'editor.exe'
    d.app._wake_session_target_hwnd = 42
    d.app._wake_session_first_chunk = first
    d.app.wake_dictation_buffer = []


@pytest.mark.parametrize('route', ['first', 'subsequent', 'long', 'focus_changed'])
def test_wake_refusal_keeps_words_without_primer_or_success(windows, route):
    d = windows
    start_wake(d, profile=route != 'long', first=route != 'subsequent')
    if route == 'focus_changed':
        d.focus_admin()
    else:
        d.rids[42] = 0x3000
    assert d.app._output_dictation(WORDS) is False
    assert_refusal(d, 'wake')


def test_wake_focus_change_during_probe_stops_before_primer(windows, monkeypatch):
    d = windows
    start_wake(d)
    verdict = integrity.window_integrity

    def switch(hwnd=None):
        answer = verdict(hwnd)
        d.focus_admin()
        return answer

    monkeypatch.setattr(integrity, 'window_integrity', switch)
    assert d.app._output_dictation(WORDS) is False
    assert_refusal(d, 'wake')


def test_wake_late_refusal_before_clipboard_write(windows, monkeypatch):
    d = windows
    start_wake(d, profile=False)

    def backup():
        d.focus_admin()
        return cb.ClipboardSnapshot()

    monkeypatch.setattr(cb, 'save_clipboard', backup)
    assert d.app._output_dictation(WORDS) is False
    assert_refusal(d, 'wake')


def test_wake_keeps_later_chunks_without_overwriting_notice(windows):
    d = windows
    start_wake(d)
    d.rids[42] = 0x3000
    assert d.app._output_dictation(WORDS) is False
    d.rids[42] = 0x2000
    assert d.app._output_dictation('Synthetic second chunk.') is False
    assert len(d.history.recent()) == 2
    d.app._show_outcome_chip.assert_called_once_with(paste.ADMIN_HISTORY_NOTICE, 'error', 5000)
    d.primer.assert_not_called()
    d.sender.assert_not_called()
    d.assert_untouched()


@pytest.mark.parametrize('rid', [0x2000, 0x1000])
@pytest.mark.parametrize('mode', ['hold', 'wake'])
def test_equal_or_lower_integrity_delivers(windows, rid, mode):
    d = windows
    d.rids[42] = rid
    if mode == 'hold':
        assert finish_hold(d, WORDS) is True  # Guarded typing after refused image preflight.
        assert d.fields[43] == WORDS
        d.assert_untouched()
    else:
        start_wake(d)
        d.fake.no_data_formats.clear()
        d.fake.formats = {cb.CF_UNICODETEXT: 'Synthetic clipboard\0'.encode('utf-16-le')}
        assert d.app._output_dictation(WORDS) is True
        assert [call.args for call in d.primer.call_args_list] == [('x',), ('backspace',)]
        assert d.target.pasted == [WORDS]
    d.app._show_outcome_chip.assert_called_once_with('typed', 'success', 900)


@pytest.mark.parametrize('display', ['Full', 'Compact'])
def test_complete_notice_fits_both_displays(windows, qapp, monkeypatch, tmp_path, display):
    from samsara.live_surface.controller import LiveSurfaceController, LiveSurfaceIndicatorAdapter
    from samsara.live_surface.feedback import schedule_feedback
    from samsara.ui.indicator_message_layout import message_lines
    from samsara.ui.listening_indicator import ListeningIndicator

    d = windows
    app = d.app
    app.config['ui'] = {'live_surface': {'enabled': display == 'Full'}}
    app._schedule_ui = lambda fn, *args: fn(*args)
    app._show_outcome_chip.side_effect = lambda *args: schedule_feedback(app, *args)
    controller = None
    pending = []
    if display == 'Full':
        monkeypatch.setattr('samsara.live_surface.controller.qt_runtime.post', pending.append)
        controller = LiveSurfaceController(app)
        app.live_surface = controller
        controller.start()
        indicator = LiveSurfaceIndicatorAdapter(controller)
    else:
        indicator = ListeningIndicator()
    app.listening_indicator = indicator
    d.rids[42] = 0x3000
    try:
        assert paste.refuse_elevated_hold(app, WORDS, WORDS, .5, d.foreground, 42)
        if controller is not None:
            while pending:
                pending.pop(0)()
            controller.drain()
            widget = controller.widget
            widget.refresh(controller.view(), animate=False)
            assert controller.view().notice.message == paste.ADMIN_HISTORY_NOTICE
        else:
            widget = indicator
            label, severity = indicator._active_chip()
            assert (label, severity) == (paste.ADMIN_HISTORY_NOTICE, 'error')
            _, elided = message_lines(label, indicator._chip_font(), indicator._chip_width(label) - 24)
            assert not elided
        widget.show()
        qapp.processEvents()
        if controller is not None:
            notice = next(item for item in (widget._chip, widget._band) if item and item.notice)
            assert not notice.elided
        assert widget.grab().save(str(tmp_path / f'{display}-Administrator-notice.png'))
    finally:
        (controller or indicator).close()
