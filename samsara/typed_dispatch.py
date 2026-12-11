"""Paced Windows input with one SendInput call per Unicode character."""

import time

TYPE_MIN_PAIR_INTERVAL_S = 0.007
TYPE_MAX_PAIR_INTERVAL_S = 0.25
TYPE_EVENTS_PER_CALL = 2  # Legacy chunk default, retained for callers.
TYPE_SETTLE_S = 0.03
# Leave time for the renderer to publish the editor value to accessibility.
TYPE_READBACK_SETTLE_S = 0.15
READBACK_CHECKPOINT = 20
MODIFIER_WAIT_S = 0.4
MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, both Win keys
VK_ESCAPE = 0x1B
VK_SHIFT = 0x10
VK_RETURN = 0x0D
KEYUP = 0x0002
UNICODE = 0x0004
CHAT_PROCESSES = frozenset({
    'claude.exe', 'chatgpt.exe', 'discord.exe', 'slack.exe', 'teams.exe', 'ms-teams.exe',
})
TERMINAL_PROCESSES = frozenset({
    'windowsterminal.exe', 'cmd.exe', 'powershell.exe', 'pwsh.exe',
    'conhost.exe', 'warp.exe', 'wezterm-gui.exe', 'alacritty.exe', 'mintty.exe',
})


def unicode_pair_interval(key_interval) -> float:
    """Validate the caller's requested spacing between characters (seconds)."""
    try:
        value = float(key_interval)
    except (TypeError, ValueError, OverflowError):
        return TYPE_MIN_PAIR_INTERVAL_S
    if value != value:  # NaN
        return TYPE_MIN_PAIR_INTERVAL_S
    return min(max(value, TYPE_MIN_PAIR_INTERVAL_S), TYPE_MAX_PAIR_INTERVAL_S)


def newline_mode(user32, target):
    """Limit physical Enter to known editors and use Shift+Enter for chat."""
    import ctypes

    def class_name(hwnd):
        buf = ctypes.create_unicode_buffer(256)
        return buf.value.lower() if hwnd and user32.GetClassNameW(hwnd, buf, len(buf)) else ''

    if not target or not target[0]:
        return 'literal'
    window, _, control = target
    top_class, control_class = class_name(window), class_name(control)
    from samsara.paste import foreground_process_name
    process = foreground_process_name(window)
    if process in TERMINAL_PROCESSES or top_class in ('consolewindowclass', 'cascadia_hosting_window_class'):
        return 'refuse'  # Terminal emulators can translate Shift+Enter to a command submit.
    if ((top_class == 'notepad++' and control_class == 'scintilla')
            or (top_class == 'opusapp' and control_class == '_wwg')
            or (top_class == 'notepad' and control_class in ('edit', 'richeditd2dpt'))):
        return 'enter'
    if process in CHAT_PROCESSES or top_class.startswith('chrome_widgetwin'):
        return 'shift_enter'
    return 'literal'


def key_events(text, newline):
    """Yield a full key chord or a complete UTF-16 sequence for each scalar."""
    for char in text.replace('\r\n', '\n').replace('\r', '\n'):
        if char == '\n' and newline in ('enter', 'shift_enter'):
            enter = [(VK_RETURN, 0, 0), (VK_RETURN, 0, KEYUP)]
            yield ([(VK_SHIFT, 0, 0), *enter, (VK_SHIFT, 0, KEYUP)]
                   if newline == 'shift_enter' else enter)
        else:
            units = char.encode('utf-16-le')
            events = []
            for index in range(0, len(units), 2):
                scan = units[index] | (units[index + 1] << 8)
                events.extend(((0, scan, UNICODE), (0, scan, UNICODE | KEYUP)))
            yield events


def build_unicode_key_events(text):
    """Legacy flat event list for callers without a captured target."""
    return [event for character in key_events(text, 'enter') for event in character]


class TypedDispatch:
    """Windows input acceptance and complete-character counts, without readback."""

    __slots__ = ('accepted', 'total', 'reason', 'unknown', 'characters', 'total_characters')

    def __init__(self, accepted, total, reason=None, unknown=False, *,
                 characters=None, total_characters=None):
        self.accepted, self.total = accepted, total
        self.reason, self.unknown = reason, unknown
        self.characters = accepted // 2 if characters is None else characters
        self.total_characters = total // 2 if total_characters is None else total_characters

    @property
    def state(self):
        if self.reason is None and self.accepted == self.total:
            return 'complete'
        return 'partial' if self.accepted or self.unknown else 'none'

    def __bool__(self):
        return self.state == 'complete'

    def __repr__(self):
        return (f'TypedDispatch(state={self.state!r}, accepted={self.accepted}, '
                f'total={self.total}, reason={self.reason!r})')


def _wait_until(clock, now, deadline, cancelled, escape_pressed):
    while not cancelled.is_set():
        if escape_pressed():
            cancelled.set()
            return
        remaining = deadline - now()
        if remaining <= 0:
            return
        # Python's Windows sleep uses a high-resolution timer. Poll in short
        # slices so Escape and Stop also interrupt slower configured intervals.
        clock.sleep(min(remaining, TYPE_MIN_PAIR_INTERVAL_S) if clock is time else remaining)


def dispatch_characters(user32, characters, input_type, size, *, interval, target,
                        target_matches, clock, logger, log_error, checkpoint=None):
    from samsara.typed_delivery import run_paced

    total = sum(map(len, characters))
    accepted = sent_characters = 0
    in_flight = False

    def receipt(reason=None, *, unknown=False):
        if reason is not None:
            logger.warning('[TYPE] Typing stopped after %d/%d characters (%s)',
                           sent_characters, len(characters), reason)
        return TypedDispatch(accepted, total, reason, unknown=unknown,
                             characters=sent_characters, total_characters=len(characters))

    def operation(cancelled):
        nonlocal accepted, sent_characters, in_flight
        key_state = user32.GetAsyncKeyState
        now = getattr(clock, 'perf_counter', clock.monotonic)

        def escape_pressed():
            return bool(key_state(VK_ESCAPE) & 0x8000)

        def abort():
            if cancelled.is_set() or escape_pressed():
                return 'cancelled'
            if not target or not target[0] or not target_matches(target):
                return 'target_changed'
            return None

        # A short initial settle avoids dispatch during a focus transition.
        _wait_until(clock, now, now() + TYPE_SETTLE_S, cancelled, escape_pressed)
        deadline = now() + MODIFIER_WAIT_S
        last = None
        for character in characters:
            if last is not None:
                _wait_until(clock, now, last + interval, cancelled, escape_pressed)
            if reason := abort():
                return receipt(reason)
            if last is None:
                while any(key_state(key) & 0x8000 for key in MODIFIERS):
                    current = now()
                    if current >= deadline:
                        return receipt('modifiers_held')
                    _wait_until(clock, now, min(deadline, current + TYPE_MIN_PAIR_INTERVAL_S),
                                cancelled, escape_pressed)
                    if reason := abort():
                        return receipt(reason)
            # A newly pressed modifier can turn even a safe newline into a shortcut.
            elif any(key_state(key) & 0x8000 for key in MODIFIERS):
                return receipt('modifiers_held')
            if reason := abort():
                return receipt(reason)
            in_flight = True
            count = user32.SendInput(len(character), (input_type * len(character))(*character), size)
            last = now()
            accepted += max(0, min(int(count), len(character)))
            in_flight = False
            if count != len(character):
                # A short Shift+Enter chord may leave the injected Shift down.
                first = character[0].union.ki
                if count > 0 and first.wVk == VK_SHIFT:
                    user32.SendInput(1, (input_type * 1)(character[-1]), size)
                return receipt('short_count')
            sent_characters += 1
            if checkpoint is not None and sent_characters == READBACK_CHECKPOINT < len(characters):
                _wait_until(clock, now, last + TYPE_READBACK_SETTLE_S, cancelled, escape_pressed)
                if reason := abort():
                    return receipt(reason)
                if checkpoint():
                    return receipt('readback_short')
        _wait_until(clock, now, now() + TYPE_READBACK_SETTLE_S, cancelled, escape_pressed)
        return receipt('cancelled') if cancelled.is_set() else receipt()

    try:
        result = run_paced(operation)
        return result if result is not None else receipt('cancelled', unknown=True)
    except Exception as exc:
        log_error('type_text_unicode failed', exc)
        return receipt('error', unknown=in_flight)
