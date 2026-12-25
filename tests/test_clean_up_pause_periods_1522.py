"""Explicit cleanup joins evidenced pauses while preserving real breaks."""

import pytest

from samsara.ava_edit import pause_cleanup, sanitize, selection


@pytest.fixture(params=("installed", "fallback"))
def inflections(request, monkeypatch):
    if request.param == "fallback":
        monkeypatch.setattr(pause_cleanup, "getAllInflections", None)
        monkeypatch.setattr(pause_cleanup, "getAllLemmas", None)
        pause_cleanup._lemmas.cache_clear()
        pause_cleanup._verb_forms.cache_clear()
        yield
        pause_cleanup._lemmas.cache_clear()
        pause_cleanup._verb_forms.cache_clear()
    else:
        yield


@pytest.mark.parametrize("source,expected", [
    pytest.param(
        "I have no idea what I just said to trigger that being said but Let's. Look into that as well",
        "I have no idea what I just said to trigger that being said but let's look into that as well",
        id="mid-line-let-us",
    ),
    pytest.param("Because. What sends ends with let's.",
                 "Because what sends ends with let's.", id="stranded-because"),
    pytest.param("And yes, we did add. A feature. . Called like speaking pace",
                 "And yes, we did add a feature called like speaking pace", id="added-feature"),
    pytest.param("talking about. . . The thing", "talking about the thing", id="three-dots"),
    pytest.param("draft... ... is basically worthless", "draft is basically worthless", id="two-ellipses"),
    pytest.param("I need to. ... Leave.", "I need to leave.", id="dot-and-ellipsis"),
    pytest.param("Although. We stayed late.", "Although we stayed late.", id="stranded-although"),
    pytest.param("If. You can come, call me.", "If you can come, call me.", id="stranded-if"),
    pytest.param("Let's. Call Maya.", "Let's call Maya.", id="leading-let-us"),
    pytest.param("We’ll decide, then Let’s. Look again.",
                 "We’ll decide, then let’s look again.", id="curly-let-us"),
    pytest.param("I don't. Know the answer.", "I don't know the answer.", id="negative-do"),
    pytest.param("I didn’t. Hear the signal.", "I didn’t hear the signal.", id="negative-did"),
    pytest.param("We can't. Leave yet.", "We can't leave yet.", id="negative-can"),
    pytest.param("I won't. Call back.", "I won't call back.", id="negative-will"),
    pytest.param("We shouldn't. Use that key.", "We shouldn't use that key.", id="negative-should"),
    pytest.param("I couldn't. Find the door.", "I couldn't find the door.", id="negative-could"),
    pytest.param("I wouldn't. Ask again.", "I wouldn't ask again.", id="negative-would"),
    pytest.param("I do check. The locks.", "I do check the locks.", id="emphatic-do"),
    pytest.param("Sam does check. The locks.", "Sam does check the locks.", id="emphatic-does"),
    pytest.param("I found a device. Called the Relay.",
                 "I found a device called the Relay.", id="past-participle"),
    pytest.param("The person. Working upstairs.", "The person working upstairs.", id="present-participle"),
])
def test_joins_pause(source, expected, inflections):
    assert pause_cleanup.repair(source) == expected
    assert selection.deterministic_cleanup(source) == expected
    assert pause_cleanup.repair(expected) == expected
    assert sanitize.word_lock(source, expected)


@pytest.mark.parametrize("source", [
    pytest.param("I sent the note. She called me.", id="two-statements"),
    pytest.param("I agree. Look into that.", id="statement-then-command"),
    pytest.param("Stop. Call me.", id="two-commands"),
    pytest.param("We left early. Maya called later.", id="named-subject"),
    pytest.param("I met Dr. Smith. He waved.", id="abbreviation"),
    pytest.param("Visit https://example.com/a.txt. It works.", id="url"),
    pytest.param('She said "Wait. . Then go."', id="quoted-dots"),
    pytest.param("Milk. Eggs. Bread.", id="inline-list"),
    pytest.param("1. Check the hose. . Keep it dry.", id="numbered-list"),
    pytest.param("I didn't. You did.", id="negative-answer"),
    pytest.param("We can't. Sorry.", id="negative-apology"),
    pytest.param("I didn't. Maya called me.", id="negative-then-name"),
    pytest.param("I didn't. Have you?", id="negative-then-question"),
    pytest.param("I did check. The locks are fine.", id="emphatic-do-then-statement"),
    pytest.param("I stayed home. If you need me, call.", id="new-conditional"),
    pytest.param("They found a device. Take it upstairs.", id="command-after-object"),
    pytest.param("I found a device. Called me later.", id="past-tense-with-object-pronoun"),
    pytest.param("I heard it. Maya was working upstairs.", id="named-clause-with-participle"),
    pytest.param("I found the key. Working upstairs, I heard the bell.", id="participial-lead-in"),
    pytest.param("I found the key.\n\nWorking upstairs helped.", id="paragraph-break"),
    pytest.param("I know what to do. Call me later.", id="lexical-do-before-command"),
    pytest.param("I paused... Then she left.", id="ordinary-ellipsis"),
])
def test_keeps_boundary(source, inflections):
    assert pause_cleanup.repair(source) == source
    assert selection.deterministic_cleanup(source) == source


@pytest.mark.parametrize("source,expected", [
    pytest.param("We left. . She stayed.", "We left. She stayed.", id="duplicate-period"),
    pytest.param("We left... ... She stayed.", "We left... She stayed.", id="duplicate-ellipsis"),
])
def test_keeps_normalized_boundary_between_statements(source, expected, inflections):
    assert pause_cleanup.repair(source) == expected
    assert selection.deterministic_cleanup(source) == expected
    assert pause_cleanup.repair(expected) == expected
