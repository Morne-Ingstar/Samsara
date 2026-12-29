"""Repeat saved dictation through the normal, target-guarded paste path (1163).

The receipt is memory-only. Never copy speech into diagnostics or clipboard
history, never retry automatically, and never return to the original target.
"""
from __future__ import annotations

import ctypes
import os
import threading
from contextvars import ContextVar
from time import monotonic

from samsara.handlers import _get_foreground_hwnd
from samsara.runtime import thread_registry


PHRASES = frozenset({'paste again', 'paste that again'})
CONTROL_MS = 15_000
_claim_lock = threading.RLock()
_history_replay = ContextVar('history_replay', default=(None, None))
# PLACEHOLDER COPY (1163): ordinary delivery notes and control tooltips.


def _note(app, message):
    show = getattr(app, '_show_outcome_chip', None)
    if callable(show):
        show(message, 'info')


def remember_history(app, fields):
    """History can clear the receipt for privacy, but never creates one."""
    if (fields.get('entry_type', 'dictation') == 'dictation'
            and fields.get('status') not in ('empty', 'transcribing')
            and fields.get('privacy_reason')):
        # A redacted row has no reliable text to match. Clear both slots.
        conceal(app, '')


def replay_choice(app):
    owner, choice = _history_replay.get()
    return choice if owner is app else None


def remember_sent(app, text):
    """Accept a confirmed, privacy-checked delivery from the transport seam."""
    if isinstance(text, str) and text.strip():
        with _claim_lock:
            choice = getattr(app, '_paste_again_choice', None)
            replay = replay_choice(app)
            if replay is not None:
                if choice is not replay or text != replay[1] or not _current_choice(app, replay):
                    return  # Never resurrect a revoked entry on late confirmation.
            elif choice is not None and monotonic() < choice[2]:
                return  # Another delivery must not replace the user's explicit choice.
            app._paste_again_text = text
            app._paste_again_choice = None
        _refresh_control(app)


def _current_choice(app, choice):
    row_id, text, deadline = choice
    try:
        from samsara.recent_privacy import store_unverified_text
        manager = getattr(app, '_session_mode_manager', None)
        if (manager is not None and manager.has_parked_hold
                and manager.draft_document.text.strip() == text.strip()):
            return False  # The parked draft already owns this recovery.
        return (store_unverified_text(app) and app.history_db.matches_recovery(row_id, text)
                and monotonic() < deadline and getattr(app, '_paste_again_choice', None) is choice)
    except Exception:
        return False  # No recovery from a closed or unavailable store.


def select_history(app, row):
    """Arm one explicit selection, retiring any older repeat receipt."""
    text = row.get('display_text') or row.get('raw_text')
    with _claim_lock:
        if getattr(app, '_paste_again_busy', False):
            return False
        app._paste_again_text = ''
        app._paste_again_choice = choice = (row.get('id'), text, monotonic() + CONTROL_MS / 1000)
        ready = (row.get('privacy_reason') == 'unverified_target' and isinstance(text, str)
                 and bool(text.strip()) and _current_choice(app, choice))
        if not ready:
            app._paste_again_choice = None
    _refresh_control(app)
    return ready


def last_text(app):
    choice = getattr(app, '_paste_again_choice', None)
    if choice is not None:
        if _current_choice(app, choice):
            return choice[1]
        with _claim_lock:
            if getattr(app, '_paste_again_choice', None) is choice:
                app._paste_again_choice = None
        return ''
    return getattr(app, '_paste_again_text', None) or ''


def conceal(app, text):
    """A late privacy check also retires an earlier in-memory receipt."""
    with _claim_lock:
        saved = getattr(app, '_paste_again_text', None)
        choice = getattr(app, '_paste_again_choice', None)
        clear_sent = not text or (isinstance(saved, str) and saved.strip() == text.strip())
        clear_choice = choice is not None and (not text or choice[1].strip() == text.strip())
        if clear_sent:
            app._paste_again_text = ''
        if clear_choice:
            app._paste_again_choice = None
    if clear_sent or clear_choice:
        _refresh_control(app)


def _refresh_control(app):
    schedule = getattr(app, '_schedule_ui', None)
    if callable(schedule):
        try:
            schedule(lambda: _show_control(app))
        except Exception:
            pass  # Optional UI must never prevent privacy filtering or History.


def _show_control(app):
    from samsara.ui.paste_again_qt import show_control
    controller = getattr(app, 'live_surface', None)
    owner = getattr(controller, 'widget', None) if controller is not None else None
    if owner is None:
        owner = getattr(app, 'listening_indicator', None)
    if owner is not None:
        show_control(owner, app, bool(last_text(app).strip()))


def _external_target(hwnd):
    if not hwnd:
        return False
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return bool(pid.value and pid.value != os.getpid())


def request(app):
    """Use one explicit choice or a confirmed receipt, never fall back mid-request."""
    choice = getattr(app, '_paste_again_choice', None)
    text = last_text(app)
    if not isinstance(text, str) or not text.strip():
        _note(app, 'Nothing to paste yet.')  # PLACEHOLDER COPY (1163)
        return False
    target = _get_foreground_hwnd()
    if not _external_target(target):
        _note(app, 'Choose a text window, then say “paste that again”.')
        return False
    with _claim_lock:
        if (getattr(app, '_paste_again_busy', False)
                or getattr(app, '_paste_again_choice', None) is not choice or last_text(app) != text):
            return False
        app._paste_again_busy = True

    def deliver():
        try:
            def same_target():
                return (getattr(app, '_paste_again_choice', None) is choice and last_text(app) == text
                        and _get_foreground_hwnd() == target and _external_target(target))
            if not same_target():
                if choice is not None:
                    _note(app, 'Not pasted. Choose the entry again in History.')
                    return
                _note(app, 'The window changed. Say “paste that again” when you\'re ready.')
                return
            token = _history_replay.set((app, choice))
            try:
                app._paste_preserving_clipboard(text, before_paste=same_target)
            finally:
                _history_replay.reset(token)
        finally:
            with _claim_lock:
                app._paste_again_busy = False
                if choice is not None and getattr(app, '_paste_again_choice', None) is choice:
                    app._paste_again_choice = None
            if choice is not None:
                _refresh_control(app)

    try:
        thread_registry.spawn('dictation.paste_again', deliver, daemon=True)
    except Exception:
        app._paste_again_busy = False
        raise
    return True
