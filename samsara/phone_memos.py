"""Read Sigil captures without changing the note or its media."""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path

from samsara import quick_memo
from samsara.log import get_logger

logger = get_logger(__name__)
DEFAULT_NOTE = "Inbox/Capture.md"
_ENTRY = re.compile(
    r"^- (?P<stamp>\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d(?:\.\d+)?)?"
    r"(?:Z|[+-]\d\d:\d\d)?) \((?P<kind>text|audio|video|image)\)(?: .*)?$"
)
_EMBED = re.compile(r"!\[\[([^\]]+)\]\]")
_AUDIO = {".m4a", ".ogg"}
_VIDEO = {".mp4", ".mov", ".webm", ".3gp", ".mkv"}


def _companion_settings():
    appdata = os.environ.get("LOCALAPPDATA")
    if appdata:
        try:
            value = json.loads((Path(appdata) / "Sigil" / "companion.json").read_text(encoding="utf-8-sig"))
            if isinstance(value, dict):
                return value
        except (OSError, ValueError):
            pass
    return {}


def _location(config):
    settings = config.get("phone_memos")
    if not isinstance(settings, dict):
        settings = {}
    if settings.get("enabled", True) is False:
        return None, None
    vault_dir = settings.get("vault_dir") or quick_memo.vault_settings(config).get("vault_dir")
    note = settings.get("note_relpath")
    if not vault_dir:
        companion = _companion_settings()
        vault_dir = companion.get("vault_root")
        note = note or companion.get("capture_note")
    if not isinstance(vault_dir, str) or not vault_dir.strip():
        return None, None
    vault = Path(os.path.expandvars(vault_dir)).expanduser().resolve()
    return vault, _inside(vault, note or DEFAULT_NOTE)


def _inside(vault, relative):
    """Sigil note and embed paths are relative to the vault root."""
    if not isinstance(relative, str):
        return None
    path = Path(relative.replace("\\", "/"))
    if path.anchor or ".." in path.parts:
        return None
    resolved = (vault / path).resolve()
    return resolved if resolved.is_relative_to(vault) else None


def _entries(contents):
    """Sigil indents body lines by two spaces and leaves paragraph breaks empty."""
    header = None
    body = []
    for line in contents.splitlines():
        if header and (line.startswith("  ") or not line):
            body.append(line[2:])
            continue
        if header:
            yield header["stamp"], header["kind"], body
        header = _ENTRY.fullmatch(line)
        body = []
    if header:
        yield header["stamp"], header["kind"], body


def parse_capture(contents, vault):
    """Yield stable store identities and the payload from each capture."""
    occurrences = Counter()
    for stamp, kind, body in _entries(contents):
        if kind == "image":
            continue
        try:
            # A legacy Sigil heading carries wall time only. Adding the PC's
            # offset to it would misdate captures recorded in another zone.
            when = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        text = "\n".join(body).strip()
        media = None
        if kind != "text":
            link = _EMBED.fullmatch(body[0]) if body else None
            if not link:
                continue
            try:
                media = _inside(vault, link[1])
            except (OSError, RuntimeError, ValueError):
                continue
            if not media or media.suffix.lower() not in (_AUDIO if kind == "audio" else _VIDEO):
                continue
            text = next((line.removeprefix("Transcript: ").strip() for line in body[1:]
                         if line.startswith("Transcript: ")), "") if kind == "audio" else ""
            identity = (kind, Path(link[1].replace("\\", "/")).name)
        elif text:
            # Two intentional copies of the same text within one minute are
            # distinct in an append-only note, even without an upstream ID.
            key = (when.isoformat(), text)
            occurrences[key] += 1
            identity = (kind, *key, occurrences[key])
        else:
            continue
        digest = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        yield quick_memo.phone_record(f"phone-{digest}", when, text, kind, media)


def import_memos(config=None, home=None):
    """Import from one snapshot. Return None if the capture note is unavailable."""
    try:
        vault, note = _location(config or {})
        if note is None:
            return None
        contents = note.read_text(encoding="utf-8-sig")
    except (OSError, RuntimeError, TypeError, ValueError):
        return None
    return quick_memo.merge_phone_memos(parse_capture(contents, vault), home)


def import_in_background(config, home=None, completed=None):
    """Start one pass without blocking the UI. The callback runs on the worker."""
    def run():
        result = None
        try:
            result = import_memos(config, home)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            logger.warning("[MEMO] Phone import could not update the store: %s", type(exc).__name__)
        finally:
            if completed is not None:
                try:
                    completed(result)
                except RuntimeError:
                    # The Qt page can close before the worker finishes.
                    pass

    threading.Thread(target=run, name="phone-memos", daemon=True).start()
