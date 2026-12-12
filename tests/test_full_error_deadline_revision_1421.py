"""1421: draft projections and the displayed error's original deadline."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from samsara.kept_session_draft import sync_session_draft
from samsara.live_surface.feedback import Feedback, FeedbackKind, FeedbackPurpose
from tests.test_message_lifetime_1038 import display


ERROR_ID = "E1421"
STATUS_ID = "S1421"
DRAFT_NOTICE_ID = "N1421"
QUESTION_ID = "Q1421"
ERROR_END_S = 4.0


def _project_draft(display, revision, *, document_id="D1421", text="D1421"):
    # Compact has no document projection in its result-message display.
    if display.c:
        document = SimpleNamespace(document_id=document_id, revision=revision, text=text)
        sync_session_draft(display.c, SimpleNamespace(draft_document=document))
        display.flush()
        view = display.c.view()
        assert (view.document_id, view.revision, view.text) == (document_id, revision, text)


def _visible_id(display):
    if display.c:
        band = display.band()
        return band.notice.message if band.notice and band.isVisible() else None
    chip = display.i._active_chip()
    return chip[0] if chip and display.i.isVisible() else None


@pytest.mark.parametrize(
    "followup_s, document_id, revision, kind",
    [(0.125, "D1421", 2, "accent"), (1.5, "D1421", 2, "accent"),
     (1.5, "D1421B", 1, "success")],
    ids=["early-status", "remaining-deadline", "new-document-success"],
)
def test_status_waits_for_original_error_deadline(display, followup_s, document_id, revision, kind):
    _project_draft(display, 1)
    display.show(ERROR_ID, "error")
    assert _visible_id(display) == ERROR_ID

    display.clock[0] = followup_s
    _project_draft(display, revision, document_id=document_id)
    display.show(STATUS_ID, kind)
    assert _visible_id(display) == ERROR_ID

    display.clock[0] = ERROR_END_S - 0.001
    display.expire()
    assert _visible_id(display) == ERROR_ID
    display.clock[0] = ERROR_END_S
    display.expire()
    assert _visible_id(display) == STATUS_ID


@pytest.mark.parametrize("display", ["Full"], indirect=True)
@pytest.mark.parametrize("draft_text", ["D1421B", ""], ids=["edit", "clear"])
def test_draft_owned_notice_and_action_retire_immediately(display, draft_text):
    _project_draft(display, 1)
    history = Mock()
    feedback = Feedback(FeedbackKind.ERROR, owner="draft", history=history)
    display.i.show_feedback(DRAFT_NOTICE_ID, "error", 1800, feedback)
    display.flush()
    assert _visible_id(display) == DRAFT_NOTICE_ID
    assert display.band().label._history_callback is history

    display.clock[0] = 0.125
    _project_draft(display, 2, text=draft_text)
    if not draft_text:
        assert _visible_id(display) is None
    display.show(STATUS_ID)
    assert _visible_id(display) == STATUS_ID
    assert display.band().label._history_callback is None


@pytest.mark.parametrize("display", ["Full"], indirect=True)
def test_stale_draft_waiter_and_action_are_dropped_when_status_queues(display):
    _project_draft(display, 1)
    display.show(ERROR_ID, "error")
    history = Mock()
    feedback = Feedback(FeedbackKind.WARNING, owner="draft", history=history)
    display.i.show_feedback(DRAFT_NOTICE_ID, "warning", 1800, feedback)
    display.flush()
    assert _visible_id(display) == ERROR_ID

    display.clock[0] = 0.125
    _project_draft(display, 2)
    display.show(STATUS_ID)
    assert _visible_id(display) == ERROR_ID
    display.clock[0] = ERROR_END_S
    display.expire()
    assert _visible_id(display) == STATUS_ID
    assert display.band().label._history_callback is None

    display.clock[0] = 10.0
    display.expire()
    assert _visible_id(display) is None


@pytest.mark.parametrize("retire", ["click", "capture", "owner"])
def test_explicit_retirement_at_125_ms(display, retire):
    _project_draft(display, 1)
    feedback = Feedback(FeedbackKind.ERROR, owner="error:1421")
    display.i.show_feedback(ERROR_ID, "error", 1800, feedback)
    display.flush()
    display.clock[0] = 0.125
    _project_draft(display, 2)
    display.show(STATUS_ID)
    assert _visible_id(display) == ERROR_ID

    if retire == "click":
        QTest.mouseClick(display.band(), Qt.MouseButton.LeftButton)
    elif retire == "capture":
        display.i.set_listening(True)
    else:
        display.i.clear_feedback(feedback.owner)
    display.flush()

    assert _visible_id(display) == (None if retire == "capture" else STATUS_ID)
    display.clock[0] = ERROR_END_S
    display.expire()
    assert _visible_id(display) is None


@pytest.mark.parametrize("display", ["Full"], indirect=True)
def test_question_interrupts_after_a_status_waits_on_the_new_revision(display):
    _project_draft(display, 1)
    display.show(ERROR_ID, "error")
    display.clock[0] = 0.125
    _project_draft(display, 2)
    display.show(STATUS_ID)
    assert _visible_id(display) == ERROR_ID

    feedback = Feedback(FeedbackKind.QUESTION, FeedbackPurpose.QUESTION, owner="question:1421")
    display.i.show_feedback(QUESTION_ID, "pending", None, feedback)
    display.flush()

    assert _visible_id(display) == QUESTION_ID
    assert display.c.view().secondary_notice is None


@pytest.mark.parametrize("display", ["Full"], indirect=True)
@pytest.mark.parametrize("kind, ttl_ms", [(FeedbackKind.WARNING, 1800), (FeedbackKind.ERROR, None)])
def test_draft_revision_still_allows_status_to_replace_other_problems(display, kind, ttl_ms):
    _project_draft(display, 1)
    display.i.show_feedback(ERROR_ID, kind.value, ttl_ms, Feedback(kind))
    display.flush()
    assert _visible_id(display) == ERROR_ID

    display.clock[0] = 0.125
    _project_draft(display, 2)
    display.show(STATUS_ID)
    assert _visible_id(display) == STATUS_ID
