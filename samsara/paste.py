"""Application-facing text delivery and single-level paste undo helpers.

The low-level clipboard snapshot/restore implementation lives in
``samsara.clipboard``.  This module owns the DictationApp seam that chooses
typed Unicode delivery, coordinates focus checks, and tracks native undo.
"""

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
import ctypes
import logging
import time
from samsara.log import describe_text, safe_exception
from samsara import clipboard, flight_recorder, injection_safety
from samsara import clipboard_recovery as recovery
from samsara import delivery_verify, typed_delivery
from samsara.typed_dispatch import TERMINAL_PROCESSES as _UNDO_TERMINAL_PROCESSES
from samsara.clipboard import (
    PASTE_AND_WARN,
    PRESERVE,
    DeliveryOutcome,
    Unsaveable,
    paste_with_preservation,
    type_text_unicode,
)
from samsara.clipboard_snapshot import RICH_TEXT_CONSENT, has_image_format, rich_text_source
from samsara.constants import CLIPBOARD_PASTE_DELAY, CLIPBOARD_RESTORE_DELAY
from samsara.handlers import _get_foreground_hwnd
from samsara.runtime import thread_registry


logger = logging.getLogger("Samsara")

_UNDO_TARGET_UNSET = object()
_WAKE_PRIMER_DELAY = 0.12
UNVERIFIED_DELIVERY = "Sent, but not confirmed. Your words are in History."
# PLACEHOLDER COPY (1304r)
TYPED_RECOVERY_WARNING = "Samsara couldn't confirm your words arrived. They're saved in History."
TYPED_UNCONFIRMED_WARNING = "Samsara couldn't confirm your words arrived."
TYPED_RECOVERY_OUTCOMES = (DeliveryOutcome.TYPED_NOT_ARRIVED, DeliveryOutcome.TYPED_NOT_VERIFIABLE)
# PLACEHOLDER COPY (986)
FAILED_DELIVERY = "Text wasn't inserted. Copy your words from History."
CLIPBOARD_FAILED_DELIVERY = "Clipboard backup failed. Copy your words from History."
# PLACEHOLDER COPY (1499)
CLIPBOARD_REPLACEMENT_QUESTION = "Paste anyway and replace what you copied?"
CLIPBOARD_REPLACEMENT_KEPT = "Text wasn't inserted. Your words are kept in Samsara."
ELEVATED_TARGET = 'elevated_target'
# PLACEHOLDER COPY (1474)
ADMIN_REFUSAL = "Can't type into an Administrator window."
ADMIN_HISTORY_NOTICE = ADMIN_REFUSAL + " Your words are in History."
ADMIN_NOTICE_MS = 5000


def _editor_snapshot():
    """Bounded, fail-closed proof for native Edit controls; never log contents.

    Unknown/custom/password controls have no proof. Input time also catches a
    caret moved away and back, which comparing the final selection would miss.
    Indices and payloads use UTF-16 units, as EM_GETSEL does.
    """
    try:
        from ctypes import wintypes as w
        from samsara.clipboard import _GUIThreadInfo, _user32 as u
        u.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = w.LONG
        class LastInput(ctypes.Structure):
            _fields_ = [('size', w.UINT), ('tick', w.DWORD)]
        tick = LastInput(ctypes.sizeof(LastInput), 0)
        if not u.GetLastInputInfo(ctypes.byref(tick)):
            return None
        window = u.GetForegroundWindow()
        thread = u.GetWindowThreadProcessId(window, None)
        info = _GUIThreadInfo(cbSize=ctypes.sizeof(_GUIThreadInfo))
        if not thread or not u.GetGUIThreadInfo(thread, ctypes.byref(info)):
            return None
        control = info.hwndFocus
        name = ctypes.create_unicode_buffer(256)
        if not control or not u.GetClassNameW(control, name, len(name)):
            return None
        if name.value.lower() != 'edit' or u.GetWindowLongW(control, -16) & 0x20:
            return None
        if not injection_safety.window_integrity(control).confirmed_ok:
            return None
        def send(message, wp=0, lp=0):
            result = ctypes.c_size_t()
            if not u.SendMessageTimeoutW(control, message, wp, lp, 0x23, 200,
                                         ctypes.byref(result)):
                raise RuntimeError('editor unavailable')
            return result.value
        length = send(0x000E)  # WM_GETTEXTLENGTH
        if length > 1_000_000:
            return None
        text = ctypes.create_unicode_buffer(length + 1)
        send(0x000D, length + 1, ctypes.addressof(text))
        start, end = w.DWORD(), w.DWORD()
        send(0x00B0, ctypes.addressof(start), ctypes.addressof(end))
        final_tick = LastInput(ctypes.sizeof(LastInput), 0)
        if not u.GetLastInputInfo(ctypes.byref(final_tick)) or final_tick.tick != tick.tick:
            return None
        current = _GUIThreadInfo(cbSize=ctypes.sizeof(_GUIThreadInfo))
        if (u.GetForegroundWindow() != window
                or not u.GetGUIThreadInfo(thread, ctypes.byref(current))
                or current.hwndFocus != control):
            return None
        return (window, control, text.value.encode('utf-16-le'), start.value, end.value, tick.tick)
    except Exception:
        return None


class DictationUnit:
    """One verified insertion, removed/restored with one native replacement.

    No Ctrl+Z guess, global keystroke or character-at-a-time deletion. A
    selection replacement is deliberately ineligible: it may have displaced
    user text. Receipts are memory-only and expire with their owning stack.
    """
    def __init__(self, before, after, text):
        self.before, self.after = before, after
        self.text = text
        self.expected = after
        self.removed = False

    @classmethod
    def capture(cls, before, after, text):
        if before is None or after is None or before[:2] != after[:2]:
            return None
        payload = text.encode('utf-16-le')
        offset = before[3] * 2
        if (before[3] != before[4] or not payload
                or after[2] != before[2][:offset] + payload + before[2][offset:]
                or after[3] != after[4] or after[3] != before[3] + len(payload) // 2):
            return None
        return cls(before, after, text)

    def change(self, *, redo=False):
        try:
            return self._change(redo=redo)
        except Exception:
            self.expected = None
            return False

    def _change(self, *, redo=False):
        if self.removed != redo or self.expected is None:
            return False
        current = _editor_snapshot()
        if current is None or current[:5] != self.expected[:5]:
            return False
        initial = current
        from samsara.clipboard import _user32 as u
        offset = self.before[3]
        end = offset if redo else offset + len(self.text.encode('utf-16-le')) // 2
        control = self.expected[1]
        def send(message, wp, lp):
            result = ctypes.c_size_t()
            return bool(u.SendMessageTimeoutW(control, message, wp, lp, 0x23, 200,
                                              ctypes.byref(result)))
        if not send(0x00B1, offset, end):  # EM_SETSEL
            return False
        selected = _editor_snapshot()
        if (selected is None or selected[:3] != self.expected[:3]
                or selected[3:5] != (offset, end) or selected[5] != initial[5]):
            self.expected = None
            return False
        replacement = ctypes.create_unicode_buffer(self.text if redo else '')
        if not send(0x00C2, 1, ctypes.addressof(replacement)):  # EM_REPLACESEL
            self.expected = None  # uncertain dispatch must never be retried
            return False
        actual = _editor_snapshot()
        wanted = self.after if redo else self.before
        self.expected = actual
        if actual is None or actual[:5] != wanted[:5] or actual[5] != selected[5]:
            self.expected = None
            return False
        self.removed = not redo
        if redo:
            self.before, self.after = initial, actual
        return True


def foreground_process_name(hwnd=None) -> str:
    """Return the lowercase image name of the focused window's process."""
    try:
        import psutil

        hwnd = ctypes.windll.user32.GetForegroundWindow() if hwnd is None else hwnd
        if not hwnd:
            return ""
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return ""
        return psutil.Process(pid.value).name().lower()
    except Exception:
        return ""


def foreground_wants_typed_injection(app) -> bool:
    """Return whether the focused process is on the typed-input allowlist."""
    allowed = app.config.get('typed_injection_processes') or app._TYPED_INJECTION_PROCESSES
    if not allowed:
        return False
    name = app._foreground_process_name()
    return bool(name) and name in {str(a).lower() for a in allowed}


def flight_foreground_process_name() -> str | None:
    """Return the focused process name for injection flight-recorder events."""
    try:
        import psutil

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return None
        return psutil.Process(pid.value).name()
    except Exception:
        return None


class DeliveryResult(tuple):
    """Two legacy booleans plus the three-way delivery outcome.

    ``dispatch`` is 'partial' when typing stopped after Windows may have
    accepted a prefix. Clipboard fallback reports success only after readback.
    """
    dispatch = None

    def __new__(cls, sent, confirmed, outcome):
        result = super().__new__(cls, (sent, confirmed))
        result.outcome = outcome
        return result


_ordinary_hold_app = ContextVar("ordinary_hold_paste_app", default=None)
_dictation_target = ContextVar("dictation_delivery_target", default=None)


@dataclass
class _DictationTarget:
    app: object
    hwnd: int | None = None
    reason: str | None = None
    verdict: injection_safety.IntegrityVerdict | None = None

    def allows_input(self, foreground):
        if self.reason:
            return False
        hwnd = foreground()
        if self.hwnd is None:
            self.hwnd = hwnd
        self.verdict = injection_safety.window_integrity(hwnd) if hwnd else None
        if self.verdict is not None and self.verdict.blocked:
            logger.warning("[INJECT] dictation refused: %s", self.verdict.describe())
            self.reason = ELEVATED_TARGET
            return False
        current = foreground()
        if not hwnd or hwnd != self.hwnd or current != hwnd:
            self.reason = 'target_changed'
            for changed in {current, self.hwnd} - {hwnd, None, 0}:
                if injection_safety.window_integrity(changed).blocked:
                    self.reason = ELEVATED_TARGET
                    break
        return self.reason is None


@contextmanager
def _guard_dictation(app, hwnd=None):
    target = _DictationTarget(app, hwnd)
    token = _dictation_target.set(target)
    try:
        yield target
    finally:
        _dictation_target.reset(token)


def paste_ordinary_hold(app, text, *, target_hwnd=None, return_reason=False, **kwargs):
    """Mark one batch hold as it passes through the standard app wrapper."""
    token = _ordinary_hold_app.set(app)
    try:
        with _guard_dictation(app, target_hwnd) as target:
            sent = app._paste_preserving_clipboard(text, **kwargs)
            if target.reason == ELEVATED_TARGET:
                _show_admin_refusal(app, text, update_hold_status=True)
            return (sent, target.reason) if return_reason else sent
    finally:
        _ordinary_hold_app.reset(token)


def _offer_clipboard_replacement(app, text, source, guard, attempt, ordinary_hold):
    """Bind explicit clipboard-loss consent to this delivery and its editor."""
    from samsara import execution_policy

    if not guard() or rich_text_source(clipboard) != source:
        return
    if execution_policy.pending_operation() is not None:
        return
    manager = getattr(app, '_session_mode_manager', None)
    buffered = manager is not None and getattr(manager, '_clipboard_attempt', None) is attempt
    draft_key = recovery.draft_key(manager) if buffered else None
    can_retire_hold = ordinary_hold and not getattr(manager, 'dictate_pending_buffer', '')
    offer = object()
    app._clipboard_replacement_offer = offer

    def refusal():
        if (getattr(app, '_clipboard_replacement_offer', None) is not offer
                or not guard()
                or rich_text_source(clipboard) != source
                or (buffered and (getattr(app, '_session_mode_manager', None) is not manager
                                  or recovery.draft_key(manager) != draft_key))):
            return 'clipboard, draft or editor changed'
        return None

    def keep(_op):
        if getattr(app, '_clipboard_replacement_offer', None) is offer:
            app._clipboard_replacement_offer = None
            app._show_outcome_chip(CLIPBOARD_REPLACEMENT_KEPT, 'warning')

    def approve(op):
        current_manager = getattr(app, '_session_mode_manager', None)
        lock = getattr(current_manager, '_dispatch_lock', None)
        with lock if lock is not None else nullcontext():
            if refusal() is not None:
                keep(op)
                return
            parked = (can_retire_hold and getattr(current_manager, '_parked_hold', False)
                      and current_manager.dictate_pending_buffer == text)
            token = recovery._attempt.set(recovery.Attempt(mode=RICH_TEXT_CONSENT, sequence=source[0]))
            try:
                sent = app._paste_preserving_clipboard(text, before_paste=guard)
            finally:
                recovery._attempt.reset(token)
            if sent and (buffered or parked):
                current_manager.clear_pending_draft()
                if (controller := getattr(app, 'live_surface', None)) is not None:
                    controller.sync_draft(current_manager)

    inv = execution_policy.Invocation('replace clipboard for dictation',
                                      generation=execution_policy.capture_generation(app))
    execution_policy.stage_pending(app, inv, CLIPBOARD_REPLACEMENT_QUESTION,
                                   on_approve=approve, on_reject=keep, refusal_guard=refusal)
    execution_policy.listen_for_confirmation(app, CLIPBOARD_REPLACEMENT_QUESTION)


@recovery.scoped_attempt
def paste_preserving_clipboard(
    app,
    text,
    before_paste=None,
    return_delivery_confirmation=False,
    *,
    feedback=True,
    clipboard_only=False,
    paste_with_preservation_fn=paste_with_preservation,
    type_text_unicode_fn=type_text_unicode,
    get_foreground_hwnd_fn=_get_foreground_hwnd,
    incomplete_snapshot_policy=None,
):
    """Paste text through the app's guarded clipboard/type delivery seam.

    1167s: this is the dictation seam (standalone holds, hands-free commits
    and the app's other spoken-text deliveries). An old clipboard that cannot
    be fully backed up is pasted over once and reported (PASTE_AND_WARN)
    instead of being typed automatically. Clipboard-only/agent clients and
    silent streaming partials cannot show that warning, so they keep the
    generic PRESERVE contract; ``incomplete_snapshot_policy`` overrides
    either default explicitly. The policy travels on this attempt's receipt,
    so injected paste callables keep their signatures.
    """
    from samsara.hold_diagnostics import delivery_context
    from samsara.recent_privacy import before_delivery, focused_target
    from samsara.paste_again import replay_choice

    selected_history = replay_choice(app) is not None

    streaming_session = delivery_context.get()
    streaming_final = getattr(streaming_session, 'app', None) is app and feedback != 'silent'
    ordinary_hold = _ordinary_hold_app.get() is app or streaming_final
    app._clipboard_replacement_offer = None
    if ordinary_hold:
        # Consume before UI callbacks or dispatch can enter another route.
        _ordinary_hold_app.set(None)
    fenced = ordinary_hold or clipboard_only
    target = _dictation_target.get()
    if target is not None and target.app is not app:
        target = None
    if streaming_final and target is None:
        target = _DictationTarget(app, getattr(streaming_session, '_target_hwnd', None))
    target_guard = None
    if target is not None:
        def target_guard():
            return target.allows_input(get_foreground_hwnd_fn)

        caller_guard = before_paste
        before_paste = lambda: (target_guard() and (caller_guard is None or caller_guard()))
    app._last_delivery = None  # 823: a new/failed attempt fences older selection receipts.
    app._unit_before = None
    app._undo_unit = None
    app._redo_unit = None
    attempt = recovery.current_attempt()
    if not fenced and attempt is not None:
        attempt.incomplete_policy = incomplete_snapshot_policy or (
            PRESERVE if clipboard_only or feedback == 'silent' else PASTE_AND_WARN)
        schedule = getattr(app, '_schedule_ui', None)
        if callable(schedule):
            schedule(lambda: recovery.bind_compact(app))
    # Queue 50: the single delivery chokepoint (hold, wake, session commit)
    # refuses a window Windows will not let us type into. Callers with
    # their own announcement (session outcome, hold path) check earlier;
    # this guard makes every other lane fail honestly instead of "pasting".
    privacy_clear = False

    def check_privacy():
        nonlocal privacy_clear
        privacy_clear = False
        if selected_history:
            # A new destination cannot grant permission by redacting the old
            # History row. Require positive privacy and recheck after slow UIA.
            privacy_clear = not focused_target().sensitive
            return privacy_clear and before_paste is not None and before_paste()

        def observe(verdict):
            nonlocal privacy_clear
            privacy_clear = not verdict.sensitive

        return before_delivery(app, text, observe=observe)

    def _result(sent, confirmed, outcome=DeliveryOutcome.UNVERIFIED, reason=None):
        if target is not None and not sent and target.reason:
            reason = target.reason
        remember_unconfirmed(app, text, sent, confirmed, outcome)
        from samsara import dictation_history
        dictation_history.prepare_delivery(app, text)
        from samsara.hold_diagnostics import paste_result
        paste_result(text, sent, confirmed and (outcome == DeliveryOutcome.CONFIRMED
                     or app._last_delivery is not None), reason)
        if (sent and confirmed and outcome == DeliveryOutcome.CONFIRMED and privacy_clear
                and not clipboard_only and feedback != 'silent'):
            from samsara.paste_again import remember_sent
            remember_sent(app, text)
        typed_recovery = outcome in TYPED_RECOVERY_OUTCOMES
        if typed_recovery:
            saved = _recover_typed_delivery(app, text, feedback)
            if attempt is not None:
                attempt.typed_recovery = outcome
                attempt.typed_recovery_saved = saved
            if not return_delivery_confirmation:
                delivery_verify.remember_standalone(app, text, False, False)
        if not return_delivery_confirmation:
            if not typed_recovery:
                delivery_verify.remember_standalone(app, text, sent, confirmed)
                if target is None or reason != ELEVATED_TARGET:
                    show_delivery_result(app, sent, outcome, feedback=feedback)
        return DeliveryResult(sent, confirmed, outcome) if return_delivery_confirmation else sent

    if target_guard is not None and not target_guard():
        return _result(False, False)
    _verdict = target.verdict if target is not None else injection_safety.window_integrity()
    if _verdict is not None and _verdict.blocked:
        logger.warning("[INJECT] delivery refused: foreground window is elevated (%s)", _verdict.describe())
        if target is not None:
            target.reason = ELEVATED_TARGET
        return _result(False, False, reason=ELEVATED_TARGET)
    delay = app.config.get('clipboard_delay', CLIPBOARD_RESTORE_DELAY)
    paste_target = {'hwnd': None, 'proof': None}

    # 2026-07-24: typed Unicode injection for ordinary dictation lengths.
    # Synthetic Ctrl+V into rich web editors is a documented
    # double-execution hazard (editor keydown handler + native paste both
    # fire) and forces the clipboard-preservation dance. Typing the text
    # as KEYEVENTF_UNICODE events sidesteps both: no clipboard touch,
    # nothing for the target to double. Clipboard-paste remains for long
    # texts where atomic delivery matters.
    threshold = app.config.get('paste_min_chars', 300)
    explicit_type = attempt is not None and attempt.mode == 'type'
    explicit_paste = attempt is not None and attempt.mode in ('paste', RICH_TEXT_CONSENT)
    fenced = fenced or (attempt is not None and attempt.mode == RICH_TEXT_CONSENT)
    _typed_wanted = explicit_type or (not clipboard_only and len(text) < threshold
                     and app._foreground_wants_typed_injection()
                     and not explicit_paste)
    typed_reason = 'explicit_type_request' if explicit_type else 'under_paste_min_chars'
    if target_guard is not None:
        send_text = type_text_unicode_fn

        def type_text_unicode_fn(value, **options):
            if not target_guard():
                from samsara.typed_dispatch import TypedDispatch
                return TypedDispatch(0, len(value) * 2, 'target_changed')
            return send_text(value, **options)

    _typed_failed = False
    if _typed_wanted:
        typed_result = typed_delivery.try_typing(app, text, typed_reason, before_paste,
                                                  type_text_unicode_fn, get_foreground_hwnd_fn, _result,
                                                  check_privacy=check_privacy)
        if typed_result is not None:
            return typed_result
        if explicit_type:
            recovery.fail("Typing failed. Draft kept; clipboard unchanged.")
            return _result(False, False, reason='typing_failed')
        logger.warning(
            "[TYPE] Typed injection failed; falling back to clipboard paste"
        )
        _typed_failed = True
        flight_recorder.record(
            'inject', path='typed', why=typed_reason,
            target_process=app._flight_foreground_process_name(),
            chars=len(text), result='failed_falling_back_to_clipboard',
        )

    # Finished buffered text with a formatted copy gets the same guarded
    # transaction as Hold. Streaming partials cannot ask about clipboard loss.
    rich_source = None
    if (not clipboard_only and (ordinary_hold or return_delivery_confirmation)
            and feedback != 'silent' and attempt is not None and attempt.mode == 'normal'):
        rich_source = rich_text_source(clipboard)
        fenced = fenced or rich_source is not None

    def _capture_target_before_paste(*, typing=False):
        """Compose the caller's focus guard with undo-target capture.

        paste_with_preservation invokes this immediately before Ctrl+V,
        after its clipboard preparation delay. Capturing here avoids
        remembering whichever window happened to be foreground earlier
        when the transcription worker began.
        """
        # UIA may be slow. Run the caller's focus guard AFTER that read,
        # immediately before the original native target-capture seam.
        # Clipboard-only clients (agent typing) own a bounded delivery
        # deadline and request no readback receipt. Do not spend that budget
        # starting UIA before their final focus/cancellation guard.
        hwnd = get_foreground_hwnd_fn() if typing else None
        if not clipboard_only:
            paste_target['proof'] = (delivery_verify.typed_snapshot(hwnd, prefer_value=True)
                                     if typing else delivery_verify.snapshot())
        if ((before_paste is not None and not before_paste())
                or (typing and get_foreground_hwnd_fn() != hwnd)):
            paste_target['abort'] = 'target_changed'
            return False
        if selected_history and not typing:
            # The focused field can change inside the same window during this read.
            app._unit_before = _editor_snapshot()
        if not check_privacy():
            paste_target['abort'] = 'privacy_refused'
            return False
        paste_target['hwnd'] = hwnd if typing else get_foreground_hwnd_fn()
        if not typing and not selected_history:
            app._unit_before = _editor_snapshot()
        return True

    fallback = {'report': None, 'reason': None}

    def _typed_fallback_without_clipboard(hold_guard=None):
        # 986: the allowlist chooses typed-first delivery, not whether a full
        # clipboard may prevent dictation. Do not repeat a failed typing try.
        if (_typed_failed or fallback['reason'] is not None
                or (hold_guard is not None and not hold_guard())
                or not _capture_target_before_paste(typing=True)):
            return False
        options = {'key_interval': 0.05} if app._foreground_wants_typed_injection() else {}
        if hold_guard is not None and not hold_guard():
            return False
        backup_refused = hold_guard is not None or (attempt is not None and attempt.backup_failed)
        reason = ('clipboard_backup_unavailable' if backup_refused
                  else 'clipboard_not_ready')
        fallback['reason'] = reason
        logger.warning('[DELIVERY] route=typed_fallback reason=%s chars=%d', reason, len(text))
        fallback['report'] = typed_delivery.fallback_readback(
            text, paste_target['proof'], paste_target['hwnd'], type_text_unicode_fn, **options)
        readback, _ = fallback['report']
        return readback is not None and readback.status == 'arrived'

    # Keep one clipboard implementation. The centralized path captures
    # the clipboard sequence number immediately after Samsara's copy, so
    # an unrelated copy made during the paste window is never overwritten
    # by restoring our stale snapshot.
    if fenced:
        paste_target['hwnd'] = get_foreground_hwnd_fn()
        native_target = clipboard._paste_target() if rich_source or ordinary_hold and not clipboard_only else None

        def staging_guard():
            if ((before_paste is not None and not before_paste())
                    or get_foreground_hwnd_fn() != paste_target['hwnd']
                    or (rich_source and not clipboard._paste_target_matches(native_target))):
                paste_target['abort'] = 'target_changed'
                return False
            return True

        def capture_before_dispatch():
            if not clipboard_only:
                paste_target['proof'] = delivery_verify.snapshot()
            app._unit_before = _editor_snapshot()
            # Streaming previously checked privacy at dispatch. Preserve that
            # check when moving it onto the fenced clipboard route: focus can
            # move to another field within the same window during preparation.
            if streaming_final and not check_privacy():
                paste_target['abort'] = 'privacy_refused'
                return False
            return staging_guard()

        if not staging_guard():
            return _result(False, False, reason='target_changed')
        if not check_privacy():
            return _result(False, False, reason='privacy_refused')
        receipt = {"outcome": DeliveryOutcome.SENT}
        paste_ok = paste_with_preservation_fn(
            text,
            paste_delay=CLIPBOARD_PASTE_DELAY,
            restore_delay=delay,
            clipboard_fence=True,
            before_stage=staging_guard,
            before_paste=capture_before_dispatch,
            # Retain the keyword for existing injected delivery callables.
            incomplete_snapshot_fallback=None,
            delivery_observer=lambda outcome: receipt.update(outcome=outcome),
            **({'rich_source': rich_source} if rich_source else {}),
        )
        if not rich_source and native_target and isinstance(paste_ok, Unsaveable) and paste_ok.preflight_refusal:
            def hold_guard():
                return (native_target[0] == paste_target['hwnd'] and staging_guard()
                        and clipboard._paste_target_matches(native_target))

            try:
                # A failed or timed-out helper may report no formats at all.
                if has_image_format(clipboard):
                    _typed_fallback_without_clipboard(hold_guard)
            except Exception:
                # An exception after admission does not establish zero input.
                logger.warning('[TYPE] Hold fallback did not complete')
    else:
        receipt = {"outcome": DeliveryOutcome.SENT}
        stage_guard = {'before_stage': before_paste} if target is not None else {}
        if selected_history:
            stage_guard['before_stage'] = check_privacy
        paste_ok = paste_with_preservation_fn(
            text,
            paste_delay=CLIPBOARD_PASTE_DELAY,
            restore_delay=delay,
            before_paste=_capture_target_before_paste,
            incomplete_snapshot_fallback=None if explicit_paste else _typed_fallback_without_clipboard,
            delivery_observer=lambda outcome: receipt.update(outcome=outcome),
            **stage_guard,
        )

    if not paste_ok and target_guard is not None and not fallback['reason']:
        # The fenced transport can refuse before invoking its callbacks.
        if not target_guard():
            return _result(False, False)
    if fallback['reason'] is not None:
        # A fallback may have inserted some words even if the sender threw.
        readback, typed = fallback['report'] or (delivery_verify.TypedReadback('not verifiable'), None)
        # Keep the original refusal feedback when the sender accepted no input.
        if not isinstance(paste_ok, Unsaveable) or (ordinary_hold and readback is not None):
            return typed_delivery.finish_fallback(app, text, paste_target['proof'], paste_target['hwnd'],
                                                  readback, typed, fallback['reason'], _result)
    if isinstance(paste_ok, Unsaveable):
        if target is not None and target.reason:
            return _result(False, False)
        refused = _result(False, False, paste_ok, reason=paste_ok.kind.value)
        # A generic False can follow partial input or an exception after dispatch.
        # Only the explicit fenced refusal proves no paste was sent here.
        if streaming_final and not rich_source and not _typed_failed and fallback['reason'] is None:
            from samsara.dictation_history import note_clipboard_refusal
            note_clipboard_refusal(streaming_session, text)
        if rich_source and paste_ok.preflight_refusal and native_target:
            from samsara.dictation_history import recover_delivery
            recover_delivery(app, text)
            _offer_clipboard_replacement(
                app, text, rich_source, staging_guard, attempt, ordinary_hold,
            )
        return refused
    outcome = DeliveryOutcome.NOT_SENT if fenced and not paste_ok else receipt["outcome"]
    # Accept existing boolean observers while the native seam uses three states.
    if isinstance(outcome, bool):
        outcome = DeliveryOutcome.CONFIRMED if outcome else DeliveryOutcome.UNVERIFIED
    if ((paste_ok or not fenced) and _verdict is not None
                                         and not getattr(_verdict, 'confirmed_ok', False)):
        outcome = DeliveryOutcome.UNVERIFIED
    delivery_confirmed = outcome == DeliveryOutcome.CONFIRMED
    readback_unit = None
    verified = (delivery_verify.verified_snapshot(paste_target['proof'], text, paste_target['hwnd'])
                if paste_ok and getattr(_verdict, 'confirmed_ok', False) else None)
    app._last_delivery = (verified, text) if verified is not None else None
    if paste_ok and not delivery_confirmed and verified is not None:
        delivery_confirmed = True
        if verified[1]:  # UIA receipts stay read-only; native undo eligibility is unchanged.
            readback_unit = delivery_verify.ReadbackUnit(paste_target['proof'][0], verified[0], text)
        if delivery_confirmed:
            outcome = DeliveryOutcome.CONFIRMED
            logger.info('[PASTE] Delivery verified by exact text/caret readback chars=%d', len(text))
    if paste_ok and delivery_confirmed:
        app._record_undoable_paste(
            text, target_hwnd=paste_target['hwnd'],
        )
        app.adaptive_learner.record_transcription(text)
        if readback_unit is not None:
            app._undo_unit = readback_unit
        logger.info(
            "[PASTE] Message delivery confirmed chars=%d hwnd=%r",
            len(text), get_foreground_hwnd_fn(),
        )
    elif paste_ok:
        if outcome == DeliveryOutcome.UNVERIFIED:
            logger.warning('[PASTE] Sent without target acknowledgement; text recoverable in History')
        _arm_undo_after_paste(app, text, paste_target['hwnd'], get_foreground_hwnd_fn)
    else:
        logger.error("[PASTE] Ctrl+V delivery failed; text retained by caller when possible")
    route = 'clipboard'
    route_reason = 'typed_failed' if _typed_failed else 'normal_dictation'
    logger.info('[DELIVERY] route=%s reason=%s chars=%d sent=%s confirmed=%s',
                route, route_reason, len(text), paste_ok, delivery_confirmed)
    flight_recorder.record(
        'inject', path=route, why=route_reason,
        target_process=app._flight_foreground_process_name(),
        chars=len(text), result=('sent_unverified' if outcome == DeliveryOutcome.UNVERIFIED else 'ok') if paste_ok else 'failed',
    )
    return _result(paste_ok, delivery_confirmed, outcome,
                   paste_target.get('abort') if not paste_ok else None)


def _arm_undo_after_paste(app, text, target_hwnd, get_foreground_hwnd_fn):
    """Arm native undo for a stable editor target, without confirming delivery."""
    if not target_hwnd:
        reason = 'no target window'
    elif get_foreground_hwnd_fn() != target_hwnd:
        reason = 'foreground changed'
    elif (flight_foreground_process_name() or '').lower() in _UNDO_TERMINAL_PROCESSES:
        reason = 'terminal'
    else:
        app._record_undoable_paste(text, target_hwnd=target_hwnd)
        return
    logger.info('[PASTE] undo not armed: %s', reason)


def show_delivery_result(app, sent, outcome, *, feedback=True):
    """Shared Full/Compact outcome, based on receipt rather than API acceptance."""
    # False suppresses success only; streaming partials suppress all feedback.
    if feedback == 'silent':
        return sent
    if isinstance(outcome, bool):
        outcome = DeliveryOutcome.CONFIRMED if outcome else DeliveryOutcome.UNVERIFIED
    attempt = recovery.current_attempt()
    # 986/1167s: one clipboard-loss message replaces the delivery chip and
    # the success sound/flash, so nothing green or audible masks the loss.
    if attempt is not None and attempt.mode == RICH_TEXT_CONSENT and attempt.replaced and not sent:
        if callable(show := getattr(app, '_show_outcome_chip', None)):
            # PLACEHOLDER COPY (1499)
            show("Clipboard replaced. Text wasn't inserted. Your words are kept in Samsara.", 'error')
        return sent
    loss = (None if attempt is not None and attempt.mode == RICH_TEXT_CONSENT
            else recovery.loss_message(attempt, sent, outcome))
    if loss is not None:
        if callable(show := getattr(app, '_show_outcome_chip', None)):
            show(*loss)
        return sent
    if sent and outcome in (DeliveryOutcome.CONFIRMED, DeliveryOutcome.SENT):
        if not feedback:
            return sent
        if callable(sound := getattr(app, 'play_sound', None)):
            sound('success')
        indicator = getattr(app, 'listening_indicator', None)
        if indicator is not None and callable(flash := getattr(indicator, 'flash_success', None)):
            app._schedule_ui(flash)
        if callable(show := getattr(app, '_show_outcome_chip', None)):
            show('typed', 'success', 900)
    elif sent:
        if callable(show := getattr(app, '_show_outcome_chip', None)):
            show(UNVERIFIED_DELIVERY, 'warning')
    else:
        if callable(show := getattr(app, '_show_outcome_chip', None)):
            show(CLIPBOARD_FAILED_DELIVERY if attempt is not None and attempt.backup_failed
                 else FAILED_DELIVERY, 'error')
    return sent


def remember_unconfirmed(app, text, sent, confirmed, outcome):
    """Memory-only offer for Paste again; no automatic second insertion."""
    app._unconfirmed_delivery_text = text if sent and not confirmed else ''
    hook = getattr(app, '_on_unconfirmed_delivery', None)
    if sent and not confirmed and callable(hook):
        try:
            hook(text, outcome)
        except Exception:
            logger.warning('[DELIVERY] unconfirmed offer unavailable')


def _recover_typed_delivery(app, text, feedback):
    from samsara.dictation_history import recover_delivery
    saved = recover_delivery(app, text, save=feedback != 'silent')
    if feedback != 'silent' and callable(show := getattr(app, '_show_outcome_chip', None)):
        show(TYPED_RECOVERY_WARNING if saved else TYPED_UNCONFIRMED_WARNING, 'warning')
    return saved


def _show_admin_refusal(app, text, *, update_hold_status=False):
    from samsara import dictation_history

    entry_id = dictation_history.entry_for(app)
    store = getattr(app, 'history_db', None)
    saved = False
    if store is not None and entry_id is not None:
        try:
            rows = store.recent_windowed(entry_type='dictation', limit=1, before_id=entry_id + 1)
            saved = bool(rows and rows[0]['id'] == entry_id and rows[0]['display_text'].strip() == text.strip())
            if update_hold_status and rows and rows[0]['id'] == entry_id:
                store.update_status(entry_id, 'failed')
        except Exception:
            logger.warning('[HISTORY] Could not confirm the Administrator refusal entry')
    play = getattr(app, '_play_window_locked', None)
    if callable(play):
        play()
    with dictation_history.bind_entry(app, entry_id if saved else None):
        app._show_outcome_chip(ADMIN_HISTORY_NOTICE if saved else ADMIN_REFUSAL, 'error', ADMIN_NOTICE_MS)


def refuse_elevated_hold(app, text, raw, audio_duration, foreground, target_hwnd):
    """Retain a Hold take refused before delivery preparation begins."""
    target = _DictationTarget(app, target_hwnd)
    target.allows_input(foreground)
    if target.reason != ELEVATED_TARGET:
        return False
    app.add_to_history(text.strip(), is_command=False)
    app._log_history(raw_text=raw, display_text=text.strip(), mode='hold',
                     duration_ms=int(audio_duration * 1000), status='failed', entry_type='dictation')
    _show_admin_refusal(app, text)
    return True


def deliver_wake_dictation(app, text, foreground):
    """Keep the first primer and subsequent delivery on the same wake target."""
    profile = getattr(app, '_wake_profile_active', False)
    hwnd = getattr(app, '_wake_session_target_hwnd', None) if profile else None
    with _guard_dictation(app, hwnd) as target:
        if not profile:
            sent = app._paste_preserving_clipboard(text)
        else:
            process = getattr(app, '_wake_session_target_process', '')
            if ((process and app._foreground_process_name() != process)
                    or (hwnd and foreground() != hwnd)):
                target.allows_input(foreground)
                return False, target.reason
            if getattr(app, '_wake_session_first_chunk', True):
                sent = app._deliver_text_to_focused_editor(text)
                if sent:
                    app._wake_session_first_chunk = False
            else:
                sent = app._paste_preserving_clipboard(
                    ' ' + text, before_paste=(lambda: foreground() == hwnd) if hwnd else None)
        return sent, target.reason


def finish_failed_wake(app, text, raw, reason):
    prior = getattr(app, '_wake_session_delivery_failed', False) if app.app_state == 'wake_session' else False
    if app.app_state == 'wake_session':
        app._wake_session_delivery_failed = prior or reason or True
        app.wake_dictation_buffer.append(text.strip())
        app._wake_failed_draft = ' '.join(app.wake_dictation_buffer)
    elevated = reason == ELEVATED_TARGET or prior == ELEVATED_TARGET
    if not elevated:
        app.play_sound('error')
    retain_failed_dictation(app, text, raw, elevated=elevated, announce=prior != ELEVATED_TARGET)
    return False


def retain_failed_dictation(app, text, raw, *, elevated=False, announce=True):
    """Keep wake dictation in History too, before reporting failed delivery."""
    from samsara.dictation_history import recovered_delivery
    if not elevated and recovered_delivery(app, text):
        return
    app.add_to_history(text, is_command=False)
    app._log_history(raw_text=raw, display_text=text, mode='wake',
                     status='failed', entry_type='dictation')
    if elevated:
        if announce:
            _show_admin_refusal(app, text)
        return
    if callable(show := getattr(app, '_show_outcome_chip', None)):
        # PLACEHOLDER COPY (986)
        show(FAILED_DELIVERY if getattr(app, 'config', {}).get('auto_paste', True)
             else 'Auto-paste off. Copy your words from History.', 'error')


def deliver_text_to_focused_editor(app, text):
    """Remove the wake focus primer, then deliver text through the app seam."""
    import pyautogui

    target = _dictation_target.get()
    if target is None or target.app is not app:
        target = _DictationTarget(app, getattr(app, '_wake_session_target_hwnd', None))
    if not target.allows_input(_get_foreground_hwnd):
        return False
    # backspace removes focus-primer char; assumes empty input box at session start
    pyautogui.press('x')
    time.sleep(_WAKE_PRIMER_DELAY)
    if not target.allows_input(_get_foreground_hwnd):
        return False
    pyautogui.press('backspace')
    time.sleep(_WAKE_PRIMER_DELAY)
    if not target.allows_input(_get_foreground_hwnd):
        return False
    return app._paste_preserving_clipboard(
        text, before_paste=lambda: _get_foreground_hwnd() == target.hwnd)


def record_undoable_paste(
    app,
    text,
    target_hwnd=_UNDO_TARGET_UNSET,
    *,
    get_foreground_hwnd_fn=_get_foreground_hwnd,
    readback_unit=None,
):
    """Remember a paste and the exact window eligible for native undo."""
    app._last_dictation_text = text
    app._undo_unit = readback_unit if readback_unit is not None else DictationUnit.capture(
        getattr(app, '_unit_before', None), _editor_snapshot(), text)
    app._unit_before = None
    app._redo_unit = None
    app._last_dictation_length = len(text)
    app._last_dictation_hwnd = (
        get_foreground_hwnd_fn()
        if target_hwnd is _UNDO_TARGET_UNSET else target_hwnd
    )
    app._arm_undo_timer()


def arm_undo_timer(app):
    """Start a fresh expiry timer; cancel any existing one."""
    if app._undo_timer is not None:
        app._undo_timer.cancel()
    app._undo_timer = thread_registry.timer(
        "dictation.undo_expiry", app._UNDO_EXPIRY_SECONDS,
        app._clear_undo, daemon=True)


def clear_undo(app):
    """Drop undo state (called on expiry or after a successful undo)."""
    app._last_dictation_text = None
    app._last_dictation_length = 0
    app._last_dictation_hwnd = None
    app._undo_unit = None
    app._redo_unit = None
    if app._undo_timer is not None:
        app._undo_timer.cancel()
        app._undo_timer = None


def undo_last_dictation(app, *, get_foreground_hwnd_fn=_get_foreground_hwnd):
    """Undo the last paste through the target application's undo stack."""
    import pyautogui

    if not app._last_dictation_text:
        logger.info("[UNDO] Nothing to undo")
        app.play_sound("error")
        if callable(getattr(app, '_show_outcome_chip', None)):
            app._show_outcome_chip('Nothing to undo', 'error')
        return False

    target_hwnd = getattr(app, '_last_dictation_hwnd', None)
    current_hwnd = get_foreground_hwnd_fn()
    if target_hwnd is None or current_hwnd != target_hwnd:
        logger.warning(
            "[UNDO] Refused: paste window is not foreground "
            "(target_hwnd=%r current_hwnd=%r)",
            target_hwnd, current_hwnd,
        )
        app.play_sound("error")
        if callable(getattr(app, '_show_outcome_chip', None)):
            app._show_outcome_chip('Undo: go back to where it was typed', 'error')
        return False

    # Real delivery always installs this field, including a failed proof.
    # Legacy embedders without receipts retain their native-undo interface.
    if hasattr(app, '_undo_unit'):
        unit = app._undo_unit
        if unit is None or not unit.change():
            app.play_sound('error')
            if callable(getattr(app, '_show_outcome_chip', None)):
                app._show_outcome_chip('Cannot undo safely here', 'error')
            return False
        app._clear_undo()
        app._redo_unit = unit
        app._arm_undo_timer()
        app.play_sound('success')
        if callable(getattr(app, '_show_outcome_chip', None)):
            app._show_outcome_chip('Undone', 'success')
        return True

    text = app._last_dictation_text
    try:
        pyautogui.hotkey('ctrl', 'z')
    except Exception as exc:
        safe_exception(logger, "[UNDO] Ctrl+Z injection failed: %s", describe_text(exc))
        app.play_sound("error")
        return False

    logger.info(f"[UNDO] Native Ctrl+Z sent for: {describe_text(text)}")
    app.play_sound("success")
    app._clear_undo()
    if callable(getattr(app, '_show_outcome_chip', None)):
        app._show_outcome_chip(f'Undid: {text[:40]}', 'success')
    return True


def redo_last_dictation(app):
    """Restore only Samsara's last verified removed unit, never Ctrl+Y."""
    unit = getattr(app, '_redo_unit', None)
    if unit is None or not unit.change(redo=True):
        app.play_sound('error')
        app._show_outcome_chip('Cannot redo safely here', 'error')
        return False
    app._redo_unit = None
    app._undo_unit = unit
    app._last_dictation_text = unit.text
    app._last_dictation_length = len(unit.text)
    app._last_dictation_hwnd = unit.after[0]
    app._arm_undo_timer()
    app.play_sound('success')
    app._show_outcome_chip('Redone', 'success')
    return True
