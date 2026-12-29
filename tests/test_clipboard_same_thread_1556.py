"""1556: Hold delivery runs on the Qt thread. After a copy inside Samsara it owned the clipboard and waited for itself."""
import io
import os
import threading
import time
from types import SimpleNamespace

import pytest

from samsara import clipboard as cb
from samsara import clipboard_preflight_worker as worker
from samsara import clipboard_snapshot as snapshot

_real_capture = worker.capture  # conftest replaces it for every test


def api(owner=77, pid=None, thread=None):
    def owner_thread(_owner, out):
        out._obj.value = os.getpid() if pid is None else pid
        return threading.get_native_id() if thread is None else thread
    return SimpleNamespace(GetClipboardOwner=lambda: owner, GetWindowThreadProcessId=owner_thread)


@pytest.mark.parametrize("windows, itself, other", [
    (api(), True, False),
    (api(thread=1), False, True),
    (api(pid=os.getpid() + 1), False, False),
    (api(owner=0), False, False),
    (SimpleNamespace(), False, False),
], ids=["this-thread", "another-thread", "another-program", "nobody", "no-api"])
def test_who_has_to_answer(monkeypatch, windows, itself, other):
    monkeypatch.setattr(cb, "_user32", windows)
    assert (snapshot.waiting_on_itself(cb), snapshot.own_copy(cb)) == (itself, other)


class Helper:
    """A helper that replies only after `needed` answers from the waiting thread."""

    def __init__(self, needed):
        self.needed, self.answers, self.killed = needed, 0, False
        self.released = threading.Event()
        self.stdout = io.BytesIO()

    def poll(self):
        return 0 if self.released.is_set() or self.killed else None

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True
        self.released.set()

    def answer(self, _cb):
        self.answers += 1
        if self.answers >= self.needed:
            self.released.set()


def run(monkeypatch, helper, *, itself, budget=0.5):
    saved = cb.ClipboardSnapshot()

    def reply(_cb, _pipe, ready, _large):
        ready()
        helper.released.wait(5)
        return saved
    monkeypatch.setattr(worker, "_window_station", lambda: "private")
    monkeypatch.setattr(worker, "_worker_command", lambda: ["helper"])
    monkeypatch.setattr(worker.subprocess, "Popen", lambda *_a, **_k: helper)
    monkeypatch.setattr(worker, "_read_result", reply)
    monkeypatch.setattr(snapshot, "waiting_on_itself", lambda _cb: itself)
    monkeypatch.setattr(snapshot, "answer_sent_messages", helper.answer)
    started = time.monotonic()
    result = _real_capture(cb, started + budget)
    return result, result is saved, time.monotonic() - started


def test_the_waiting_thread_answers_its_own_helper(monkeypatch):
    helper = Helper(needed=3)
    _, saved, _ = run(monkeypatch, helper, itself=True)
    assert saved and helper.answers >= 3


def test_a_helper_that_never_finishes_still_times_out(monkeypatch):
    helper = Helper(needed=10**9)
    result, saved, took = run(monkeypatch, helper, itself=True, budget=0.2)
    assert not saved and result.kind is snapshot.UnsaveableKind.TIMEOUT
    assert helper.killed and took < 2


def test_no_messages_are_run_for_any_other_owner(monkeypatch):
    helper = Helper(needed=1)
    result, saved, _ = run(monkeypatch, helper, itself=False, budget=0.2)
    assert not saved and result.kind is snapshot.UnsaveableKind.TIMEOUT
    assert helper.answers == 0


def test_only_sent_messages_are_asked_for(monkeypatch):
    """No PM_REMOVE and no key, mouse, timer or posted-message bit: queued work must not run mid-delivery."""
    calls = []
    monkeypatch.setattr(cb, "_user32", SimpleNamespace(PeekMessageW=lambda *args: calls.append(args[1:])))
    snapshot.answer_sent_messages(cb)
    qs_sendmessage = 0x0040
    assert calls == [(None, 0, 0, qs_sendmessage << 16)]
