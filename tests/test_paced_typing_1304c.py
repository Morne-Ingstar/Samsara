"""Disposable Qt receiver and clipboard fixtures for guarded paced typing."""

import ctypes
import time
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QTextEdit
import pytest

from samsara import clipboard as cb, delivery_verify as dv, paste, typed_delivery
from samsara import typed_dispatch as dispatch
from samsara import clipboard_recovery, dictation_history, dictation_retry, session_feedback
from samsara.history import HistoryManager
from tests.test_hold_only_clipboard_fence_1304i import _batch_hold, delivery, fake, target  # noqa: F401
from tests.test_t84_unicode_delivery_1166s import keyboard  # noqa: F401

LONG = ('A “synthetic” phrase — with punctuation, an emoji 😀, and repeats.\n' * 4
        + 'A final line (with brackets).')


class ThrottledChat(QTextEdit):
    receive = Signal(object)

    def __init__(self):
        super().__init__()
        self.receive.connect(self._schedule_character, Qt.ConnectionType.QueuedConnection)
        self._pending_characters = deque()
        self.submissions = 0
        self.chords = []

    def _schedule_character(self, events):
        self._pending_characters.append(events)
        # 1304s: Qt timers that become due together may fire out of input order.
        QTimer.singleShot(20, self, self._apply_next_character)

    def _apply_next_character(self):
        events = self._pending_characters.popleft()
        if any(vk == dispatch.VK_RETURN for vk, _, _ in events):
            self.chords.append(events)
            modifiers = Qt.KeyboardModifier.ShiftModifier if len(events) == 4 else Qt.KeyboardModifier.NoModifier
            QCoreApplication.sendEvent(self, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, modifiers))
            return
        text = b''.join(scan.to_bytes(2, 'little') for _, scan, _ in events[::2]).decode('utf-16-le')
        self.insertPlainText(text)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Return:
            if event.modifiers() == Qt.KeyboardModifier.NoModifier:
                self.submissions += 1
            else:
                self.insertPlainText('\n')
        else:
            super().keyPressEvent(event)


def test_250_plus_characters_reach_throttled_qtextedit_without_submitting(qapp, monkeypatch,
                                                                      fake_delivery_target):
    editor = ThrottledChat()
    captured = []
    reads = []
    notices = []

    def send(count, inputs, _size):
        now = time.perf_counter()
        events = [(i.union.ki.wVk, i.union.ki.wScan, i.union.ki.dwFlags) for i in inputs]
        previous = captured[-1][0] if captured else None
        captured.append((now, events))
        if previous is None or now - previous >= 0.006:
            editor.receive.emit(events)
        return count

    def snapshot():
        reads.append(time.perf_counter())
        payload = editor.toPlainText().encode('utf-16-le')
        cursor = editor.textCursor().position()
        return (101, 'fixture', payload, cursor, cursor, len(reads)), False

    class Indicator:
        def show_feedback(self, text, kind, _ttl, feedback):
            notices.append((text, kind, feedback.owner, len(captured)))

        def clear_feedback(self, owner):
            notices.append((None, None, owner, len(captured)))

    monkeypatch.setattr(cb, '_paste_target', lambda: (101, 7, 102))
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState', lambda _: 0)
    monkeypatch.setattr(ctypes.windll.user32, 'SendInput', send)
    monkeypatch.setattr(cb._user32, 'GetClassNameW',
                        lambda hwnd, buf, _: setattr(buf, 'value', 'Chrome_WidgetWin_1') or 1,
                        raising=False)
    monkeypatch.setattr(paste, 'foreground_process_name', lambda *_: 'fixture.exe')
    monkeypatch.setattr(paste.injection_safety, 'window_integrity',
                        lambda: SimpleNamespace(blocked=False, confirmed_ok=True))
    monkeypatch.setattr(dv, 'snapshot', snapshot)
    app = SimpleNamespace(config={'paste_min_chars': 1000}, _show_outcome_chip=Mock(),
                          _foreground_wants_typed_injection=lambda: True,
                          _flight_foreground_process_name=lambda: 'fixture.exe',
                          adaptive_learner=SimpleNamespace(record_transcription=Mock()),
                          listening_indicator=Indicator(),
                          _schedule_ui=lambda fn, *args: QTimer.singleShot(0, qapp, lambda: fn(*args)))
    try:
        result = typed_delivery.deliver(
            paste.paste_preserving_clipboard, app, LONG, return_delivery_confirmation=True,
            paste_with_preservation_fn=Mock(side_effect=AssertionError('typed route only')),
            get_foreground_hwnd_fn=lambda: 101,
        )
        qapp.processEvents()
        assert len(LONG) >= 250 and len(captured) == len(LONG)
        assert editor.toPlainText() == LONG
        assert editor.submissions == 0 and len(editor.chords) == LONG.count('\n')
        assert all(chord == [(0x10, 0, 0), (0x0D, 0, 0), (0x0D, 0, 2), (0x10, 0, 2)]
                   for chord in editor.chords)
        assert len(reads) == 2 and reads[-1] - captured[-1][0] >= 0.06
        assert result == (True, True) and result.readback == 'arrived'
        assert notices[0][:3] == (typed_delivery.TYPING_STATUS, 'running', 'typing')
        assert notices[0][3] < len(LONG) and notices[-1] == (None, None, 'typing', len(LONG))
    finally:
        editor.close()


@pytest.mark.parametrize('target_mode', ['healthy', 'lossy', 'unreadable'])
def test_failed_backup_checks_typed_arrival_and_keeps_the_full_take(
        qapp, monkeypatch, fake, target, tmp_path, target_mode):
    editor = ThrottledChat()
    words = 'A synthetic delivery to a disposable chat field.\n' + LONG
    calls = []
    reads = []
    value_reads = []
    last_packet = None

    def send(count, inputs, _size):
        nonlocal last_packet
        now = time.perf_counter()
        events = [(i.union.ki.wVk, i.union.ki.wScan, i.union.ki.dwFlags) for i in inputs]
        calls.append(events)
        packet = bool(events[0][2] & dispatch.UNICODE)
        if target_mode != 'lossy' or not packet or last_packet is None or now - last_packet >= .1:
            editor.receive.emit(events)
            if packet:
                last_packet = now
        return count  # Even discarded key-downs were accepted by SendInput.

    def snapshot():
        reads.append(None)
        if target_mode == 'unreadable':
            return None
        # Model a TextPattern that can read the empty field but can't expose
        # a usable caret once the browser publishes typed text.
        assert not editor.toPlainText()
        return _field('', 0)

    def value_snapshot(hwnd):
        assert hwnd == 101
        value_reads.append(None)
        if target_mode != 'unreadable':
            return _field(editor.toPlainText(), None)
        return None

    monkeypatch.setattr(ctypes.windll.user32, 'SendInput', send)
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState', lambda _: 0)
    monkeypatch.setattr(cb, '_paste_target', lambda: (101, 7, 102))
    monkeypatch.setattr(cb, 'time', time)
    monkeypatch.setattr(cb, 'save_clipboard', lambda: cb._failed_snapshot('synthetic unreadable backup'))
    monkeypatch.setattr(cb._user32, 'GetClassNameW', lambda *_: 0, raising=False)
    monkeypatch.setattr(paste, 'foreground_process_name', lambda *_: 'claude.exe')
    monkeypatch.setattr(paste.injection_safety, 'window_integrity',
                        lambda: SimpleNamespace(blocked=False, confirmed_ok=True))
    monkeypatch.setattr(dv, 'snapshot', snapshot)
    monkeypatch.setattr(dv, '_value_snapshot', value_snapshot)
    monkeypatch.setattr('samsara.recent_privacy.focused_target',
                        lambda: SimpleNamespace(reason='', app='fixture.exe', sensitive=False))
    history = HistoryManager(tmp_path / 'history.db')
    app = SimpleNamespace(config={}, _foreground_wants_typed_injection=lambda: False,
                          _flight_foreground_process_name=lambda: 'fixture.exe',
                          _show_outcome_chip=Mock(), _on_unconfirmed_delivery=Mock(),
                          play_sound=Mock(), adaptive_learner=Mock(), history_db=history)

    def log_history(**fields):
        entry = history.add(**fields)
        dictation_history.remember_entry(app, entry, fields['display_text'])

    app._log_history = Mock(side_effect=log_history)
    try:
        app._log_history(raw_text=words, display_text=words, status='success', entry_type='dictation')
        result = typed_delivery.deliver(
            paste.paste_preserving_clipboard, app, words, return_delivery_confirmation=True,
            get_foreground_hwnd_fn=lambda: 101,
        )
        entry, = history.recent()
        assert entry['display_text'] == words
        assert editor.submissions == 0 and not target.pasted and fake.empties == 0
        app._on_unconfirmed_delivery.assert_not_called()
        app.play_sound.assert_not_called()
        app._log_history.assert_called_once()  # Recovery updates the existing take.
        if target_mode == 'healthy':
            assert result == (True, True) and result.outcome == cb.DeliveryOutcome.CONFIRMED
            assert len(reads) == 1 and len(value_reads) == 3
            assert len(calls) == len(words) and editor.toPlainText() == words
            assert entry['status'] == 'success'
            app._show_outcome_chip.assert_not_called()
            app.adaptive_learner.record_transcription.assert_called_once_with(words)
        else:
            assert result == (False, False) and entry['status'] == 'recovered'
            app._show_outcome_chip.assert_called_once_with(paste.TYPED_RECOVERY_WARNING, 'warning')
            app.adaptive_learner.record_transcription.assert_not_called()
            assert app._undo_unit is None
            if target_mode == 'lossy':
                assert result.outcome == cb.DeliveryOutcome.TYPED_NOT_ARRIVED
                assert len(reads) == 1 and len(value_reads) == 2
                assert len(calls) == 20 and 0 < len(editor.toPlainText()) < 10
            else:
                assert result.outcome == cb.DeliveryOutcome.TYPED_NOT_VERIFIABLE
                assert len(reads) == len(value_reads) == 1
                assert len(calls) == len(words) and editor.toPlainText() == words
    finally:
        editor.close()
        history.close()


@pytest.mark.parametrize('trigger', ['focus', 'escape'])
def test_stops_after_80_characters_including_surrogate_pairs(keyboard, monkeypatch, trigger):
    def accept(index, count):
        if index == 79 and trigger == 'focus':
            keyboard.focus['value'] = (877, 7, 102)
        return count

    keyboard.accept = accept
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState',
                        lambda key: 0x8000 if trigger == 'escape' and key == 0x1B
                        and len(keyboard.calls) == 80 else 0)
    receipt = cb.type_text_unicode('😀a' * 65)
    assert receipt.state == 'partial'
    assert receipt.reason == ('target_changed' if trigger == 'focus' else 'cancelled')
    assert (receipt.characters, receipt.total_characters, receipt.accepted) == (80, 130, 240)
    assert len(keyboard.calls) == 80


@pytest.mark.parametrize('modifier', dispatch.MODIFIERS)
def test_held_modifier_delays_start(keyboard, monkeypatch, modifier):
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState',
                        lambda key: 0x8000 if key == modifier and keyboard.clock.now < .15 else 0)
    receipt = cb.type_text_unicode('abc')
    assert receipt and .15 <= keyboard.calls[0].at < .16


def test_modifier_held_through_deadline_sends_nothing(keyboard, monkeypatch):
    monkeypatch.setattr(ctypes.windll.user32, 'GetAsyncKeyState', lambda key: 0x8000 if key == 0x11 else 0)
    receipt = cb.type_text_unicode('abc')
    assert not keyboard.calls and receipt.reason == 'modifiers_held'
    assert keyboard.clock.now == pytest.approx(dispatch.TYPE_SETTLE_S + .4)


def test_terminal_multiline_is_refused_before_any_input(keyboard, monkeypatch):
    monkeypatch.setattr(paste, 'foreground_process_name', lambda *_: 'windowsterminal.exe')
    monkeypatch.setattr(cb._user32, 'GetClassNameW', lambda *_: 0, raising=False)
    receipt = cb.type_text_unicode('synthetic\nsecond line')
    assert not keyboard.calls and receipt.reason == 'unsafe_newline'


def test_native_capture_must_match_the_application_target(keyboard):
    receipt = typed_delivery.send_to_window(cb.type_text_unicode, 'abc', 303)
    assert not keyboard.calls and receipt.reason == 'target_changed'


def _field(text, caret):
    return (101, 'fixture', text.encode('utf-16-le'), caret, caret, 1), False


@pytest.mark.parametrize('wanted,actual,caret,status,index', [
    ('"word" - (', '“word” — ()', 10, 'arrived', None),
    ('second line', 'secon line', 10, 'mismatch', 6),
    ('word', 'word!', 5, 'mismatch', 5),
])
def test_normalized_readback_once_without_granting_edit_authority(monkeypatch, wanted, actual,
                                                               caret, status, index):
    read = Mock(return_value=_field(actual, caret))
    monkeypatch.setattr(dv, 'snapshot', read)
    result = dv.typed_readback(_field('', 0), wanted, 101)
    assert (result.status, result.mismatch_at, result.exact) == (status, index, None)
    read.assert_called_once_with()


def test_text_pattern_compares_the_whole_field_with_a_renderer_caret_mismatch(monkeypatch):
    wanted = 'First “line” 😀\nSecond line.'
    actual = 'Before: ' + wanted.replace('\n', '\r\n') + ' suffix'
    read = Mock(return_value=_field(actual, 4))
    monkeypatch.setattr(dv, 'snapshot', read)
    before = _field('Before:  suffix', 8)
    result = dv.typed_readback(before, wanted, 101)
    assert result == dv.TypedReadback('arrived', characters=len(wanted))
    read.assert_called_once_with()


def test_unreadable_initial_field_is_never_read_again(monkeypatch):
    read = Mock(side_effect=AssertionError('no initial proof'))
    monkeypatch.setattr(dv, 'snapshot', read)
    assert dv.typed_readback(None, 'synthetic', 101).status == 'not verifiable'
    read.assert_not_called()


def test_value_only_readback_can_confirm_an_insertion_without_a_caret(monkeypatch):
    read = Mock(return_value=_field('before “synthetic” after', None))
    monkeypatch.setattr(dv, '_value_snapshot', read)
    before = _field('before  after', None)
    result = dv.typed_readback(before, '"synthetic"', 101)
    assert result.status == 'arrived' and result.exact is None
    read.assert_called_once_with(101)


def test_prepared_fallback_recovery_retires_pending_text_without_a_second_warning(delivery, monkeypatch):
    d = delivery
    words = 'A synthetic prepared take.'
    manager = SimpleNamespace(dictate_pending_buffer=words, _dictate_pending_buffer=words,
                              _clipboard_choice=None, _dictate_target_hwnd=42,
                              _dictate_target_process='editor.exe')
    monkeypatch.setattr(cb, 'save_clipboard', lambda: cb._failed_snapshot('synthetic timeout'))

    def inject(text, guard):
        return d.app._paste_preserving_clipboard(text, before_paste=guard, return_delivery_confirmation=True)

    result = clipboard_recovery.inject_commit(manager, words, lambda: True, None, inject_fn=inject)
    assert result.outcome == cb.DeliveryOutcome.TYPED_NOT_VERIFIABLE
    outcome = clipboard_recovery.failed_commit(manager, words, 'editor.exe', 42)
    assert outcome.kind == 'dictate_commit_failed'
    assert manager._dictate_pending_buffer == '' and manager._dictate_target_hwnd is None
    assert manager._clipboard_choice is None
    assert session_feedback.outcome_chip(outcome.kind, outcome.detail) is None
    d.app._show_outcome_chip.assert_called_once_with(paste.TYPED_RECOVERY_WARNING, 'warning')
    entry, = d.history.recent()
    assert (entry['display_text'], entry['status']) == (words, 'recovered')
    d.typed.assert_called_once_with(words)
    assert not d.target.pasted and d.fake.empties == 0


def test_explicit_audio_retry_does_not_repeat_or_warn_twice_after_typed_fallback(delivery, monkeypatch):
    from samsara import decode_recovery
    from samsara.runtime import thread_registry

    d = delivery
    words = 'A synthetic take decoded by Try again.'
    slot = SimpleNamespace(ranges=[], history_entry_id=None)
    d.app._filter_dictation_language = lambda *_: True
    monkeypatch.setattr(cb, 'save_clipboard', lambda: cb._failed_snapshot('synthetic timeout'))
    monkeypatch.setattr(dictation_retry, 'claim', lambda *_args, **_kwargs: slot)
    monkeypatch.setattr(dictation_retry, 'clear_note', Mock())
    monkeypatch.setattr(dictation_retry, 'decode_slot', lambda *_: SimpleNamespace(
        segments=[SimpleNamespace(text=words)], info=None, missed=[]))
    monkeypatch.setattr(thread_registry, 'spawn', lambda _name, run, **_kwargs: run())
    monkeypatch.setattr(decode_recovery, 'retain', Mock())

    assert dictation_retry.request(d.app)
    decode_recovery.retain.assert_not_called()
    d.typed.assert_called_once_with(words)
    d.app._show_outcome_chip.assert_called_once_with(paste.TYPED_RECOVERY_WARNING, 'warning')
    entry, = d.history.recent()
    assert (entry['display_text'], entry['status']) == (words, 'recovered')
    assert not d.target.pasted and d.fake.empties == 0


def test_slow_history_copy_owner_preserves_copy_and_next_hold(delivery, monkeypatch):
    d = delivery
    history_copy = 'A synthetic History copy.\r\nAnother sentence.\x00'.encode('utf-16-le')
    d.fake.formats = {cb.CF_UNICODETEXT: history_copy}
    d.app._session_mode_manager = None
    d.fake.owner = 42
    d.fake.no_data_formats.add(cb.CF_UNICODETEXT)
    timed_out = Mock(return_value=0)
    token = d.fake.seq
    monkeypatch.setattr(cb._user32, 'SendMessageTimeoutW', timed_out)
    assert not _batch_hold(d)
    timed_out.assert_called()
    d.typed.assert_not_called()
    assert not d.target.pasted and not d.fake.empties and d.fake.seq == token
    assert d.fake.formats == {cb.CF_UNICODETEXT: history_copy}
    d.app._log_history.assert_called_once()
    assert d.history.recent(1)[0]['display_text'] == d.app._log_history.call_args.kwargs['display_text']
    assert d.app._show_outcome_chip.call_args.args[1] == 'error'
