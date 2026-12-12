"""1417: characterise the visible lifetime of a one-off error at display handoffs."""

from types import SimpleNamespace

from samsara.kept_session_draft import sync_session_draft
from samsara.live_surface.feedback import Feedback, FeedbackKind
from samsara.live_surface.model import DocumentState
from tests.test_message_lifetime_1038 import display


ERROR_ID = "E1417"
CLEAR_ID = "C1417"
STATUS_ID = "S1417"
FOLLOWUP_S = 0.125
ERROR_END_S = 4.0


def _visible_id(display):
    if display.c is None:
        chip = display.i._active_chip()
        return chip[0] if chip and display.i.isVisible() else None
    band = display.band()
    return band.notice.message if band.isVisible() and band.notice else None


def _show_error(display):
    display.show(ERROR_ID, "error")
    deadline = display.c.view().notice.expires_at if display.c else display.i._chip_deadline
    assert deadline == ERROR_END_S
    assert _visible_id(display) == ERROR_ID
    display.clock[0] = FOLLOWUP_S


def _assert_error_dwell(display, next_id=None):
    assert _visible_id(display) == ERROR_ID
    display.clock[0] = ERROR_END_S - 0.001
    display.expire()
    assert _visible_id(display) == ERROR_ID
    display.clock[0] = ERROR_END_S
    display.expire()
    assert _visible_id(display) == next_id


def _stage_document(display):
    document = SimpleNamespace(document_id="D1417", revision=1, text="D1417")
    manager = SimpleNamespace(draft_document=document)
    if display.c:
        sync_session_draft(display.c, manager)
        display.flush()
        assert display.c.view().document is DocumentState.EDITABLE_DRAFT
    return manager


def _clear_document(display, manager):
    manager.draft_document.text = ""
    manager.draft_document.revision += 1
    if display.c:
        sync_session_draft(display.c, manager)
        display.flush()
        assert display.c.view().document is DocumentState.EMPTY


def test_voice_clear_receipt_then_draft_projection_keeps_error_for_four_seconds(display):
    manager = _stage_document(display)
    _show_error(display)

    # The voice handler schedules its clear receipt before syncing the empty draft.
    display.i.show_outcome(CLEAR_ID, "success", 1800)
    _clear_document(display, manager)

    _assert_error_dwell(display, CLEAR_ID)


def test_session_exit_and_visibility_restore_keep_error_for_four_seconds(display):
    display.i.set_session_mode("DICTATE", None)
    display.flush()
    _show_error(display)

    # The toggle-session exit clears the badge, optionally hides, then clears command mode.
    display.i.set_session_mode(None, None)
    display.i.hide()
    display.i.set_command_mode(False)
    display.flush()

    _assert_error_dwell(display)


def test_new_ordinary_status_waits_until_four_seconds(display):
    _show_error(display)
    display.show(STATUS_ID)

    _assert_error_dwell(display, STATUS_ID)


def test_status_after_draft_projection_waits_until_four_seconds(display):
    manager = _stage_document(display)
    _show_error(display)
    _clear_document(display, manager)
    assert _visible_id(display) == ERROR_ID

    display.show(STATUS_ID)

    if display.c:
        # 1421: Full now keeps the original deadline across a draft revision.
        _assert_error_dwell(display, STATUS_ID)
    else:
        _assert_error_dwell(display, STATUS_ID)


def test_starting_a_new_capture_dismisses_error_at_125_ms(display):
    _show_error(display)
    display.i.set_listening(True)
    display.flush()

    assert display.clock[0] == FOLLOWUP_S
    assert _visible_id(display) is None


def test_matching_owner_clear_removes_one_off_error_at_125_ms(display):
    feedback = Feedback(FeedbackKind.ERROR, owner="fixture_1417")
    display.i.show_feedback(ERROR_ID, "error", 1800, feedback)
    display.flush()
    assert _visible_id(display) == ERROR_ID

    display.clock[0] = FOLLOWUP_S
    display.i.clear_feedback(feedback.owner)
    display.flush()

    assert display.clock[0] == FOLLOWUP_S
    assert _visible_id(display) is None
