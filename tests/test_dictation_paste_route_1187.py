"""Paste-first dictation and visible fallback recovery; no desktop input."""
import logging
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from samsara import clipboard as cb, clipboard_recovery as recovery, clipboard_snapshot, paste
from samsara import dictation_history
from samsara.history import HistoryManager
from tests.test_clipboard_audit6 import fake, target  # noqa: F401
from tests.test_clipboard_settle_474 import transport  # noqa: F401


@pytest.fixture
def app(monkeypatch, fake_delivery_target):
    monkeypatch.setattr(paste.injection_safety, 'window_integrity',
                        lambda *_: NS(blocked=False, confirmed_ok=True))
    monkeypatch.setattr(paste, '_editor_snapshot', lambda: None)
    monkeypatch.setattr(paste.delivery_verify, 'snapshot', lambda: None)
    monkeypatch.setattr(paste.delivery_verify, 'verified_snapshot', lambda *args: None)
    monkeypatch.setattr(paste, 'flight_foreground_process_name', lambda: 'synthetic.exe')
    monkeypatch.setattr(paste.flight_recorder, 'record', Mock())
    return NS(config={}, _foreground_wants_typed_injection=lambda: False,
              _flight_foreground_process_name=lambda: 'synthetic.exe',
              _record_undoable_paste=Mock(), adaptive_learner=NS(record_transcription=Mock()),
              _show_outcome_chip=Mock(), play_sound=Mock())


@pytest.fixture
def recovery_history(app, tmp_path):
    history = HistoryManager(tmp_path / 'history.db')

    def log_history(**fields):
        entry = history.add(**fields)
        dictation_history.remember_entry(app, entry, fields['display_text'])

    app.history_db = history
    app._log_history = Mock(side_effect=log_history)
    try:
        yield history
    finally:
        history.close()


def deliver(app, text, **kwargs):
    return paste.paste_preserving_clipboard(app, text,
        paste_with_preservation_fn=cb.paste_with_preservation,
        get_foreground_hwnd_fn=lambda: 101, **kwargs)


@pytest.mark.parametrize('allowlisted', [True, False])
@pytest.mark.parametrize('length,threshold', [(300, 300), (301, 300), (5000, 300),
                                            (300, 1), (5000, 1000)])
def test_long_dictation_above_paste_threshold_pastes_once(
        app, transport, caplog, allowlisted, length, threshold):
    app.config['paste_min_chars'] = threshold
    app._foreground_wants_typed_injection = lambda: allowlisted
    typed = Mock(side_effect=AssertionError('normal dictation must paste'))
    text = 'x' * length
    with caplog.at_level(logging.INFO, logger='Samsara'):
        assert deliver(app, text, type_text_unicode_fn=typed)
    transport.copy.assert_called_once_with(text)
    transport.hotkey.assert_called_once_with('ctrl', 'v')
    transport.restore.assert_called_once_with(transport.saved)
    typed.assert_not_called()
    assert 'route=clipboard reason=normal_dictation' in caplog.text
    assert f'chars={length}' in caplog.text
    assert not any(call.args[0].startswith('Typing instead')
                   for call in app._show_outcome_chip.call_args_list)


@pytest.mark.parametrize('length,threshold', [(12, 300), (299, 10000), (5, 10)])
def test_short_allowlisted_delivery_keeps_1165_receipt_contract(app, transport, length, threshold):
    app.config['paste_min_chars'] = threshold
    app._foreground_wants_typed_injection = lambda: True
    text = 'x' * length
    typed = Mock(return_value=cb.TypedDispatch(length * 2, length * 2))
    result = deliver(app, text, type_text_unicode_fn=typed, return_delivery_confirmation=True)
    assert result == (True, False) and result.outcome == cb.DeliveryOutcome.UNVERIFIED
    typed.assert_called_once_with(text)
    transport.copy.assert_not_called()
    transport.hotkey.assert_not_called()


@pytest.mark.parametrize('failure', ['backup', 'busy', 'missing_unicode', 'opener'])
@pytest.mark.parametrize('partial', [False, True])
def test_impossible_paste_announces_one_reason_then_types_without_retry(
        app, transport, recovery_history, caplog, failure, partial):
    text = 'Synthetic long dictation. ' * 200
    if failure == 'backup':
        transport.saved.lost[0] = 'clipboard backup timed out'
    elif failure == 'busy':
        transport.native.busy_until = 10
    elif failure == 'missing_unicode':
        transport.native.unicode = False
    else:
        transport.native.other_opener_until = 10
    reason = 'clipboard_backup_unavailable' if failure == 'backup' else 'clipboard_not_ready'

    def type_text(value):
        # 1304r: the route reason stays in diagnostics and the warning follows readback.
        app._show_outcome_chip.assert_not_called()
        assert value == text
        return cb.TypedDispatch(4, len(text) * 2, 'cancelled') if partial else cb.TypedDispatch(
            len(text) * 2, len(text) * 2)

    typed = Mock(side_effect=type_text)
    with caplog.at_level(logging.INFO, logger='Samsara'):
        result = deliver(app, text, type_text_unicode_fn=typed, return_delivery_confirmation=True)
    assert result == (False, False) and result.outcome == cb.DeliveryOutcome.TYPED_NOT_VERIFIABLE
    assert result.dispatch == ('partial' if partial else None)
    typed.assert_called_once_with(text)
    app._show_outcome_chip.assert_called_once_with(paste.TYPED_RECOVERY_WARNING, 'warning')
    entry, = recovery_history.recent()
    assert (entry['raw_text'], entry['status']) == (text, 'recovered')
    transport.hotkey.assert_not_called()
    if failure == 'backup':
        transport.copy.assert_not_called()
        transport.restore.assert_not_called()
    else:
        transport.restore.assert_called_once_with(transport.saved)
    assert f'route=typed_fallback reason={reason} chars={len(text)}' in caplog.text
    assert text not in caplog.text
    app._record_undoable_paste.assert_not_called()
    app.adaptive_learner.record_transcription.assert_not_called()


@pytest.mark.parametrize('caller', ['clipboard_only', 'no_feedback', 'silent'])
def test_clipboard_safety_fallback_keeps_existing_caller_contract(
        app, transport, recovery_history, caller, monkeypatch):
    transport.saved.lost[0] = 'clipboard backup timed out'
    if caller == 'clipboard_only':
        # 1304i: the opt-in agent timeout uses the preflight reader.
        monkeypatch.setattr(cb, 'preflight_clipboard', lambda: cb.Unsaveable(cb.UnsaveableKind.TIMEOUT))
    kwargs = {'clipboard_only': True} if caller == 'clipboard_only' else (
        {'feedback': 'silent'} if caller == 'silent' else {})
    if caller == 'no_feedback':
        app._show_outcome_chip = None
    text = 'Synthetic words. ' * 30
    typed = Mock(return_value=True)
    result = deliver(app, text, type_text_unicode_fn=typed,
                     return_delivery_confirmation=True, **kwargs)
    assert result == (False, False)
    if caller == 'clipboard_only':
        typed.assert_not_called()
    else:
        # 1304r: the tuple shape is stable even when an unreadable send fails.
        assert result.outcome == cb.DeliveryOutcome.TYPED_NOT_VERIFIABLE
        typed.assert_called_once_with(text)
    if caller == 'no_feedback':
        entry, = recovery_history.recent()
        assert (entry['raw_text'], entry['status']) == (text, 'recovered')
    else:
        assert not recovery_history.recent()
        app._show_outcome_chip.assert_not_called()
    transport.copy.assert_not_called()
    transport.hotkey.assert_not_called()


def test_changed_clipboard_cancels_without_typing(app, transport):
    transport.native.change_at = .02
    typed = Mock()
    assert not deliver(app, 'Synthetic words.', type_text_unicode_fn=typed)
    typed.assert_not_called()
    transport.hotkey.assert_not_called()
    assert not any(call.args[0].startswith('Typing instead')
                   for call in app._show_outcome_chip.call_args_list)


def test_changed_target_cancels_before_fallback_notice(app, transport):
    transport.saved.lost[0] = 'clipboard backup timed out'
    typed = Mock()
    assert not deliver(app, 'Synthetic words.', type_text_unicode_fn=typed,
                       before_paste=lambda: False)
    typed.assert_not_called()
    assert not any(call.args[0].startswith('Typing instead')
                   for call in app._show_outcome_chip.call_args_list)


def test_unacknowledged_paste_never_retries_with_typing(app, transport, monkeypatch):
    monkeypatch.setattr(cb, 'message_paste_to_focused_control', lambda: cb.DeliveryOutcome.UNVERIFIED)
    typed = Mock()
    result = deliver(app, 'Synthetic words.', type_text_unicode_fn=typed,
                     return_delivery_confirmation=True)
    assert result == (True, False)
    typed.assert_not_called()
    transport.hotkey.assert_called_once_with('ctrl', 'v')


def test_explicit_type_it_keeps_clipboard_and_records_reason(app, transport, caplog):
    typed = Mock(return_value=cb.TypedDispatch(6, 6))
    token = recovery._attempt.set(recovery.Attempt(mode='type'))
    try:
        with caplog.at_level(logging.INFO, logger='Samsara'):
            assert deliver(app, 'abc', type_text_unicode_fn=typed)
    finally:
        recovery._attempt.reset(token)
    typed.assert_called_once_with('abc')
    transport.copy.assert_not_called()
    transport.hotkey.assert_not_called()
    assert 'route=typed reason=explicit_type_request chars=3' in caplog.text


@pytest.mark.parametrize('display', ['Full', 'Compact'])
@pytest.mark.parametrize('failure', ['backup', 'not_ready'])
def test_fallback_notice_reaches_both_displays_before_typing(
        qapp, app, transport, recovery_history, monkeypatch, display, failure):
    import os
    from pathlib import Path
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtTest import QTest
    from samsara.live_surface.feedback import schedule_feedback
    from samsara.live_surface.controller import LiveSurfaceController, LiveSurfaceIndicatorAdapter
    from samsara.live_surface.model import LiveSurfaceModel
    from samsara.ui.listening_indicator import ListeningIndicator
    from samsara.ui import theme

    monkeypatch.setenv('QT_QPA_FONTDIR', 'C:/Windows/Fonts')
    app.config['ui'] = {'live_surface': {'enabled': display == 'Full'}}
    app._schedule_ui = lambda fn, *args, **kwargs: fn(*args, **kwargs)
    controller = None
    pending = []
    if display == 'Full':
        monkeypatch.setattr('samsara.live_surface.controller.qt_runtime.post', pending.append)
        controller = LiveSurfaceController(app, model=LiveSurfaceModel())
        app.live_surface = controller
        controller.start()
        indicator = LiveSurfaceIndicatorAdapter(controller)
    else:
        indicator = ListeningIndicator()
    app.listening_indicator = indicator
    shown = []
    widget = controller.widget if controller else indicator
    widget.show()
    qapp.processEvents()
    before = widget.grab().toImage()

    def show(label, kind, *ttl):
        shown.append((label, kind))
        schedule_feedback(app, label, kind, 4000)
    app._show_outcome_chip = show
    expected = paste.TYPED_RECOVERY_WARNING
    if failure == 'backup':
        transport.saved.lost[0] = 'clipboard backup timed out'
    else:
        transport.native.busy_until = 10

    def type_text(text):
        assert not shown  # 1304r: display one recovery warning after the attempt.
        return cb.TypedDispatch(len(text) * 2, len(text) * 2)

    def assert_warning_visible():
        if controller:
            while pending:
                pending.pop(0)()
            controller.drain()
            assert controller.view().notice.message == expected
        else:
            assert indicator._active_chip() == (expected, 'warning')
        if output := os.environ.get('DELIVERY_1187_ARTIFACTS'):
            QTest.qWait(160)  # Capture the real Full display after its 120 ms resize.
            after = widget.grab().toImage()
            width, height = max(before.width(), after.width()), max(before.height(), after.height())
            comparison = QImage(width * 2 + 48, height + 100, QImage.Format.Format_ARGB32)
            comparison.fill(QColor(theme.BG0))
            painter = QPainter(comparison)
            painter.setPen(QColor(theme.TEXT_PRIMARY))
            painter.setFont(theme.qfont(theme.TYPE_MIN))
            painter.drawText(12, 24, f'{display}: BEFORE (master)')
            painter.drawText(width + 36, 24, f'{display}: AFTER (this change)')
            painter.drawImage(12, 52, before)
            painter.drawImage(width + 36, 52, after)
            painter.end()
            assert comparison.save(str(Path(output) / f'{display.lower()}_{failure}_BEFORE_left_AFTER_right.png'))

    try:
        result = deliver(app, 'Synthetic fallback. ' * 30, type_text_unicode_fn=type_text,
                         return_delivery_confirmation=True)
        assert result == (False, False)
        assert result.outcome == cb.DeliveryOutcome.TYPED_NOT_VERIFIABLE
        assert shown == [(expected, 'warning')]
        assert_warning_visible()
        app.play_sound.assert_not_called()
    finally:
        (controller or indicator).close()
        qapp.processEvents()


@pytest.fixture
def fenced_transport(fake, target, monkeypatch):
    fake.formats = {cb.CF_UNICODETEXT: 'original'.encode('utf-16-le') + bytes(2)}
    copy = Mock(wraps=clipboard_snapshot._stage_fenced_text)
    restore = Mock(wraps=clipboard_snapshot._restore_fenced_clipboard)
    monkeypatch.setattr(clipboard_snapshot, '_stage_fenced_text', copy)
    monkeypatch.setattr(clipboard_snapshot, '_restore_fenced_clipboard', restore)
    monkeypatch.setattr(cb, 'message_paste_to_focused_control', lambda: cb.DeliveryOutcome.SENT)
    return NS(fake=fake, target=target, restore=restore, copy=copy)

def deliver_hold(app, text, **kwargs):
    app._paste_preserving_clipboard = lambda text, **options: deliver(app, text, **options)
    return paste.paste_ordinary_hold(app, text, **kwargs)


@pytest.mark.parametrize('failure', ['backup', 'not_ready'])
@pytest.mark.parametrize('length', [246, 301, 5000])
def test_refusal_never_types_at_any_length(app, fenced_transport, caplog, monkeypatch, failure, length):
    kind = cb.UnsaveableKind.TIMEOUT if failure == 'backup' else cb.UnsaveableKind.BUSY
    if failure == 'backup':
        monkeypatch.setattr(cb, 'preflight_clipboard', lambda: cb.Unsaveable(kind))
    else:
        monkeypatch.setattr(cb, 'wait_for_clipboard_ready', lambda *_: 'timeout')
    text = 'x' * length
    typed = Mock()
    with caplog.at_level(logging.INFO, logger='Samsara'):
        result = deliver_hold(app, text, type_text_unicode_fn=typed, return_delivery_confirmation=True)
    assert result == (False, False) and result.outcome == cb.Unsaveable(kind)
    assert 'unsaveable(' + kind.value + ')' in caplog.text
    assert text not in caplog.text
    assert fenced_transport.fake.text() == 'original' and not fenced_transport.target.pasted
    typed.assert_not_called()
    app._record_undoable_paste.assert_not_called()
    if failure == 'backup':
        fenced_transport.copy.assert_not_called()
        fenced_transport.restore.assert_not_called()
    else:
        fenced_transport.restore.assert_called_once()


@pytest.mark.parametrize('caller', ['clipboard_only', 'no_feedback', 'silent'])
def test_timeout_never_types_for_any_caller(app, fenced_transport, monkeypatch, caller):
    outcome = cb.Unsaveable(cb.UnsaveableKind.TIMEOUT)
    monkeypatch.setattr(cb, 'preflight_clipboard', lambda: outcome)
    kwargs = {'clipboard_only': True} if caller == 'clipboard_only' else (
        {'feedback': 'silent'} if caller == 'silent' else {})
    if caller == 'no_feedback':
        app._show_outcome_chip = None
    typed = Mock()
    send = deliver if caller == 'clipboard_only' else deliver_hold
    result = send(app, 'Synthetic words.', type_text_unicode_fn=typed,
                     return_delivery_confirmation=True, **kwargs)
    assert result == (False, False) and result.outcome == outcome
    typed.assert_not_called()
    fenced_transport.copy.assert_not_called()
    assert not fenced_transport.target.pasted


def test_changed_target_cancels_before_preflight(app, fenced_transport, monkeypatch):
    preflight = Mock(side_effect=AssertionError('target check must run first'))
    monkeypatch.setattr(cb, 'preflight_clipboard', preflight)
    typed = Mock()
    assert not deliver_hold(app, 'Synthetic words.', type_text_unicode_fn=typed,
                       before_paste=lambda: False)
    typed.assert_not_called()
    preflight.assert_not_called()
    fenced_transport.copy.assert_not_called()
