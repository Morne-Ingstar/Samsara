"""1555: dictation was refused because Samsara was slow to answer for its own copied text."""
import os
import threading
from types import SimpleNamespace

import pytest

from samsara import clipboard as cb
from samsara import clipboard_snapshot as snapshot


def api(owner=77, pid=None, thread=1):
    def owner_thread(_owner, out):
        out._obj.value = os.getpid() if pid is None else pid
        return thread
    return SimpleNamespace(GetClipboardOwner=lambda: owner, GetWindowThreadProcessId=owner_thread,
                           IsHungAppWindow=lambda _owner: False)


@pytest.fixture
def budgets(monkeypatch):
    seen = []
    monkeypatch.setattr(cb.sys, "platform", "win32")
    monkeypatch.setattr(cb.clipboard_preflight_worker, "capture",
                        lambda _cb, deadline: seen.append(deadline - 100.0) or cb.ClipboardSnapshot())
    monkeypatch.setattr(cb.time, "monotonic", lambda: 100.0)
    return seen


def test_our_own_copy_gets_time_to_answer(monkeypatch, budgets):
    monkeypatch.setattr(cb, "_user32", api())
    cb.preflight_clipboard()
    assert budgets == [snapshot.OWN_COPY_TIMEOUT_S]


@pytest.mark.parametrize("windows", [
    api(owner=0), api(pid=os.getpid() + 1), api(thread=threading.get_native_id()),
    SimpleNamespace(GetClipboardOwner=lambda: 77),
], ids=["nobody", "another-program", "the-owning-thread-itself", "no-api"])
def test_everyone_else_keeps_the_short_limit(monkeypatch, budgets, windows):
    monkeypatch.setattr(cb, "_user32", windows)
    cb.preflight_clipboard()
    assert budgets == [snapshot.PREFLIGHT_TIMEOUT_S]


@pytest.mark.parametrize("budget, ping", [
    (snapshot.PREFLIGHT_TIMEOUT_S, snapshot.PREFLIGHT_PING_MS),
    (snapshot.RICH_TEXT_PREFLIGHT_TIMEOUT_S, snapshot.RICH_TEXT_PING_MS),
    (snapshot.OWN_COPY_TIMEOUT_S, snapshot.OWN_COPY_PING_MS),
])
def test_ping_follows_the_budget_and_fits_inside_it(monkeypatch, budget, ping):
    pings = []
    monkeypatch.setattr(cb, "_user32", api())
    monkeypatch.setattr(cb, "get_clipboard_sequence_number", lambda: 5)
    monkeypatch.setattr(cb.time, "monotonic", lambda: 100.0)
    monkeypatch.setattr(snapshot, "_owner_process", lambda *_: "samsara.exe")
    monkeypatch.setattr(snapshot, "owner_answers_ping",
                        lambda _cb, _owner, ms, **_: pings.append(ms))
    result = snapshot.read_preflight(cb, 100.0 + budget)
    assert result.kind is snapshot.UnsaveableKind.HUNG_OWNER
    assert pings == [ping] and ping / 1000 < budget
