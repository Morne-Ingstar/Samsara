"""1172: serialize native typing while Qt continues servicing its events.

Only native input runs on the worker. The synchronous receipt returns to the
original caller through a local Qt event loop, so session transactions and
undo/feedback stay on their owning thread. Admission stays closed throughout
that transaction: a reentrant delivery cancels it and is refused, leaving the
newer words with the caller's existing History/draft recovery path.
"""
from contextvars import ContextVar
import logging
import threading

from samsara.runtime import thread_registry


_scope = ContextVar('typed_delivery_scope', default=None)
expected_window = ContextVar('typed_delivery_window', default=None)
_state_lock = threading.Lock()
_native_lane = threading.Lock()
_jobs = set()
# PLACEHOLDER COPY (1304r)
TYPING_STATUS = 'Typing your words — Esc to stop'


def send_to_window(send, text, hwnd, **kwargs):
    token = expected_window.set(hwnd)
    try:
        return send(text, **kwargs)
    finally:
        expected_window.reset(token)


def stop_reason(receipt):
    from samsara.typed_dispatch import TypedDispatch

    if not isinstance(receipt, TypedDispatch):
        return None  # Legacy injected typers return booleans.
    if receipt.state == 'partial':
        return 'partial'
    if receipt.reason in ('target_changed', 'cancelled', 'modifiers_held', 'unsafe_newline'):
        return receipt.reason
    return None


def try_typing(app, text, reason, guard, send, foreground, result):
    """Return a result for a completed or stopped try, or None if paste may run."""
    from samsara import delivery_verify, flight_recorder
    from samsara.recent_privacy import before_delivery

    def record(outcome):
        flight_recorder.record('inject', path='typed', why=reason,
                               target_process=app._flight_foreground_process_name(),
                               chars=len(text), result=outcome)

    if guard is not None and not guard():
        record('cancelled_target_changed')
        return result(False, False, reason='target_changed')
    hwnd = foreground()
    before = delivery_verify.typed_snapshot(hwnd)
    if foreground() != hwnd or (guard is not None and not guard()):
        return result(False, False, reason='target_changed')
    if not before_delivery(app, text):
        return result(False, False, reason='privacy_refused')
    logging.getLogger('Samsara').info('[DELIVERY] route=typed reason=%s chars=%d', reason, len(text))
    receipt = send_to_window(send, text, hwnd)
    stopped = stop_reason(receipt)
    if stopped == 'partial':
        return partial_result(app, text, receipt, result)
    if stopped is not None:
        record(stopped)
        return result(False, False, reason=stopped)
    if receipt:
        record('dispatched')
        return finish_readback(app, text, before, hwnd, result)
    return None


def partial_result(app, text, receipt, result, *, path='typed'):
    """A dispatched prefix stays recoverable in History without a retry."""
    from samsara import flight_recorder
    from samsara.paste import DeliveryOutcome, DeliveryResult

    logging.getLogger('Samsara').warning('[TYPE] Typing stopped after %d/%d characters (%s)',
                                         receipt.characters, receipt.total_characters,
                                         receipt.reason or 'unknown')
    flight_recorder.record('inject', path=path, why='partial_dispatch',
                           target_process=app._flight_foreground_process_name(),
                           chars=len(text), result='partial_unverified')
    delivered = result(True, False, DeliveryOutcome.UNVERIFIED, reason='typed_partial')
    if isinstance(delivered, DeliveryResult):
        delivered.dispatch = 'partial'
        delivered.characters = receipt.characters
    return delivered


def fallback_readback(text, before, hwnd, send, **options):
    """Verify one attempt unless the sender confirms zero input."""
    from samsara import delivery_verify
    from samsara.typed_dispatch import READBACK_CHECKPOINT, TypedDispatch

    prefix = text.replace('\r\n', '\n').replace('\r', '\n')[:READBACK_CHECKPOINT]
    short = None
    source = 'none'
    if before is not None:
        source = 'native' if before[1] else 'value' if before[0][3] is None else 'text'
    log = logging.getLogger('Samsara')

    def checkpoint():
        nonlocal short
        sample = delivery_verify.typed_readback(before, prefix, hwnd)
        log.info('[TYPE] Checkpoint source=%s status=%s observed_chars=%s',
                 source, sample.status, sample.characters)
        if sample.characters is not None and sample.characters * 2 < len(prefix):
            short = sample
        return short is not None

    if before is not None and before[0][0] == hwnd:
        options['checkpoint'] = checkpoint
    receipt = send_to_window(send, text, hwnd, **options)
    if receipt is False or (isinstance(receipt, TypedDispatch) and receipt.state == 'none'):
        return None, receipt  # The original clipboard refusal still owns recovery.
    if isinstance(receipt, TypedDispatch) and receipt.reason == 'readback_short':
        readback = short
    else:
        readback = delivery_verify.typed_readback(before, text, hwnd)
        if not receipt and readback.status == 'arrived':
            # A cancelled or incomplete transport cannot establish the source
            # of an otherwise matching edit, including one made by the user.
            readback = delivery_verify.TypedReadback('not verifiable')
    log.info('[TYPE] Fallback source=%s observed_chars=%s', source, readback.characters)
    return readback, receipt


def finish_fallback(app, text, before, hwnd, readback, receipt, why, result):
    from samsara import flight_recorder
    from samsara.clipboard import DeliveryOutcome
    from samsara.paste import DeliveryResult
    from samsara.typed_dispatch import TypedDispatch

    outcome = DeliveryOutcome.NOT_SENT if readback is None else {
        'arrived': DeliveryOutcome.CONFIRMED,
        'mismatch': DeliveryOutcome.TYPED_NOT_ARRIVED,
        'not verifiable': DeliveryOutcome.TYPED_NOT_VERIFIABLE,
    }[readback.status]
    flight_recorder.record('inject', path='typed_fallback', why=why,
                           target_process=app._flight_foreground_process_name(),
                           chars=len(text), result=outcome.value)
    reason = getattr(receipt, 'reason', None) or outcome.value
    if readback is None:
        return result(False, False, outcome, reason=reason)
    delivered = finish_readback(app, text, before, hwnd, result, readback=readback,
                                outcome=outcome, reason=reason)
    if isinstance(delivered, DeliveryResult) and isinstance(receipt, TypedDispatch):
        delivered.characters = receipt.characters
        if receipt.state == 'partial':
            delivered.dispatch = 'partial'
    return delivered


def finish_readback(app, text, before, hwnd, result, *, readback=None, outcome=None, reason=None):
    """Report arrival and reuse exact proof for selection and native undo."""
    from samsara import delivery_verify
    from samsara.paste import DeliveryOutcome, DeliveryResult, record_undoable_paste

    if readback is None:
        readback = delivery_verify.typed_readback(before, text, hwnd)
    status = (f'mismatch at {readback.mismatch_at}' if readback.mismatch_at is not None
              else readback.status)
    logging.getLogger('Samsara').info('[TYPE] Readback %s chars=%d', status, len(text))
    confirmed = readback.status == 'arrived'
    if confirmed:
        if readback.exact is not None:
            app._last_delivery = (readback.exact, text)
            if readback.exact[1]:
                unit = delivery_verify.ReadbackUnit(before[0], readback.exact[0], text)
                record_undoable_paste(app, text, target_hwnd=hwnd, readback_unit=unit)
        app.adaptive_learner.record_transcription(text)
    if outcome is None:
        outcome = DeliveryOutcome.CONFIRMED if confirmed else DeliveryOutcome.UNVERIFIED
        delivered = result(True, confirmed, outcome)
    else:
        delivered = result(confirmed, confirmed, outcome, reason=None if confirmed else reason)
    if isinstance(delivered, DeliveryResult):
        delivered.readback = status
    return delivered


def cancel(app):
    """Cancel this app's active delivery without waiting for Qt or the worker."""
    with _state_lock:
        event = getattr(app, '_typed_delivery_cancel', None)
        if event is not None:
            event.set()


def _cancel_all():
    with _state_lock:
        for event in _jobs:
            event.set()


thread_registry.on_shutdown(_cancel_all)


def deliver(fn, app, text, **kwargs):
    """Keep one entire paste/typing transaction per app, including receipts."""
    with _state_lock:
        active = getattr(app, '_typed_delivery_cancel', None)
        if active is not None:
            active.set()
            if kwargs.get('return_delivery_confirmation'):
                from samsara.paste import DeliveryResult
                from samsara.clipboard import DeliveryOutcome
                return DeliveryResult(False, False, DeliveryOutcome.UNVERIFIED)
            return False
        cancelled = threading.Event()
        app._typed_delivery_cancel = cancelled
    token = _scope.set((cancelled, app if kwargs.get('feedback') != 'silent' else None))
    try:
        # Also fence clipboard delivery if Stop arrived during preparation.
        guard = kwargs.get('before_paste')
        kwargs['before_paste'] = lambda: not cancelled.is_set() and (guard is None or guard())
        return fn(app, text, **kwargs)
    finally:
        _scope.reset(token)
        with _state_lock:
            app._typed_delivery_cancel = None


def _show_typing(app, active):
    indicator = getattr(app, 'listening_indicator', None)
    if not callable(getattr(type(indicator), 'show_feedback', None)):
        return
    if active:
        from samsara.live_surface.feedback import Feedback, FeedbackKind, FeedbackPurpose
        message = Feedback(FeedbackKind.RUNNING, FeedbackPurpose.RUNNING, 'typing')
        app._schedule_ui(indicator.show_feedback, TYPING_STATUS, 'running', None, message)
    else:
        app._schedule_ui(indicator.clear_feedback, 'typing')


def run_paced(operation):
    """Run native input in one shared lane; Qt callers await a queued receipt.

    Non-Qt callers already run outside the display thread and use the same
    serialization/cancellation boundary directly. No application is started.
    A Qt shutdown returns None (unknown dispatch), never a successful receipt.
    """
    from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QThread, Qt, Signal, Slot
    app = QCoreApplication.instance()
    scope = _scope.get()
    cancelled, host = scope if scope is not None else (threading.Event(), None)
    with _state_lock:
        _jobs.add(cancelled)

    def execute():
        try:
            with _native_lane:
                _show_typing(host, True)
                try:
                    return operation(cancelled)
                finally:
                    _show_typing(host, False)
        finally:
            with _state_lock:
                _jobs.discard(cancelled)

    if app is None or QThread.currentThread() != app.thread():
        return execute()

    loop = QEventLoop()

    class Reply(QObject):
        ready = Signal(object)

        def __init__(self):
            super().__init__()
            self.result = None
            self.error = None

        @Slot(object)
        def receive(self, outcome):
            self.result, self.error = outcome
            loop.quit()

    reply = Reply()
    reply.ready.connect(reply.receive, Qt.ConnectionType.QueuedConnection)

    def shutdown():
        cancelled.set()
        loop.quit()

    app.aboutToQuit.connect(shutdown)

    def worker():
        try:
            outcome = (execute(), None)
        except Exception as exc:
            outcome = (None, exc)
        reply.ready.emit(outcome)

    try:
        thread_registry.spawn('typing.native_pairs', worker)
        loop.exec()
        if reply.error is not None:
            raise reply.error
        return reply.result
    finally:
        app.aboutToQuit.disconnect(shutdown)
