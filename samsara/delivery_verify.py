"""783: memory-only readback receipts; never guess an application's undo unit.

UIA stays on the existing apartment-confined service. Only native Edit/RichEdit
controls offer a target-scoped replacement here. Other readable controls can
confirm delivery, but cannot authorize global Backspace or Ctrl+Z.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass
import logging
from os.path import commonprefix

from samsara import injection_safety

log = logging.getLogger("Samsara")
REFUSAL = "Can't take that back - Samsara couldn't confirm it typed it."
CHANGED = "Can't take that back - the text or cursor has changed."
MAX_UNITS = 65536
NATIVE_CLASSES = frozenset({
    'edit', 'richedit20w', 'richedit50w', 'richeditd2dpt', 'richeditd2d',
})


def _focus():
    from ctypes import wintypes as w
    from samsara.clipboard import _GUIThreadInfo, _user32 as u
    class LastInput(ctypes.Structure):
        _fields_ = [('size', w.UINT), ('tick', w.DWORD)]
    tick = LastInput(ctypes.sizeof(LastInput), 0)
    window = u.GetForegroundWindow()
    thread = u.GetWindowThreadProcessId(window, None)
    info = _GUIThreadInfo(cbSize=ctypes.sizeof(_GUIThreadInfo))
    if (not window or not thread or not u.GetGUIThreadInfo(thread, ctypes.byref(info))
            or not info.hwndFocus or not u.GetLastInputInfo(ctypes.byref(tick))):
        raise RuntimeError('focus unavailable')
    return window, info.hwndFocus, tick.tick


def _send(control, message, wp=0, lp=0):
    from samsara.clipboard import _user32 as u
    result = ctypes.c_size_t()
    if not u.SendMessageTimeoutW(control, message, wp, lp, 0x23, 200,
                                 ctypes.byref(result)):
        raise RuntimeError('editor unavailable')
    return result.value


def _native_snapshot():
    """Same UTF-16 receipt shape as 606, extended to native RichEdit controls."""
    from ctypes import wintypes as w
    from samsara.clipboard import _user32 as u
    window, control, tick = _focus()
    name = ctypes.create_unicode_buffer(256)
    u.GetWindowLongW.argtypes = [w.HWND, ctypes.c_int]
    u.GetWindowLongW.restype = w.LONG
    if (not u.GetClassNameW(control, name, len(name))
            or name.value.lower() not in NATIVE_CLASSES
            or u.GetWindowLongW(control, -16) & 0x20
            or not injection_safety.window_integrity(control).confirmed_ok):
        return None
    length = _send(control, 0x000E)
    if length > MAX_UNITS:
        return None
    text = ctypes.create_unicode_buffer(length + 1)
    copied = _send(control, 0x000D, length + 1, ctypes.addressof(text))
    start, end = w.DWORD(), w.DWORD()
    _send(control, 0x00B0, ctypes.addressof(start), ctypes.addressof(end))
    payload = text.value.encode('utf-16-le')
    if (copied != len(payload) // 2 or copied != length
            or not 0 <= start.value <= end.value <= length
            or _focus() != (window, control, tick)):
        return None
    return window, control, payload, start.value, end.value, tick


def _uia_snapshot(*, value_hwnd=None):
    from samsara.uia import get_service
    service = get_service()
    def read():
        window, focus, tick = _focus()
        if ((value_hwnd is not None and window != value_hwnd)
                or not injection_safety.window_integrity(window).confirmed_ok):
            return None
        backend = service._get_backend()
        ctrl = backend.focused()
        if (ctrl is None or ctrl.IsPassword or not ctrl.element.CurrentHasKeyboardFocus):
            return None
        if value_hwnd is not None:
            pattern = ctrl.pattern('value')
            if pattern is None:
                return None
            text = pattern.CurrentValue
            start = end = None
        else:
            pattern = ctrl.pattern('text')
            if pattern is None:
                return None
            ranges = pattern.GetSelection()
            if not ranges or ranges.Length != 1:
                return None
            selection = ranges.GetElement(0)
            document = pattern.DocumentRange
            text = document.GetText(MAX_UNITS + 1)
            prefix = document.Clone()
            prefix.MoveEndpointByRange(1, selection, 0)  # End -> selection Start
            start = len(prefix.GetText(MAX_UNITS + 1).encode('utf-16-le')) // 2
            prefix.MoveEndpointByRange(1, selection, 1)
            end = len(prefix.GetText(MAX_UNITS + 1).encode('utf-16-le')) // 2
        payload = text.encode('utf-16-le')
        units = len(payload) // 2
        if units > MAX_UNITS or (start is not None and not 0 <= start <= end <= units):
            return None
        identity = tuple(ctrl.element.GetRuntimeId())
        current = backend.focused()
        if (not identity or current is None or tuple(current.element.GetRuntimeId()) != identity
                or not current.element.CurrentHasKeyboardFocus
                or _focus() != (window, focus, tick)):
            return None
        return window, identity, payload, start, end, tick
    return service._call(read)


def snapshot():
    """Return (state, native_writer), or no proof; contents never leave memory."""
    try:
        state = _native_snapshot()
        if state is not None:
            return state, True
        state = _uia_snapshot()
        return (state, False) if state is not None else None
    except Exception:
        return None


def _matches(before, after, text):
    payload = text.encode('utf-16-le')
    offset = before[3] * 2
    return (bool(payload) and before[:2] == after[:2]
            and before[3] == before[4] and after[3] == after[4]
            and after[3] == before[3] + len(payload) // 2
            and after[2] == before[2][:offset] + payload + before[2][offset:])


def verified_snapshot(before, text, target_hwnd):
    """Read-only delivery proof, including UIA; grants no mutation authority."""
    if before is None or not target_hwnd or before[0][0] != target_hwnd:
        return None
    after = snapshot()
    if after is None or before[1] != after[1] or not _matches(before[0], after[0], text):
        return None
    return after


def verify(before, text, target_hwnd):
    after = verified_snapshot(before, text, target_hwnd)
    if after is None:
        return False, None
    unit = ReadbackUnit(before[0], after[0], text) if after[1] else None
    return True, unit


def _value_snapshot(hwnd):
    if hwnd:
        try:
            state = _uia_snapshot(value_hwnd=hwnd)
            if state is not None:
                return state, False
        except Exception:
            pass
    return None


def typed_snapshot(hwnd, *, prefer_value=False):
    """Keep native edit proof, and use a browser field's value for typed fallback."""
    state = snapshot()
    if state is not None and (state[1] or not prefer_value):
        return state
    # Browser TextPattern ranges can expose different boundaries than the
    # logical value of a multiline editor. Keep the same pattern on both reads.
    return _value_snapshot(hwnd) or state


@dataclass(frozen=True)
class TypedReadback:
    status: str
    exact: tuple | None = None
    mismatch_at: int | None = None
    characters: int | None = None


_PUNCTUATION = str.maketrans({
    '‘': "'", '’': "'", '“': '"', '”': '"', '‐': '-', '‑': '-', '–': '-', '—': '-',
})
_CLOSERS = {'(': ')', '[': ']', '{': '}'}


def _normal(text):
    return text.replace('\r\n', '\n').replace('\r', '\n').translate(_PUNCTUATION)


def _auto_closers(text):
    pending = []
    for char in text:
        if char in _CLOSERS:
            pending.append(_CLOSERS[char])
        elif pending and char == pending[-1]:
            pending.pop()
    return ''.join(reversed(pending))


def typed_readback(before, text, hwnd):
    """Compare one settled sample with the original field and expected insertion."""
    unverified = TypedReadback('not verifiable')
    if before is None or not hwnd or before[0][0] != hwnd:
        return unverified
    initial, native = before
    value_only = initial[3] is None
    after = _value_snapshot(hwnd) if value_only else snapshot()
    if after is None or after[1] != native or after[0][:2] != initial[:2]:
        return unverified
    final = after[0]
    wanted = _normal(text)
    try:
        if not value_only and _matches(initial, final, text):
            return TypedReadback('arrived', exact=after, characters=len(wanted))
        if value_only:
            old, new = (_normal(state[2].decode('utf-16-le')) for state in (initial, final))
            prefix = len(commonprefix((old, new)))
            suffix = len(commonprefix((old[::-1], new[::-1])))
            # With no caret, prove an insertion only if both original sides survive.
            if (len(new) - len(old) == len(wanted)
                    and new.find(wanted, len(old) - suffix, prefix + len(wanted)) >= 0):
                return TypedReadback('arrived', characters=len(wanted))
            # A pure insertion may occur anywhere when ValuePattern has no caret.
            added = len(new) - len(old)
            if added < 0 or prefix + suffix < len(old):
                return unverified
            actual = new[prefix:prefix + added]
        else:
            left = _normal(initial[2][:initial[3] * 2].decode('utf-16-le'))
            right = _normal(initial[2][initial[4] * 2:].decode('utf-16-le'))
            new = _normal(final[2].decode('utf-16-le'))
            if final[2] == initial[2] and final[3:5] == initial[3:5]:
                actual = ''  # Includes an untouched selection.
            elif len(new) >= len(left) + len(right) and new.startswith(left) and new.endswith(right):
                actual = new[len(left):len(new) - len(right)]
            else:
                return unverified
            if actual == wanted or (final[3] == final[4] and actual == wanted + _auto_closers(wanted)
                                    and _normal(final[2][:final[3] * 2].decode('utf-16-le')) == left + wanted):
                return TypedReadback('arrived', characters=len(wanted))
    except UnicodeError:
        return unverified
    return TypedReadback('mismatch', mismatch_at=len(commonprefix((wanted, actual))) + 1,
                         characters=len(actual))


class ReadbackUnit:
    def __init__(self, before, after, text):
        self.before, self.after, self.text = before, after, text
        self.expected, self.removed = after, False

    def change(self, *, redo=False):
        try:
            return self._change(redo)
        except Exception:
            self.expected = None
            return False

    def _change(self, redo):
        current = _native_snapshot()
        if (self.expected is None or self.removed != redo
                or current is None or current[:5] != self.expected[:5]):
            return False
        # A command key changes GetLastInputInfo without editing the document.
        # Rebase only after exact window/control/text/selection proof; retain
        # the input fence throughout the selection/replacement transaction.
        initial = current
        offset = self.before[3]
        end = offset if redo else offset + len(self.text.encode('utf-16-le')) // 2
        control = initial[1]
        _send(control, 0x00B1, offset, end)  # EM_SETSEL, scoped to this control
        selected = _native_snapshot()
        if (selected is None or selected[:3] != initial[:3]
                or selected[3:5] != (offset, end) or selected[5] != initial[5]):
            self.expected = None
            return False
        replacement = ctypes.create_unicode_buffer(self.text if redo else '')
        self.expected = None  # uncertain dispatch must never be retried
        _send(control, 0x00C2, 1, ctypes.addressof(replacement))  # EM_REPLACESEL
        actual = _native_snapshot()
        wanted = self.after if redo else self.before
        if actual is None or actual[:5] != wanted[:5] or actual[5] != selected[5]:
            return False
        self.expected, self.removed = actual, not redo
        if redo:
            self.before, self.after = initial, actual
        return True


def remember_standalone(app, text, sent, confirmed):
    """Join hold/standalone delivery to the same scratch stack as a commit.

    A failed/unverified newest delivery also fences older receipts. Never let
    scratch silently skip over it and remove an earlier sentence instead.
    """
    from samsara.session_modes import SessionMode, StackItem
    manager = getattr(app, '_session_mode_manager', None)
    ensure = getattr(app, '_ensure_session_mode_manager', None)
    # Only a fully initialized app owns the lazy manager slot. Lightweight
    # delivery clients must not bootstrap a session just to report a result.
    if manager is None and hasattr(app, '_session_mode_manager') and callable(ensure):
        manager = ensure()
    if manager is None:
        log.info('[DELIVERY] Standalone sent=%s confirmed=%s chars=%d scratch_armed=False',
                 sent, confirmed, len(text))
        return
    unit = getattr(app, '_undo_unit', None) if sent and confirmed else None
    with manager._dispatch_lock:
        manager._stack.push(StackItem(
            kind='dictation_chunk', payload=text if unit is not None else '',
            mode=SessionMode.DICTATE, timestamp=manager._clock(),
            extra={'target_process': manager._foreground_exe_resolver(),
                   'hwnd': unit.after[0] if unit is not None else None,
                   'undo_unit': unit, 'readback_required': True}))
    log.info('[DELIVERY] Standalone sent=%s confirmed=%s chars=%d scratch_armed=%s',
             sent, confirmed, len(text), unit is not None)


def scratch_message(manager):
    top = manager._stack.peek()
    return CHANGED if top is not None and top.extra.get('undo_unit') is not None else REFUSAL
