"""Entry-bound History links for dictation results; never persist retry PCM."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import logging
import threading

_state = threading.local()


@dataclass
class _Capture:
    app: object
    entry_id: int | None = None
    slot: object = None
    retry: bool = False
    streaming_row: tuple | None = None
    refused_session: object = None


@contextmanager
def capture_history(app, slot=None):
    """Share one take's row across its capture writer and retry feedback."""
    previous = getattr(_state, 'capture', None)
    _state.capture = _Capture(app, getattr(slot, 'history_entry_id', None), slot, slot is not None)
    try:
        yield
    finally:
        _state.capture = previous


def write_entry(app, **fields):
    """Called after privacy filtering; reuse only an explicitly scoped take."""
    capture = getattr(_state, 'capture', None)
    if capture and capture.app is app and fields.get('entry_type', 'dictation') == 'dictation':
        if capture.retry and capture.entry_id:
            fields['entry_id'] = capture.entry_id
        store = app.history_db
        entry_id = store.add(**fields)
        if fields.get('mode') == 'streaming' and fields.get('status') == 'success' and entry_id:
            capture.streaming_row = (store, entry_id)
        else:
            capture.streaming_row = None
        capture.refused_session = None
        if entry_id is not None:
            capture.entry_id = entry_id
        if capture.slot is not None and entry_id is not None:
            capture.slot.history_entry_id = entry_id
        return entry_id
    return app.history_db.add(**fields)


def note_clipboard_refusal(session, text):
    """Bind only a transport refusal to the row actually written for this take."""
    capture = getattr(_state, 'capture', None)
    delivery = getattr(_state, 'delivery', None)
    if (capture and capture.app is session.app and capture.streaming_row and delivery
            and delivery.app is session.app and delivery.entry_id == capture.streaming_row[1]
            and delivery.generation == _generation(session.app) and delivery.fingerprint == _fingerprint(text)):
        capture.refused_session = session


def reconcile_parked_refusal(session, manager, text):
    capture = getattr(_state, 'capture', None)
    if not capture or capture.refused_session is not session:
        return
    capture.refused_session = None
    store, row_id = capture.streaming_row
    try:
        if (store is session.app.history_db and manager.has_parked_hold
                and manager.draft_document.text == text
                and store.mark_stream_recovered(row_id, text.strip())):
            session.app._notify_main_window('')
    except Exception:
        logging.getLogger('Samsara').warning('[HISTORY] Could not refresh parked delivery status')


@dataclass
class _Entry:
    app: object
    entry_id: int | None = None
    fingerprint: bytes = b''
    used: bool = False
    generation: int = 0
    typed_recovery: bool = False

    def __call__(self):
        open_entry(self.app, self.entry_id)


def _fingerprint(text):
    return sha256(str(text or '').strip().encode()).digest()


def _generation(app):
    value = getattr(app, '_history_capture_generation', 0)
    return value if isinstance(value, int) else 0


def fence_capture(app):
    app._history_capture_generation = _generation(app) + 1


def remember_entry(app, entry_id, text=''):
    if isinstance(entry_id, int) and entry_id > 0:
        fingerprint = _fingerprint(text)
        generation = _generation(app)
        _state.last = _Entry(app, entry_id, fingerprint, generation=generation)
        pending = getattr(_state, 'delivery', None)
        if (pending and pending.app is app and pending.entry_id is None
                and pending.generation == generation and pending.fingerprint == fingerprint):
            pending.entry_id = entry_id
            _state.last.used = True


def entry_for(app):
    saved = getattr(_state, 'last', None)
    return saved.entry_id if saved and saved.app is app else None


def prepare_delivery(app, text):
    """History may be written immediately before OR after delivery feedback."""
    fingerprint = _fingerprint(text)
    previous = getattr(_state, 'last', None)
    generation = _generation(app)
    if (previous and previous.app is app and not previous.used
            and previous.generation == generation and previous.fingerprint == fingerprint):
        previous.used = True
        target = _Entry(app, previous.entry_id, fingerprint, True, generation)
    else:
        target = _Entry(app, fingerprint=fingerprint, used=True, generation=generation)
    _state.delivery = target


def recover_delivery(app, text, *, save=True):
    """Reuse the current take's History row, or save a take with no prior row."""
    from samsara import recent_privacy

    delivery = _state.delivery
    delivery.typed_recovery = True
    if not save:
        return False  # The streaming final saves the full take.
    try:
        if delivery.entry_id is not None and (store := getattr(app, 'history_db', None)) is not None:
            store.update_status(delivery.entry_id, 'recovered')
        elif delivery.entry_id is None and callable(write := getattr(app, '_log_history', None)):
            write(raw_text=text, display_text=text.strip(), status='recovered', entry_type='dictation')
    except Exception:
        logging.getLogger('Samsara').warning('[HISTORY] Could not save the typed recovery')
        return False
    _, target = getattr(app, '_recent_delivery_privacy', (None, recent_privacy.TargetPrivacy()))
    return delivery.entry_id is not None and not recent_privacy.withhold_history(
        target.reason, recent_privacy.store_unverified_text(app))


def recovered_delivery(app, text):
    delivery = getattr(_state, 'delivery', None)
    return (delivery is not None and delivery.app is app and delivery.typed_recovery
            and delivery.generation == _generation(app) and delivery.fingerprint == _fingerprint(text))


def link_for(app, label):
    bound = getattr(_state, 'bound', None)
    if 'History' not in label:
        return None
    if bound and bound[0] is app:
        return _Entry(app, bound[1]) if bound[1] else None
    delivery = getattr(_state, 'delivery', None)
    if delivery and delivery.app is app:
        return delivery
    entry_id = entry_for(app)
    return _Entry(app, entry_id) if entry_id else None


@contextmanager
def bind_entry(app, entry_id):
    previous = getattr(_state, 'bound', None)
    _state.bound = (app, entry_id)
    try:
        yield
    finally:
        _state.bound = previous


def retry_entry(app, slot, label):
    """Keep text-free failure details on the original take's retry record."""
    capture = getattr(_state, 'capture', None)
    capture = capture if capture and capture.app is app else None
    if capture:
        capture.slot, capture.retry = slot, True
        if capture.entry_id:
            if slot is not None:
                slot.history_entry_id = capture.entry_id
            return capture.entry_id
    entry_id = getattr(slot, 'history_entry_id', None)
    if entry_id:
        if capture:
            capture.entry_id = entry_id
        return entry_id
    store = getattr(app, 'history_db', None)
    if store is None:
        return None
    try:
        from samsara.recent_privacy import write_history
        audio = getattr(slot, 'audio', ())
        guidance = label if 'Try again' in label else label + ' - Try again'
        entry_id = write_history(app, raw_text='', display_text=guidance, mode='streaming',
                                 duration_ms=int(len(audio) / getattr(app, 'model_rate', 16000) * 1000),
                                 status='failed', entry_type='dictation' if capture else 'failed')
        if slot is not None:
            slot.history_entry_id = entry_id
        return entry_id
    except Exception:
        return None


def history_label(label, entry_id):
    if not entry_id or 'History' in label:
        return label
    suffix = ' Retry details kept in History.' if "Still couldn't" in label else ' Details kept in History.'
    return label.rstrip().rstrip('.') + '.' + suffix


def open_entry(app, entry_id):
    """Marshal navigation onto Qt, including a not-yet-created hub."""
    from samsara.ui import qt_runtime, window_activation

    def show():
        main = getattr(app, 'main_window', None)
        if main is None:
            return
        window = getattr(main, '_window', None)
        if window is None and hasattr(main, '_activate'):
            window = main
        if window is None:
            main.show()
            qt_runtime.post(select)
        else:
            select()

    def select():
        main = getattr(app, 'main_window', None)
        window = getattr(main, '_window', None)
        if window is None and hasattr(main, '_activate'):
            window = main
        if window is not None:
            view = window._activate('History')
            view.open_entry(entry_id)
            window_activation.surface_requested(window)

    qt_runtime.post(show)
