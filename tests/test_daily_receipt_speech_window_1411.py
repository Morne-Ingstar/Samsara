"""Replay the Daily order with a T10 reply that outlasts the 1252 guard."""
from types import SimpleNamespace

from tools.build_receipts import common, daily


def test_1252_finishes_before_long_t10_reply(monkeypatch, tmp_path):
    identity = dict(commit='a' * 40, build_ts='2026-12-04T06:16:57-08:00')
    harness = daily.DailyHarness(tmp_path, tmp_path, tmp_path / 'report', identity, None, None, None,
                                 root=tmp_path)
    monkeypatch.setattr(harness, 'launch', lambda: None)
    for name in ('pace', 'game', 'timing', 'reread'):
        monkeypatch.setattr(harness, name, lambda: dict(verified=True))

    now = 0.0

    def sleep(seconds):
        nonlocal now
        now += seconds

    clock = SimpleNamespace(monotonic=lambda: now, sleep=sleep)
    monkeypatch.setattr(common, 'time', clock)
    monkeypatch.setattr(daily, 'time', clock)

    def mic():
        sleep(31)  # Approximate the time from T10 speech onset to the old 1252 guard.
        return dict(verified=True)

    monkeypatch.setattr(harness, 'mic', mic)
    speech_ends = 0.0
    recording = False
    operations = []

    def call(operation, *, timeout=None):
        nonlocal speech_ends, recording
        operations.append(operation)
        if operation == 'ticket_lookup':
            return dict(lookup_success=True, has_id=True, has_checkpoint=True)
        if operation == 'ticket':
            # The saved run still had active TTS over 41 seconds after onset.
            speech_ends = now + 41.4
            return dict(dispatch_state='queued', ticket_answer=True, ticket_success=True)
        if operation == 'wait_for_speech_clear':
            remaining = max(0.0, speech_ends - now)
            sleep(min(remaining, 10))
            return dict(speech_clear=remaining < 10)
        if operation == 'mouse_down':
            recording = True
            return dict(recording=True)
        if operation == 'mouse_state':
            return dict(recording=recording, stopping=False)
        if operation == 'mouse_up':
            recording = False
            return dict(release_dispatched=True)
        if operation == 'silence_state':
            assert not recording
            return dict(notice_visible=True, notice_title_correct=True)
        assert operation in {'help', 'desktop_state'}
        return dict(verified=True)

    harness.channel = SimpleNamespace(call=call)
    harness.run()

    rows = {row['ticket']: row for row in harness.rows}
    assert rows['1252']['result'] == 'PASS'
    assert rows['1252']['observations'] == dict(capture_started=True, capture_stopped=True,
                                                notice_visible=True, notice_title_correct=True,
                                                build_newer_than_landing=True)
    assert rows['T10']['result'] == 'PASS'
    assert operations.index('wait_for_speech_clear') < operations.index('mouse_down')
    assert operations.index('mouse_up') < operations.index('silence_state') < operations.index('ticket_lookup')
