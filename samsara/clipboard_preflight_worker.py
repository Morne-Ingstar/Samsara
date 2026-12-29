"""One-shot clipboard reader. A stalled Win32 render dies with this process."""
import ctypes
from ctypes import wintypes
import logging
import os
from pathlib import Path
import struct
import subprocess
import sys
import threading
import time

if __name__ == '__main__' and not getattr(sys, 'frozen', False):
    # -I omits the script directory. Import only from our own source tree.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from samsara import clipboard_snapshot as snapshot
from samsara.clipboard_snapshot import Unsaveable, UnsaveableKind


_READY = b'RDY!'
_MAGIC = b'SCB3'
_LARGE = b'SIZE'
_SIZE = struct.Struct('<I')
_HEADER = struct.Struct('<4sIQIHB')  # magic, sequence, HWND, PNG ID, count, flags
_FORMAT = struct.Struct('<II')       # format ID, byte count
_STARTUP_TIMEOUT_S = 2.0
_ANSWER_INTERVAL_S = 0.01
_EXIT_GRACE_S = 0.075
_MAX_REFUSAL_BYTES = 1024


def _window_station():
    # Clipboard data is scoped to a window station. Verify the inherited
    # station before opening it, even if two stations have the same sequence.
    api = ctypes.windll.user32
    station = api.GetProcessWindowStation
    station.argtypes = []
    station.restype = wintypes.HANDLE
    name = api.GetUserObjectInformationW
    name.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
    name.restype = wintypes.BOOL
    result = ctypes.create_unicode_buffer(256)
    needed = wintypes.DWORD()
    handle = station()
    if handle and name(handle, 2, result, ctypes.sizeof(result), ctypes.byref(needed)):
        return result.value
    return ''


def _worker_command():
    interpreter = Path(sys.executable)
    if getattr(sys, 'frozen', False):
        return [str(interpreter.with_name('samsara-clipboard-preflight.exe'))]
    if interpreter.name.lower() == 'pythonw.exe':
        interpreter = interpreter.with_name('python.exe')
    return [str(interpreter), '-I', '-B', str(Path(__file__).resolve())]


def _write_result(output, saved):
    if isinstance(saved, Unsaveable):
        reason = saved.kind.value.encode('ascii')
        if saved.owner_process:
            reason += b'\0' + saved.owner_process.encode('utf-8')[:_MAX_REFUSAL_BYTES - len(reason) - 1]
        output.write(reason)
        return
    flags = saved.image | (saved.privacy_markers << 1)
    output.write(_HEADER.pack(_MAGIC, saved.source_seq, saved.source_owner or 0,
                              saved.png_format or 0, len(saved), flags))
    for fmt, raw in saved.items():
        output.write(_FORMAT.pack(fmt, len(raw)))
        output.write(raw)


def _read_exact(pipe, size):
    data = pipe.read(size)
    if len(data) != size:
        raise ValueError('incomplete clipboard preflight frame')
    return data


def _read_result(cb, pipe, ready, admit_large):
    magic = _read_exact(pipe, len(_MAGIC))
    if magic == _READY:
        ready()
        magic = _read_exact(pipe, len(_MAGIC))
    elif magic in (_MAGIC, _LARGE):
        raise ValueError('clipboard preflight payload arrived before readiness')
    if magic == _LARGE:
        size, = _SIZE.unpack(_read_exact(pipe, _SIZE.size))
        if not snapshot.LARGE_PAYLOAD_BYTES <= size <= snapshot.PREFLIGHT_BYTES:
            raise ValueError('invalid clipboard preflight size report')
        admit_large()
        magic = _read_exact(pipe, len(_MAGIC))
    if magic != _MAGIC:
        data = magic + pipe.read(_MAX_REFUSAL_BYTES - len(magic) + 1)
        if len(data) > _MAX_REFUSAL_BYTES:
            raise ValueError('invalid clipboard preflight refusal')
        reason, _, owner = data.partition(b'\0')
        kind = UnsaveableKind(reason.decode('ascii'))
        if owner and (kind != UnsaveableKind.HUNG_OWNER or any(c in owner for c in b'/\\\0\r\n')):
            raise ValueError('invalid clipboard preflight owner')
        return Unsaveable(kind, owner_process=owner.decode('utf-8', errors='replace'))

    _, sequence, owner, png_format, count, flags = _HEADER.unpack(
        magic + _read_exact(pipe, _HEADER.size - len(_MAGIC)))
    if count > cb._MAX_SNAPSHOT_FORMATS + 2 or flags >> (1 + len(cb._FENCED_PRIVATE_CLIPBOARD_FORMATS)):
        raise ValueError('invalid clipboard preflight header')
    saved = cb.ClipboardSnapshot()
    remaining = snapshot.PREFLIGHT_BYTES
    for _ in range(count):
        fmt, size = _FORMAT.unpack(_read_exact(pipe, _FORMAT.size))
        if not 0 < size <= remaining or fmt in saved or not cb.is_snapshot_eligible_format(fmt):
            raise ValueError('invalid clipboard preflight format')
        saved[fmt] = _read_exact(pipe, size)
        remaining -= size
    if pipe.read(1):
        raise ValueError('unexpected clipboard preflight bytes')
    saved.preflight = True
    saved.source_seq = sequence
    saved.source_owner = owner or None
    saved.png_format = png_format or None
    saved.image = bool(flags & 1)
    saved.privacy_markers = flags >> 1
    return saved


def capture(cb, deadline):
    """Give the one-shot helper separate startup and clipboard read budgets."""
    started = cb.time.monotonic()
    budget = deadline - started
    startup_timeout = Unsaveable(UnsaveableKind.STARTUP_TIMEOUT)
    read_timeout = Unsaveable(UnsaveableKind.TIMEOUT)
    timeout = startup_timeout
    unreadable = Unsaveable(UnsaveableKind.UNREADABLE)
    if budget <= 0:
        return read_timeout
    deadline = started + _STARTUP_TIMEOUT_S
    try:
        station = _window_station()
        if not station:
            return unreadable
        process = subprocess.Popen(
            [*_worker_command(), str(budget), station],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW,
            env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT='1'),
        )
    except (OSError, MemoryError):
        return unreadable

    condition = threading.Condition()
    result = []

    def extend_deadline(*, ready=False):
        nonlocal deadline, timeout
        with condition:
            now = cb.time.monotonic()
            if now >= deadline:
                raise TimeoutError
            if ready:
                timeout = read_timeout
            deadline = now + budget if ready else deadline + snapshot.LARGE_PAYLOAD_TIMEOUT_S
            condition.notify()

    def read():
        try:
            with process.stdout as pipe:
                response = _read_result(cb, pipe, lambda: extend_deadline(ready=True), extend_deadline)
        except TimeoutError:
            response = timeout
        except (OSError, ValueError, struct.error, MemoryError):
            response = unreadable
        with condition:
            result.append(response)
            condition.notify()

    reader = threading.Thread(target=read, name='clipboard-preflight-pipe', daemon=True)
    try:
        reader.start()
        answering = snapshot.waiting_on_itself(cb)
        while True:
            with condition:
                if result:
                    break
                remaining = deadline - cb.time.monotonic()
                if remaining <= 0:
                    return timeout
                condition.wait(min(remaining, _ANSWER_INTERVAL_S) if answering else remaining)
            if answering:
                snapshot.answer_sent_messages(cb)
        remaining = deadline - cb.time.monotonic()
        if remaining <= 0:
            return timeout
        if result[0] is unreadable or result[0] is startup_timeout or result[0] is read_timeout:
            return result[0]
        return unreadable if process.wait(timeout=remaining) else result[0]
    except subprocess.TimeoutExpired:
        return timeout
    except (OSError, RuntimeError, MemoryError):
        return unreadable
    finally:
        if process.poll() is None:
            try:
                # Reap only the one-shot child, releasing its clipboard and pipe.
                process.kill()
                process.wait(timeout=_EXIT_GRACE_S)
            except (OSError, subprocess.TimeoutExpired):
                if process.poll() is None:
                    cb.logger.error('[CLIP] Clipboard preflight helper exit could not be confirmed')
        if reader.ident is None:
            process.stdout.close()


def read_snapshot(cb, deadline, *, admit_large=None):
    try:
        saved = (snapshot.read_preflight(cb, deadline, admit_large=admit_large)
                 if admit_large is not None else snapshot.read_preflight(cb, deadline))
        if isinstance(saved, cb.ClipboardSnapshot) and saved.image:
            return snapshot.image_restore_payloads(cb, saved)
        return saved
    except (OSError, ValueError, KeyError, MemoryError, struct.error):
        return Unsaveable(UnsaveableKind.UNREADABLE)


def main():
    budget, expected_station = sys.argv[1:]
    output = sys.stdout.buffer
    if not expected_station or _window_station() != expected_station:
        saved = Unsaveable(UnsaveableKind.UNREADABLE)
    else:
        # Neither profile logging nor clipboard bytes leave the private process pipe.
        logging.getLogger().addHandler(logging.NullHandler())
        from samsara import clipboard as cb

        deadline = time.monotonic() + float(budget)
        output.write(_READY)
        output.flush()
        extended = False

        def admit_large(size):
            nonlocal extended
            if not extended:
                output.write(_LARGE + _SIZE.pack(size))
                output.flush()
                extended = True
            return deadline + snapshot.LARGE_PAYLOAD_TIMEOUT_S

        saved = read_snapshot(cb, deadline, admit_large=admit_large)
    _write_result(output, saved)
    return 0


if __name__ == '__main__':
    sys.exit(main())
