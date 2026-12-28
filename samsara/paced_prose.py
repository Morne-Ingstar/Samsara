"""Protect a pending Hands-Free draft during a spoken continuation."""

from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import NamedTuple

from samsara import speech_pace
from samsara.dictation_commands import command_payload


class _SpeechBounds(NamedTuple):
    start_ns: int
    last_voice_ns: int


_bounds: ContextVar[_SpeechBounds | None] = ContextVar('paced_prose_bounds', default=None)


@contextmanager
def capture_bounds(start_ns, last_voice_ns):
    """Keep the capture's own timestamps bound while its queued callback runs."""
    bounds = None
    if type(start_ns) is int and type(last_voice_ns) is int and 0 <= start_ns <= last_voice_ns:
        bounds = _SpeechBounds(start_ns, last_voice_ns)
    token = _bounds.set(bounds)
    try:
        yield
    finally:
        _bounds.reset(token)


def track_staging(dispatch):
    @wraps(dispatch)
    def tracked(manager, *args, **kwargs):
        epoch = manager._session_epoch
        outcome = dispatch(manager, *args, **kwargs)
        if outcome.kind == 'dictate_staged' and manager._session_epoch == epoch:
            bounds = _bounds.get()
            manager._last_dictate_voice_end_ns = bounds.last_voice_ns if bounds is not None else None
            manager._last_dictate_dispatch_at = manager._clock()
        return outcome
    return tracked


def protects(manager, text):
    previous_dispatch = manager._last_dictate_dispatch_at
    if previous_dispatch is None or not manager._dictate_pending_buffer.strip():
        return False

    app = getattr(manager._agent_dispatch_fn, '__self__', None)
    if not isinstance(getattr(app, 'config', None), dict):
        app = getattr(manager._hands_free_command_probe_fn, '__self__', None)
    config = getattr(app, 'config', None)
    clear_gap = speech_pace.clear_gap_s(config) if isinstance(config, dict) else manager._fragment_clear_gap_s
    if clear_gap <= 0:
        return False

    bounds = _bounds.get()
    previous_end = manager._last_dictate_voice_end_ns
    if bounds is not None and previous_end is not None and previous_end <= bounds.start_ns:
        gap = (bounds.start_ns - previous_end) / 1_000_000_000
    else:
        gap = manager._clock() - previous_dispatch
    return gap < clear_gap and command_payload(text, app) is None
