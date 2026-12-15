"""Delayed Win32 clipboard rendering through ordinary Hold and buffered delivery."""

import logging
from types import SimpleNamespace as NS

import pytest

from samsara import clipboard as cb, clipboard_preflight_worker as worker, execution_policy
from samsara import paste, recent_privacy
from samsara.delivery_text import SessionTextDelivery
from samsara.runtime import thread_registry
from tests.test_clipboard_audit6 import _utf16, fake, target  # noqa: F401
from tests.test_hold_only_clipboard_fence_1304i import delivery  # noqa: F401


WORDS = 'Synthetic clipboard timeout proof. ' * 6 + 'Proof ended.'


@pytest.fixture
def rich_clipboard(delivery, monkeypatch):
    d = delivery
    d.app.history_db = d.history
    monkeypatch.setattr(recent_privacy, 'focused_target', lambda: recent_privacy.TargetPrivacy(''))
    monkeypatch.setattr(execution_policy, 'listen_for_confirmation',
                        lambda app, question: app._show_outcome_chip(question, 'pending'))
    now = [0.0]
    monkeypatch.setattr(cb, 'time', NS(
        monotonic=lambda: now[0], perf_counter=lambda: now[0],
        sleep=lambda seconds: now.__setitem__(0, now[0] + seconds)))
    d.fake.owner = 42
    html = d.fake.RegisterClipboardFormatW('HTML Format')
    rtf = d.fake.RegisterClipboardFormatW('Rich Text Format')
    original = {cb.CF_UNICODETEXT: _utf16('Synthetic clipboard text'),
                html: b'<b>synthetic</b>\0', rtf: b'{\\rtf1\\b synthetic}\0'}
    d.fake.formats = dict(original)
    render = NS(delay=0, calls=[], deadline=float('inf'))
    native_get = d.fake.GetClipboardData

    def get_data(fmt):
        render.calls.append(fmt)
        if fmt == rtf and d.fake.owner == 42:
            cb.time.sleep(render.delay)
            if render.delay and now[0] < render.deadline:
                d.fake.seq += 1  # Delayed materialization can advance the sequence.
        return native_get(fmt)

    monkeypatch.setattr(cb._user32, 'GetClipboardData', get_data)
    # Run the isolated reader against the fake and model the parent's deadline.
    def capture(module, deadline):
        render.deadline = deadline
        try:
            saved = worker.read_snapshot(module, deadline)
        finally:
            render.deadline = float('inf')
        if now[0] >= deadline:
            now[0] = deadline
            return cb.Unsaveable(cb.UnsaveableKind.HUNG_OWNER)
        return saved

    monkeypatch.setattr(worker, 'capture', capture)
    # The legacy reader also has a parent-side wait that can expire first.
    pending = []

    def wait(seconds):
        deadline = now[0] + seconds
        pending.pop()()
        if now[0] >= deadline:
            now[0] = deadline
            return False
        return True

    monkeypatch.setattr(cb, 'threading', NS(Event=lambda: NS(wait=wait, set=lambda: None)))
    monkeypatch.setattr(thread_registry, 'spawn', lambda _name, fn, **_: pending.append(fn))
    return d, original, render


def deliver(d, route):
    if route == 'hold':
        d.app._session_mode_manager = None
        return paste.paste_ordinary_hold(d.app, WORDS, target_hwnd=42)
    return bool(SessionTextDelivery(d.app).inject_prepared(WORDS, lambda: True))


@pytest.mark.parametrize('route', ['hold', 'buffered'])
@pytest.mark.parametrize('case', ['fast', 'slow', 'hung', 'copy', 'timeout', 'slow-ping', 'no-ping'])
def test_slow_rich_clipboard(rich_clipboard, monkeypatch, caplog, route, case):
    d, original, render = rich_clipboard
    render.delay = {'slow': 0.8, 'copy': 0.8, 'timeout': 2.0, 'slow-ping': 0.76}.get(case, 0)
    if case == 'hung':
        monkeypatch.setattr(cb._user32, 'IsHungAppWindow', lambda _: True)
        monkeypatch.setattr(cb._user32, 'SendMessageTimeoutW', lambda *_: 0)
    if case in {'slow-ping', 'no-ping'}:
        reply_after = 0.3 if case == 'slow-ping' else 5

        def ping(_owner, _msg, _wparam, _lparam, _flags, timeout_ms, _result):
            cb.time.sleep(min(reply_after, timeout_ms / 1000))
            return reply_after <= timeout_ms / 1000

        monkeypatch.setattr(cb._user32, 'SendMessageTimeoutW', ping)
    if case == 'copy':
        d.target.after_paste.append(lambda: d.fake.user_copies_text('Synthetic later copy'))

    def type_text(value, **_):
        # Represent the paced sender without real keyboard input or wall sleeps.
        cb.time.sleep(0.015 * len(value))
        return cb.TypedDispatch(2 * len(value), 2 * len(value))

    d.typed.side_effect = type_text
    with caplog.at_level(logging.INFO, logger='Samsara'):
        sent = deliver(d, route)
    exact = all(d.fake.formats.get(fmt) == raw for fmt, raw in original.items())
    print(f'{route}/{case} elapsed_ms={cb.time.monotonic() * 1000:.0f} '
          f'ctrl_v={len(d.target.pasted)} typed={d.typed.call_count} '
          f'reads={len(render.calls)} exact={exact}')
    d.typed.assert_not_called()
    assert 'route=typed_fallback' not in caplog.text
    if case in {'hung', 'timeout', 'no-ping'}:
        assert not sent and not d.fake.empties and not d.target.pasted
        assert len(render.calls) == (3 if case == 'timeout' else 0)
        assert d.history.recent(1)[0]['display_text'] == WORDS
        assert execution_policy.pending_operation().prompt == paste.CLIPBOARD_REPLACEMENT_QUESTION
    else:
        assert sent and d.target.pasted == [WORDS]
    if case == 'copy':
        assert d.fake.formats == {cb.CF_UNICODETEXT: _utf16('Synthetic later copy')}
    else:
        assert exact
    assert not d.fake.is_open and not d.fake.allocated


@pytest.mark.parametrize('reply', ['yes', 'no', 'new-copy', 'new-focus'])
def test_unrestorable_format_requires_current_explicit_consent(rich_clipboard, monkeypatch, reply):
    d, original, render = rich_clipboard
    rtf = d.fake.registered['Rich Text Format']
    d.fake.no_data_formats.add(rtf)
    assert not deliver(d, 'hold')
    assert d.fake.formats == original and not d.target.pasted
    initial_reads = list(render.calls)
    if reply == 'new-copy':
        d.fake.user_copies_text('Synthetic later copy')
    elif reply == 'new-focus':
        monkeypatch.setattr(cb, '_paste_target', lambda: (43, 43, None))
    expected = dict(d.fake.formats)
    result = execution_policy.answer_pending(d.app, 'no' if reply == 'no' else 'yes')
    assert execution_policy.answer_pending(d.app, 'yes') is None
    if reply == 'yes':
        assert result == 'approved'
        assert d.target.pasted == [WORDS] and d.fake.empties == 1
    else:
        if reply == 'no':
            assert result == 'rejected'
        else:
            assert result.startswith('refused:')
        assert not d.target.pasted and not d.fake.empties and d.fake.formats == expected
    assert render.calls == initial_reads
    d.typed.assert_not_called()


def test_restore_allocation_failure_preserves_clipboard_and_offers_choice(rich_clipboard):
    d, original, _ = rich_clipboard
    d.fake.alloc_fail_on = 2
    assert not deliver(d, 'hold')
    assert execution_policy.pending_operation().prompt == paste.CLIPBOARD_REPLACEMENT_QUESTION
    assert d.fake.formats == original and not d.target.pasted
    assert not d.fake.empties and not d.fake.allocated
    d.typed.assert_not_called()


def test_copy_between_snapshot_and_staging_wins(rich_clipboard, monkeypatch):
    d, _, render = rich_clipboard
    render.delay = 0.8
    capture = worker.capture

    def capture_then_copy(*args):
        saved = capture(*args)
        d.fake.user_copies_text('Synthetic later copy')
        return saved

    monkeypatch.setattr(worker, 'capture', capture_then_copy)
    assert not deliver(d, 'buffered')
    assert d.fake.text() == 'Synthetic later copy'
    assert not d.target.pasted and not d.fake.empties
    assert execution_policy.pending_operation() is None
    d.typed.assert_not_called()


def test_focus_change_during_snapshot_refuses_before_staging(rich_clipboard, monkeypatch):
    d, original, _ = rich_clipboard
    capture = worker.capture

    def capture_then_move_focus(*args):
        saved = capture(*args)
        monkeypatch.setattr(cb, '_paste_target', lambda: (42, 42, 43))
        return saved

    monkeypatch.setattr(cb, '_paste_target', lambda: (42, 42, 42))
    monkeypatch.setattr(worker, 'capture', capture_then_move_focus)
    assert not deliver(d, 'buffered')
    assert d.fake.formats == original
    assert not d.target.pasted and not d.fake.empties
    assert execution_policy.pending_operation() is None
    d.typed.assert_not_called()
