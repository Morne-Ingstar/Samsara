"""Ava's no-model requests, driven through the real handle_ask_ava and lane."""
import threading
from types import SimpleNamespace

import pytest

from plugins.commands import ask_ollama as ava, music
from samsara import ava_quick_requests as quick, ava_tickets, cockpit_client, execution_policy as policy
from samsara.command_registry import DispatchResult, DispatchState
from tests.test_ava_one_answer_536 import harness as queue_harness
from tests.test_ava_tickets_t10 import harness, server

LIBRARY = {"Chillax": {"uri": "spotify:playlist:abc", "type": "playlist"}}


def ticket(id, status, waiting_on="", updated="2026-12-01", title="Something"):
    return dict(id=id, status=status, waiting_on=waiting_on, updated=updated, title=title)


DOCUMENT = {"rev": 1, "tickets": [
    ticket("T1", "working"), ticket("T2", "reopened"), ticket("T3", "done", "Morne"),
    ticket("T4", "waiting", "Morne: look at it", "2026-12-02", "Older one"),
    ticket("T5", "waiting", "Owner / clinic", "2026-12-09", "Newest one"),
    ticket("T6", "waiting", "Claude, then Morne", "2026-12-20", "Not his yet")]}


@pytest.mark.parametrize("words,target", [
    ("Switch to the Chillax playlist.", "chillax"), ("switch to playlist chillax", "chillax"),
    ("switch to my chillax playlist", "chillax"), ("put on focus playlist", "focus"),
    ("please play the late night drive playlist", "late night drive"),
    ("could you play the chillax playlist please", "chillax"), ("ava switch to the chillax playlist", "chillax"),
    ("put the chillax playlist on", "chillax"), ("throw on the chillax playlist", "chillax"),
    ("play the chillax playlist on spotify", "chillax"), ("i want to hear the chillax playlist", "chillax"),
    ("change the playlist to chillax", "chillax"), ("switch playlists to chillax", "chillax"),
    ("switch over to the chillax playlist", "chillax"),
])
def test_playlist_requests(words, target):
    assert quick.parse_quick_intent(words) == {"action": "playlist", "target": target}


@pytest.mark.parametrize("words", [
    "How are my open tickets?", "ticket status", "what's waiting on me",
    "how is the work coming along on our current open tickets", "how many tickets are open",
    "how many open tickets do I have", "give me a ticket update", "what do my tickets look like",
    "how is... the work coming along on... our current open tickets?",
])
def test_ticket_requests(words):
    assert quick.parse_quick_intent(words) == {"action": "tickets_overview"}


@pytest.mark.parametrize("words", [
    "", "hello ava", "what is the meaning of life?", "play", "play a playlist", "play the next playlist",
    "how do I switch to a playlist", "switch to the tab with my playlist", "how do I close open tickets",
    "create a note about open tickets", "how is the work coming along on my essay", "resume ticket T7",
])
def test_everything_else_is_left_alone(words):
    assert quick.parse_quick_intent(words) is None


@pytest.fixture
def h(harness, monkeypatch):
    """The ticket harness fails the test on any provider or AI on/off check."""
    harness.app.config["ava"]["provider_policy"] = "off"
    harness.app.config["music_library"] = dict(LIBRARY)
    harness.runs, harness.result = [], DispatchResult(DispatchState.COMPLETED)

    def execute(command, app, **kwargs):
        harness.runs.append((command, kwargs["args"]["remainder"], kwargs["generation"]))
        return harness.result
    harness.app.command_executor = SimpleNamespace(execute_canonical=execute)
    return harness


def serve(monkeypatch, *args, **kwargs):
    context = server(monkeypatch, *args, **kwargs)
    requests = context.__enter__()
    monkeypatch.setattr(cockpit_client, "BASE_URL", f"http://127.0.0.1:{ava_tickets._PORT}")
    return context, requests


@pytest.mark.parametrize("words,command", [
    ("switch to the chillax playlist.", "play playlist"), ("switch to chillax", "play music")])
def test_playlist_runs_with_ava_off_and_off_the_calling_thread(h, words, command):
    h.ask(words)
    assert h.runs == [] and len(h.workers) == 1
    h.drain()
    assert [run[:2] for run in h.runs] == [(command, "chillax")]
    assert h.speech == [] and h.completed == ["done"] and h.calls == []


@pytest.mark.parametrize("words", ["switch to chrome", "put on hold", "play the next song", "switch to dark mode"])
def test_other_commands_are_not_stolen(h, words):
    assert quick.consume(h.app, words, 0, lambda: None) is False
    assert h.workers == [] and h.runs == []


# Carbon's adversarial list, checked at consume(): what matters is what Ava claims.
@pytest.mark.parametrize("words", [
    "Switching to a new window", "Can you play some music while I work?", "Where are we on ticket T15",
    "Show me ticket details", "Open the settings menu", "Turn up the volume", "Mute my microphone",
    "Check my email", "What time is it", "Cancel that", "Start recording", "Stop listening",
    "Play my favorites", "Switch audio device", "How do I fix this bug", "Tell me a joke",
    "Restart the app", "Clear dictation", "Scroll down", "Select all text", "Copy that",
    "Paste from clipboard", "Undo last action", "Redo changes",
    "play it again", "start a new playlist", "don't play the chillax playlist", "stop the chillax playlist",
    "delete the chillax playlist", "play the video about how to make a playlist", "put my headphones on",
    "change the volume to ten", "switch to the chillax playlist and close chrome",
    "why is the work coming along so slowly", "how many tickets are left for the concert",
])
def test_adversarial_sentences_are_not_claimed(h, words):
    assert quick.consume(h.app, words, 0, lambda: None) is False
    assert h.workers == [] and h.runs == []


def test_unknown_playlist_is_answered_once_by_the_real_music_handler(h):
    spoken = []
    h.app.audio_coordinator = SimpleNamespace(speak=lambda text, **kw: spoken.append(text))

    def execute(command, app, **kwargs):
        result = music.handle_playlist(app, kwargs["args"]["remainder"])
        return DispatchResult(result.state, command, command, result.detail)
    h.app.command_executor = SimpleNamespace(execute_canonical=execute)
    h.ask("switch to the late night workout playlist")
    h.drain()
    # 1535 pins the approved reply and one announcement.
    assert spoken == ["I don't have a playlist called Late Night Workout yet."]
    assert h.app._ava_turn_outcome[1] == "warning"


def test_spotify_failure_is_spoken(h):
    h.result = DispatchResult(DispatchState.FAILED, detail={"message": "timeout"})
    h.ask("switch to the chillax playlist")
    h.drain()
    # 1535 pins the approved Spotify failure reply.
    assert [text for text, _ in h.speech] == ["Spotify didn't start that one. You can ask me again."]


def test_ticket_overview_through_http_with_ava_off(h, monkeypatch):
    context, requests = serve(monkeypatch, DOCUMENT)
    try:
        h.ask("how are my open tickets")
        assert requests == []
        h.drain()
    finally:
        context.__exit__(None, None, None)
    assert [request[:2] for request in requests] == [("GET", "/api/tickets")]
    # 1535 pins the approved overview and separates other waiting tickets.
    assert [text for text, _ in h.speech] == [
        "2 tickets need you, Morne. Another 1 is waiting on something else, and 2 are moving. "
        "The latest one for you is T5, Newest one. If you want it, say hey Ava, resume ticket T5."]
    assert ava_tickets.request_id("resume ticket T5") == "T5"
    assert h.completed == ["done"] and h.calls == []


def test_ticket_overview_singular_counts():
    rows = [ticket("T1", "working"), ticket("T2", "waiting"),
            ticket("T3", "waiting", "Morne")]
    assert quick.summarize_tickets({"tickets": rows}) == (
        "1 ticket needs you, Morne. Another 1 is waiting on something else, and 1 is moving. "
        "The latest one for you is T3, Something. If you want it, say hey Ava, resume ticket T3.")


def test_ticket_overview_nothing_waiting_on_morne():
    rows = [ticket("T1", "working"), ticket("T2", "reopened"),
            ticket("T3", "waiting"), ticket("T4", "waiting", "Claude, then Morne")]
    assert quick.summarize_tickets({"tickets": rows}) == (
        "Nothing needs you right now, Morne. 2 are waiting on other things, and 2 are moving.")


COCKPIT_UNREACHABLE = "I can't see your tickets right now. Nothing's lost, I just can't reach Cockpit."


@pytest.mark.parametrize("body,status", [(DOCUMENT, 500), (b"not json", 200), ({"tickets": []}, 200), ({}, 200)])
def test_broken_cockpit_never_sounds_like_no_tickets(h, monkeypatch, body, status):
    context, _requests = serve(monkeypatch, body, status=status)
    try:
        h.ask("how are my open tickets")
        h.drain()
    finally:
        context.__exit__(None, None, None)
    # 1535 pins the approved reply for invalid Cockpit responses.
    assert [text for text, _ in h.speech] == [COCKPIT_UNREACHABLE]


def test_cockpit_not_running(h, monkeypatch):
    context, _requests = serve(monkeypatch, DOCUMENT)
    context.__exit__(None, None, None)
    h.ask("how are my open tickets")
    h.drain()
    # 1535 pins the same reply when Cockpit cannot be reached.
    assert [text for text, _ in h.speech] == [COCKPIT_UNREACHABLE]


def test_cancel_during_lookup_says_nothing(h, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def slow():
        entered.set()
        release.wait(3)
        return DOCUMENT
    monkeypatch.setattr(quick, "fetch_tickets", slow)
    h.ask("how are my open tickets")
    worker = threading.Thread(target=h.workers.pop(0))
    worker.start()
    assert entered.wait(1)
    policy.bump_generation(h.app, "synthetic cancellation")
    release.set()
    worker.join(2)
    assert not worker.is_alive() and h.speech == [] and h.completed == ["done"]


def test_cancel_before_playback_plays_nothing(h):
    h.ask("switch to the chillax playlist")
    policy.bump_generation(h.app, "synthetic cancellation")
    h.drain()
    assert h.runs == [] and h.completed == ["done"]
