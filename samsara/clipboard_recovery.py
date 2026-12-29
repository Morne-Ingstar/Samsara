"""776: explicit, draft-scoped recovery from an unpreservable clipboard.

The attempt context crosses the legacy bool-returning injection callback without
global last-error state. Consent is single-use, bound to a document revision,
target window and clipboard sequence; none of these receipts are persisted.
"""
from contextvars import ContextVar
from dataclasses import dataclass
from functools import wraps
import logging

from samsara.clipboard_snapshot import Unsaveable


HISTORY_NOTICE = "Text wasn't inserted. Copy your words from History."

IMAGE_MESSAGE = "Clipboard has a large image Samsara can't put back."
BITMAP_MESSAGE = "Clipboard has an image Samsara can't put back."
CHOICE_SUFFIX = ' Say "type it" or "paste anyway" (image lost), or click.'
CHOICE_MESSAGE = IMAGE_MESSAGE + CHOICE_SUFFIX
LOSS_MESSAGE = "Image removed from clipboard."
# PLACEHOLDER COPY (986); kept in sync with the pure feedback mapping by tests.
RESTORE_MESSAGE = "Your words were sent, but the old clipboard couldn't be fully restored."
# PLACEHOLDER COPY (1167s): standalone wording for Paste-and-Warn. The image
# lines match the session chips for the same receipts word for word.
IMAGE_REMOVED_CONFIRMED = "Text inserted. " + LOSS_MESSAGE
IMAGE_REMOVED_UNCONFIRMED = "Sent, unconfirmed. " + LOSS_MESSAGE
RESTORE_UNCONFIRMED_MESSAGE = ("Sent, but not confirmed, and the old clipboard couldn't be "
                               "fully restored. Your words are in History.")
IMAGE_REMOVED_NOT_SENT = LOSS_MESSAGE + " Text wasn't inserted. Copy your words from History."
RESTORE_NOT_SENT = ("Text wasn't inserted and the old clipboard couldn't be fully restored. "
                    "Your words are in History.")


def loss_message(receipt, sent, outcome):
    """One clipboard-loss chip for a standalone delivery, or None (1167s).

    ``outcome`` is the clipboard.DeliveryOutcome value. Only 'confirmed'
    (acknowledged/readback) reads as inserted; 'unverified' always says not
    confirmed. Returns (message, severity).
    """
    if receipt is None or not (receipt.restore_failed or receipt.replaced):
        return None
    outcome = getattr(outcome, 'value', outcome)
    if not sent:
        return (IMAGE_REMOVED_NOT_SENT if receipt.replaced and not receipt.restore_failed
                else RESTORE_NOT_SENT), 'error'
    if receipt.restore_failed:
        return (RESTORE_UNCONFIRMED_MESSAGE if outcome == 'unverified' else RESTORE_MESSAGE), 'warning'
    return (IMAGE_REMOVED_CONFIRMED if outcome == 'confirmed' else IMAGE_REMOVED_UNCONFIRMED), 'warning'


def unsaveable(kind, *, owner_process=''):
    outcome = Unsaveable(kind, owner_process=owner_process)
    receipt = current_attempt()
    if receipt is not None:
        receipt.unsaveable = outcome
        receipt.reason = HISTORY_NOTICE
    log = logging.getLogger("Samsara")
    if owner_process:
        log.info("[CLIP] Delivery refused: unsaveable(%s) owner_process=%s", kind.value, owner_process)
    else:
        log.info("[CLIP] Delivery refused: unsaveable(%s)", kind.value)
    return outcome


_IMAGE_NAMES = frozenset({"PNG", "JFIF", "GIF", "WebP", "image/svg+xml"})


def lost_is_image_only(snapshot):
    """True when everything a snapshot lost is picture data (1167s)."""
    from samsara import clipboard as cb
    lost = getattr(snapshot, "lost", None) or {}

    def name(fmt):
        try:
            buf = cb.ctypes.create_unicode_buffer(128)
            return buf.value if cb._user32.GetClipboardFormatNameW(fmt, buf, 128) else ""
        except Exception:
            return ""
    return bool(lost) and all(fmt in (cb.CF_BITMAP, cb.CF_DIB, cb.CF_DIBV5)
                              or (fmt >= 0xC000 and name(fmt) in _IMAGE_NAMES) for fmt in lost)


def record_paste_and_warn(receipt, saved):
    """Attempt-local, truthful clipboard outcome after Paste-and-Warn (1167s).

    Pictures that could not be backed up read as removed when every captured
    format went back (or a newer copy was kept); files, rich text, the whole
    clipboard or a failed restore read as not fully restored.
    """
    from samsara import clipboard as cb
    status = getattr(saved, "restore_status", None)
    cb.logger.warning("[CLIP] Paste-and-Warn finished: restore=%s, not put back: %s",
                      status, saved.describe_lost())
    if receipt is None:
        return
    if lost_is_image_only(saved) and status in ("put_back", "kept_newer"):
        receipt.replaced = True
    else:
        receipt.restore_failed = True


_attempt = ContextVar("clipboard_delivery_attempt", default=None)


@dataclass
class Attempt:
    mode: str = "normal"
    sequence: int | None = None
    reason: str = ""
    image: bool = False
    replaced: bool = False
    restore_failed: bool = False
    backup_failed: bool = False
    # 1167s: which incomplete-snapshot policy this one delivery uses
    # (samsara.clipboard PRESERVE / PASTE_AND_WARN); None = PRESERVE.
    incomplete_policy: str | None = None
    unsaveable: Unsaveable | None = None
    typed_recovery: str | None = None
    typed_recovery_saved: bool = False


def current_attempt():
    return _attempt.get()


def scoped_attempt(deliver):
    """Give standalone dictation the same per-attempt receipt as a commit."""
    @wraps(deliver)
    def wrapped(*args, **kwargs):
        if current_attempt() is not None:
            return deliver(*args, **kwargs)
        token = _attempt.set(Attempt())
        try:
            return deliver(*args, **kwargs)
        finally:
            _attempt.reset(token)
    return wrapped


def fail(reason, *, image=False, sequence=None):
    receipt = current_attempt()
    if receipt is not None:
        receipt.reason, receipt.image = reason, image
        if receipt.mode == "normal":
            receipt.sequence = sequence


def clipboard_failure_message():
    from samsara import clipboard as cb
    try:
        if cb._user32 is not None and cb._user32.GetOpenClipboardWindow():
            return "Paste blocked - clipboard held by another app"
    except Exception:
        pass
    return "Text wasn't inserted. Draft kept."


def draft_key(manager):
    document = manager.draft_document
    return document.document_id, document.revision


def inject_commit(manager, text, guard, target_mode, *, inject_fn=None):
    receipt = current_attempt() or Attempt()
    manager._clipboard_attempt = receipt
    token = _attempt.set(receipt)
    try:
        return (inject_fn or manager._inject_fn)(text, guard)
    finally:
        _attempt.reset(token)
        if receipt.image and receipt.mode == "normal" and receipt.typed_recovery is None:
            manager._clipboard_choice = (draft_key(manager), manager._dictate_target_process,
                                         manager._dictate_target_hwnd, receipt.sequence, target_mode,
                                         receipt.reason)


def failed_commit(manager, text, foreground, hwnd):
    from samsara.session_modes import DispatchOutcome, check_focus_lock
    receipt = manager._clipboard_attempt
    if receipt.typed_recovery is not None:
        manager._clipboard_choice = None
        if receipt.typed_recovery_saved:
            manager._dictate_pending_buffer = ""
            manager._dictate_pending_audio = []
            manager._parked_hold = False
            manager._dictate_target_process = None
            manager._dictate_target_hwnd = None
        return DispatchOutcome(kind="dictate_commit_failed", detail={
            "typed_recovery": receipt.typed_recovery, "pending_chars": len(manager.dictate_pending_buffer)})
    after_process, after_hwnd = manager._foreground_exe_resolver(), manager._foreground_hwnd_resolver()
    if not check_focus_lock(foreground, after_process) or after_hwnd != hwnd:
        if manager._on_focus_lock_revert:
            manager._on_focus_lock_revert()
        return DispatchOutcome(kind="dictate_commit_blocked_focus_lock", detail={
            "pending_chars": len(text), "target_process": foreground, "foreground": after_process,
            "target_hwnd": hwnd, "foreground_hwnd": after_hwnd,
            "clipboard_image_removed": manager._clipboard_attempt.replaced})
    if receipt.image and receipt.mode == "normal":
        return DispatchOutcome(kind="dictate_clipboard_choice", detail={
            "pending_chars": len(text), "reason": receipt.reason + CHOICE_SUFFIX})
    reason = receipt.reason or clipboard_failure_message()
    if receipt.restore_failed:
        # PLACEHOLDER COPY (986)
        reason = "Text wasn't inserted and the old clipboard couldn't be fully restored. Draft kept."
    if receipt.replaced:
        reason = LOSS_MESSAGE + " Text wasn't inserted. Draft kept."
    if manager._on_switch_dispatch_error:
        manager._on_switch_dispatch_error(RuntimeError(reason))
    return DispatchOutcome(kind="dictate_commit_failed", detail={
        "pending_chars": len(text), "error": reason, "clipboard_reason": True})


def complete_commit(manager, detail):
    if manager._clipboard_attempt.restore_failed:
        detail["clipboard_restore_failed"] = True
    if manager._clipboard_attempt.replaced:
        detail["clipboard_image_removed"] = True
    manager._clipboard_choice = None


def answer(manager, text, *, allowed=True, expected=None):
    """Return None unless this is a complete reply to a current image offer."""
    from samsara.session_modes import DispatchOutcome, SessionMode, normalize_utterance
    mode = {"type it": "type", "paste anyway": "paste"}.get(normalize_utterance(text))
    pending = getattr(manager, "_clipboard_choice", None)
    if mode is None or pending is None or not allowed:
        return None
    with manager._dispatch_lock:
        key, process, hwnd, sequence, target_mode, _ = pending
        # A second queued click/voice reply cannot reuse the same consent.
        if (getattr(manager, "_clipboard_choice", None) is not pending
                or expected is not None and pending is not expected):
            return DispatchOutcome(kind="dictate_commit_failed", detail={
                "error": "Choice already used. Draft kept.", "clipboard_reason": True})
        manager._clipboard_choice = None
        if (draft_key(manager) != key or not manager.dictate_pending_buffer
                or manager.mode is not SessionMode.DICTATE and not manager._parked_hold
                or manager._foreground_exe_resolver() != process
                or manager._foreground_hwnd_resolver() != hwnd):
            return DispatchOutcome(kind="dictate_commit_failed", detail={
                "error": "Draft or target changed. Say finish again. Draft kept.", "clipboard_reason": True})
        receipt = Attempt(mode=mode, sequence=sequence)
        token = _attempt.set(receipt)
        try:
            result = manager._commit_dictate_buffer(target_mode=target_mode)
        finally:
            _attempt.reset(token)
        # Typing can fail without changing the clipboard; allow another explicit reply.
        if (result.kind != "dictate_committed" and not receipt.replaced
                and receipt.typed_recovery is None and draft_key(manager) == key):
            manager._clipboard_choice = pending
        return result


def bind_compact(app):
    indicator = getattr(app, "listening_indicator", None)
    if indicator is not None:
        indicator._clipboard_recovery_app = app


def open_choices(owner, app):
    """Show actual nonactivating controls; click never steals the editor focus."""
    manager = getattr(app, "_session_mode_manager", None)
    if manager is None or getattr(manager, "_clipboard_choice", None) is None:
        return False
    pending = manager._clipboard_choice
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
    from samsara.ui import theme
    old = getattr(owner, "_clipboard_choices", None)
    if old is not None:
        old.close()
    panel = QWidget(owner, Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                    | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
    panel.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    panel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    panel.setAccessibleName("Clipboard image choices")
    panel.setStyleSheet(f"QWidget {{ background: {theme.BG1}; color: {theme.TEXT_PRIMARY}; }}"
                        f"QPushButton {{ background: {theme.BG2}; padding: 8px 16px; border-radius: 6px; }}")
    panel.setFont(theme.qfont(theme.TYPE_BODY))
    layout = QVBoxLayout(panel)
    message = QLabel(pending[-1] + '\n"Paste anyway" removes the image from the clipboard.', panel)
    message.setFont(theme.qfont(theme.TYPE_BODY)); layout.addWidget(message)
    row = QHBoxLayout(); layout.addLayout(row)

    def choose(phrase):
        panel.close()
        from samsara.runtime import thread_registry
        def deliver():
            result = answer(manager, phrase, expected=pending)
            if result is not None:
                app._handle_session_dispatch_outcome(result, "")
        thread_registry.spawn("clipboard-recovery", deliver)

    for label, phrase in (("Type it", "type it"), ("Paste anyway", "paste anyway")):
        button = QPushButton(label, panel)
        button.setFont(theme.qfont(theme.TYPE_BODY)); button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.clicked.connect(lambda checked=False, phrase=phrase: choose(phrase))
        row.addWidget(button)
    close = QPushButton("Keep draft", panel); close.setFont(theme.qfont(theme.TYPE_BODY))
    close.setFocusPolicy(Qt.FocusPolicy.NoFocus); close.clicked.connect(panel.close); row.addWidget(close)
    panel.adjustSize()
    area = owner.screen().availableGeometry()
    x = max(area.left()+8, min(owner.geometry().center().x()-panel.width()//2, area.right()-panel.width()-8))
    y = owner.geometry().top()-panel.height()-8
    if y < area.top()+8:
        y = owner.geometry().bottom()+8
    panel.move(x, min(y, area.bottom()-panel.height()-8))
    owner._clipboard_choices = panel
    panel.destroyed.connect(lambda: setattr(owner, "_clipboard_choices", None)
                            if getattr(owner, "_clipboard_choices", None) is panel else None)
    panel.show()
    return True
