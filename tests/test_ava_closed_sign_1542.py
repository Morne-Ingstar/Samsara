"""The whole-utterance allowlist and Cockpit wire contract, with no live I/O."""
from json import dumps

import pytest
import requests

from plugins.commands import ask_ollama as ava
from samsara import ava_quick_requests as quick, execution_policy
from tests.test_ava_one_answer_536 import harness as queue_harness
from tests.test_ava_tickets_t10 import harness


def shop_document(state="open", finishing=0):
    return dict(schema="cockpit.shop.v1", state=state, since="2026-12-28T12:00:00Z",
                finishing=finishing, other_pause=False)


CLOSED = "Closed. Nothing new starts until you open."
UNREACHABLE = "I couldn't reach the sign, so nothing has changed."


@pytest.fixture
def app(harness):
    harness.app.config["ava"]["provider_policy"] = "off"
    return harness


@pytest.fixture
def fake_shop(monkeypatch):
    """Script a fake HTTP server at the Session boundary, without a socket."""
    calls = []

    def serve(*replies):
        pending = iter(replies)

        def request(session, method, url, *, json, timeout, allow_redirects):
            assert url == "http://127.0.0.1:8790/api/shop"
            assert timeout == (1, 2) and allow_redirects is False
            assert session.trust_env is False
            calls.append((method, json))
            reply = next(pending)
            if callable(reply):
                reply = reply()
            if isinstance(reply, requests.RequestException):
                raise reply
            status, document = reply if isinstance(reply, tuple) else (200, reply)
            response = requests.Response()
            response.status_code = status
            response._content = document if isinstance(document, bytes) else dumps(document).encode()
            response._content_consumed = True
            return response

        monkeypatch.setattr(requests.Session, "request", request)
        return calls

    return serve


def consume(app, words):
    assert quick.consume(app.app, words, execution_policy.capture_generation(app.app),
                         lambda: app.completed.append("done"))


def reply_text(app):
    assert app.calls == []
    return [text for text, _ in app.speech]


@pytest.mark.parametrize("words,action", [
    ("Put the closed sign up", "close"),
    ("Close up shop", "close"),
    ("We're closed", "close"),
    ("Stop all work", "close"),
    ("Take the closed sign down", "open"),
    ("Put the open sign up", "open"),
    ("Open shop", "open"),
    ("We're open", "open"),
    ("we're open again", "open"),
    ("Please, put the closed sign up for today.", "close"),
    ("Close up shop rest of the day", "close"),
    ("Open shop for the day, please", "open"),
    ("We’re open again, please!", "open"),
])
def test_approved_whole_sentences(app, fake_shop, words, action):
    before, after, reply = ("open", "closed", CLOSED) if action == "close" else (
        "closed", "open", "We're open.")
    calls = fake_shop(shop_document(before), shop_document(after))
    consume(app, words)
    assert calls == [] and app.speech == []
    app.drain()
    assert calls == [("GET", None), ("POST", {"action": action})]
    assert reply_text(app) == [reply] and app.completed == ["done"]


@pytest.mark.parametrize("words", [
    "The shop's closed on Sunday.", "Did you close the door?", "Open the settings menu.",
    "We open early tomorrow.", "Is the grocery store closed?", "Close that window on the screen.",
    "Open the project folder.", "The file didn't close properly.", "Open up the terminal.",
    "Why is the store closed today?", "We're closed on Mondays.", "Don't put the closed sign up.",
    "Should I put the closed sign up?", "Pause everything", "Lock it down", "Go to sleep mode",
    "Wake up", "Open up", "Back to normal", "Open the doors", "Resume work",
    "Wrap it up for today", "That's it for working", "Close Chrome", "Open Notepad", "Go to sleep",
    "We're closed?", "Open shop and close Chrome", "Close. Up shop.", "She said we're closed",
])
def test_unapproved_sentences_are_not_claimed(app, fake_shop, words):
    calls = fake_shop()
    assert quick.consume(app.app, words, 0, lambda: None) is False
    assert app.workers == [] and calls == []


@pytest.mark.parametrize("state,reply", [
    ("closed", "Yes, we're closed."), ("open", "No, we're open."),
])
def test_status_is_read_only(app, fake_shop, state, reply):
    calls = fake_shop(shop_document(state))
    consume(app, "Are we closed?")
    app.drain()
    assert calls == [("GET", None)] and reply_text(app) == [reply]


@pytest.mark.parametrize("state,words", [("closed", "Close up shop"), ("open", "Open shop")])
def test_repeat_reports_already_state_without_a_write(app, fake_shop, state, words):
    calls = fake_shop(shop_document(state, finishing=2))
    consume(app, words)
    app.drain()
    assert calls == [("GET", None)]
    assert reply_text(app) == [f"We're already {state}."]


@pytest.mark.parametrize("count,tail", [
    (1, "One job is finishing safely."),
    (2, "Two jobs are finishing safely."),
    (3, "3 jobs are finishing safely."),
])
def test_worker_count_comes_from_confirmed_close(app, fake_shop, count, tail):
    fake_shop(shop_document(), shop_document("closed", finishing=count))
    # The real Ava entry point handles this before checking the model policy.
    app.ask("Put the closed sign up")
    app.drain()
    assert reply_text(app) == [f"{CLOSED} {tail}"]


@pytest.mark.parametrize("reply", [
    requests.ConnectionError(), requests.ReadTimeout(), (404, {}), (302, {}), b"not JSON", {},
    dict(shop_document(), schema="wrong"), dict(shop_document(), state="unknown"),
    dict(shop_document(), finishing=True), dict(shop_document(), finishing=-1),
])
def test_missing_slow_or_malformed_cockpit_prevents_write(app, fake_shop, reply):
    calls = fake_shop(reply)
    consume(app, "Close up shop")
    app.drain()
    assert calls == [("GET", None)] and reply_text(app) == [UNREACHABLE]
    assert app.app._ava_turn_outcome[1] == "warning"


@pytest.mark.parametrize("recovered,reply", [
    (shop_document("closed"), "Yes, we're closed."),
    (shop_document("open"), "No, we're open."),
    (requests.ReadTimeout(), UNREACHABLE),
])
def test_lost_post_answer_reads_once_without_repeating_write(app, fake_shop, recovered, reply):
    calls = fake_shop(shop_document(), requests.ReadTimeout(), recovered)
    consume(app, "Close up shop")
    app.drain()
    assert calls == [("GET", None), ("POST", {"action": "close"}), ("GET", None)]
    assert reply_text(app) == [reply]


@pytest.mark.parametrize("response,reply", [
    ({"schema": "cockpit.shop.v1", "state": "closed"}, UNREACHABLE),
    (shop_document("open"), "No, we're open."),
])
def test_close_acknowledgement_requires_valid_closed_state(app, fake_shop, response, reply):
    calls = fake_shop(shop_document(), response)
    consume(app, "Close up shop")
    app.drain()
    assert calls == [("GET", None), ("POST", {"action": "close"})]
    assert reply_text(app) == [reply]


def test_ava_cancel_before_worker_sends_nothing(app, fake_shop):
    calls = fake_shop()
    consume(app, "Close up shop")
    ava.handle_ava_cancel(app.app)
    cancellation_feedback = reply_text(app)
    app.drain()
    assert calls == [] and reply_text(app) == cancellation_feedback
    assert app.completed == ["done"]


def test_ava_cancel_during_preflight_prevents_post(app, fake_shop):
    cancellation_feedback = []

    def cancel_during_get():
        ava.handle_ava_cancel(app.app)
        cancellation_feedback.extend(reply_text(app))
        return shop_document()

    calls = fake_shop(cancel_during_get)
    consume(app, "Close up shop")
    app.drain()
    assert calls == [("GET", None)] and reply_text(app) == cancellation_feedback
    assert app.completed == ["done"]
