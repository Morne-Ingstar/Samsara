"""Clipboard timeout classification and read-only preflight receipts."""

from io import BytesIO

import pytest

from samsara import clipboard as cb, clipboard_preflight_worker as worker, clipboard_snapshot
from tests.test_clipboard_audit6 import _utf16, fake, target  # noqa: F401
from tests.test_clipboard_preflight_1304b import _deliver, preflight_process  # noqa: F401


@pytest.mark.parametrize(('frame', 'elapsed', 'expected'), [
    (b'', worker._STARTUP_TIMEOUT_S, cb.UnsaveableKind.STARTUP_TIMEOUT),
    (worker._READY, worker._STARTUP_TIMEOUT_S, cb.UnsaveableKind.STARTUP_TIMEOUT),
    (worker._READY, clipboard_snapshot.PREFLIGHT_TIMEOUT_S, cb.UnsaveableKind.TIMEOUT),
])
def test_parent_timeout_never_publishes(fake, target, preflight_process, caplog,
                                        frame, elapsed, expected):
    original = {cb.CF_UNICODETEXT: _utf16('Synthetic original')}
    fake.formats = dict(original)
    sequence = fake.seq
    preflight_process.poll.return_value = None

    class StalledPipe(BytesIO):
        def read(self, size=-1):
            if not frame or self.tell() or expected == cb.UnsaveableKind.STARTUP_TIMEOUT:
                cb.time.sleep(elapsed + .001)
            return super().read(size)

    preflight_process.stdout = StalledPipe(frame)
    with caplog.at_level('INFO', logger='Samsara'):
        refused = _deliver()

    assert refused.kind == expected and refused.preflight_refusal
    assert not refused.owner_process
    assert f'unsaveable({expected.value})' in caplog.text
    assert preflight_process.kill.call_count == 1
    assert fake.open_attempts == fake.empties == 0 and not target.pasted
    assert fake.seq == sequence and fake.formats == original


def test_unresponsive_owner_carries_executable_across_worker_pipe(
        fake, target, preflight_process, monkeypatch, caplog):
    fake.owner = 42
    fake.formats = {cb.CF_UNICODETEXT: _utf16('Synthetic original')}
    monkeypatch.setattr(clipboard_snapshot, '_owner_process', lambda *_: 'synthetic-owner.exe')
    monkeypatch.setattr(cb._user32, 'SendMessageTimeoutW', lambda *_: 0)
    saved = worker.read_snapshot(cb, cb.time.monotonic() + clipboard_snapshot.PREFLIGHT_TIMEOUT_S)
    assert saved.kind == cb.UnsaveableKind.HUNG_OWNER
    output = BytesIO()
    worker._write_result(output, saved)
    preflight_process.stdout = BytesIO(worker._READY + output.getvalue())

    with caplog.at_level('INFO', logger='Samsara'):
        refused = _deliver()

    assert refused.kind == cb.UnsaveableKind.HUNG_OWNER and refused.preflight_refusal
    assert refused.owner_process == 'synthetic-owner.exe'
    assert 'unsaveable(hung_owner) owner_process=synthetic-owner.exe' in caplog.text
    assert 'Synthetic original' not in caplog.text
    assert fake.open_attempts == fake.empties == 0 and not target.pasted
