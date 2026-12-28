"""Fenced delivery on a synthetic clipboard that adds formats on close."""

from io import BytesIO
import subprocess

import pytest

from samsara import clipboard as cb, clipboard_preflight_worker as worker
from tests.test_clipboard_audit6 import _utf16, fake, target  # noqa: F401
from tests.test_clipboard_preflight_1304b import preflight_process  # noqa: F401


WORDS = 'synthetic delivery'


@pytest.fixture
def close_update(fake, monkeypatch):
    original = {cb.CF_UNICODETEXT: _utf16('synthetic original')}
    fake.formats = dict(original)
    actions = []
    conversions = {cb.CF_TEXT: b'ansi\0', cb.CF_OEMTEXT: b'oem\0', cb.CF_LOCALE: b'\x09\x04\0\0'}

    def close():
        result = fake.CloseClipboard()
        if fake.empties == 1 and fake.text() == WORDS and cb.CF_TEXT not in fake.formats:
            fake.formats.update(conversions)
            fake.seq += len(conversions)
            for action in actions:
                action()
        return result

    monkeypatch.setattr(cb._user32, 'CloseClipboard', close)
    return original, actions


def deliver(**kwargs):
    return cb.paste_with_preservation(WORDS, paste_delay=0, restore_delay=0,
                                      clipboard_fence=True, **kwargs)


def test_windows_text_conversions_are_our_update(fake, target, close_update):
    original, _ = close_update
    assert deliver() is True
    assert target.pasted == [WORDS]
    assert fake.empties == 2 and not fake.allocated
    assert {fmt: fake.formats.get(fmt) for fmt in original} == original


@pytest.mark.parametrize('refusal', ['target', 'not_sent', 'dispatch_error'])
def test_after_staging_an_abandoned_paste_restores_original(fake, target, close_update,
                                                           monkeypatch, refusal):
    original, _ = close_update
    guard = {'before_stage': lambda: True}
    if refusal == 'target':
        guard['before_paste'] = lambda: False
    elif refusal == 'not_sent':
        monkeypatch.setattr(cb, 'message_paste_to_focused_control', lambda: cb.DeliveryOutcome.NOT_SENT)
    else:
        def fail_dispatch():
            raise OSError('synthetic dispatch failure')

        monkeypatch.setattr(cb, 'message_paste_to_focused_control', fail_dispatch)
    assert deliver(**guard) is False
    assert target.pasted == [] and fake.empties == 2 and not fake.allocated
    assert fake.formats[cb.CF_UNICODETEXT] == original[cb.CF_UNICODETEXT]


@pytest.mark.parametrize('clipboard_change', ['same-text-new-owner', 'different-text-same-owner', 'extra-format'])
def test_a_copy_in_the_close_gap_wins(fake, target, close_update, clipboard_change):
    _, actions = close_update
    newer = {}

    def new_copy():
        if clipboard_change == 'same-text-new-owner':
            fake.user_copies_text(WORDS)
        elif clipboard_change == 'different-text-same-owner':
            fake.formats[cb.CF_UNICODETEXT] = _utf16('different copy')
            fake.seq += 1
        else:
            fake.formats[fake.RegisterClipboardFormatW('HTML Format')] = b'<b>new</b>'
            fake.seq += 1
        newer.update(fake.formats)

    actions.append(new_copy)
    assert deliver() == cb.Unsaveable(cb.UnsaveableKind.CHANGED)
    assert target.pasted == [] and fake.empties == 1 and not fake.allocated
    assert fake.formats == newer


def test_partial_publication_restores_original(fake, target, close_update):
    original, _ = close_update
    marker = fake.RegisterClipboardFormatW(cb._FENCED_PRIVATE_CLIPBOARD_FORMATS[1])
    fake.set_fail_once_fmts.add(marker)
    assert deliver() is False
    assert target.pasted == [] and fake.empties == 2 and not fake.allocated
    assert fake.formats[cb.CF_UNICODETEXT] == original[cb.CF_UNICODETEXT]


def test_preflight_budget_starts_at_ready_after_slow_startup(fake, preflight_process):
    original = {cb.CF_UNICODETEXT: _utf16('synthetic original')}
    fake.formats = original
    saved = worker.read_snapshot(cb, 0.5)
    fake.open_attempts = 0
    response = BytesIO()
    worker._write_result(response, saved)

    class ColdPipe(BytesIO):
        def read(self, size=-1):
            if not self.tell():
                cb.time.sleep(0.65)
            return super().read(size)

    preflight_process.stdout = ColdPipe(b'RDY!' + response.getvalue())
    preflight_process.communicate.side_effect = subprocess.TimeoutExpired('synthetic helper', 0.5)
    assert cb.preflight_clipboard() == original
    assert preflight_process.wait.call_args.kwargs['timeout'] == pytest.approx(0.5)
    preflight_process.kill.assert_not_called()

def test_multiformat_copy_above_old_cap_is_restored(fake, target):
    first = fake.RegisterClipboardFormatW('Synthetic first format')
    second = fake.RegisterClipboardFormatW('Synthetic second format')
    original = {first: b'x' * (3 * 1024 * 1024), second: b'y' * (2 * 1024 * 1024)}
    fake.formats = dict(original)
    assert deliver() is True
    assert target.pasted == [WORDS]
    assert all(fake.formats[fmt] == raw for fmt, raw in original.items())


def test_new_owner_after_readiness_wins_even_with_the_same_sequence(fake, target, close_update,
                                                                   monkeypatch):
    monkeypatch.setattr(cb, 'wait_for_clipboard_ready', lambda *_: 'ready')

    copied = []

    def copy_after_readiness():
        copied.append(True)
        sequence = fake.seq
        fake.user_copies_text('newer copy')
        fake.seq = sequence
        return True

    assert deliver(before_stage=lambda: True, before_paste=copy_after_readiness) == cb.Unsaveable(
        cb.UnsaveableKind.CHANGED)
    assert copied == [True]
    assert target.pasted == [] and fake.empties == 1 and fake.text() == 'newer copy'
