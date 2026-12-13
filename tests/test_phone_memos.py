"""Sigil capture contract, store safety, and the normal Memos entry points."""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest

from samsara import phone_memos, quick_memo as store
from samsara.config_schema import SETTINGS_SCHEMA

# Header, tags, embeds and transcript placement come from Sigil's
# test_capture_334.py and the capture examples in docs/API.md.
CAPTURE = """# Capture

- 2026-09-26 21:14 (text) #garden #todo #badtag
  buy compost
  line one

  line two

- 2026-09-26 21:15 (audio) #walk #idea
  ![[Inbox/audio/20260926-211540-3fa9.m4a]]
  Transcript: the garden opens on saturday

- 2026-09-26 21:16 (audio)
  ![[Inbox/audio/20260926-211600-beef.ogg]]

- 2026-09-26 21:17 (video)
  ![[Inbox/video/20260926-211700-cafe.mp4]]

- 2026-09-26 21:18 (image)
  ![[Inbox/images/20260926-211800-cafe.jpg]]
"""
COMPLETED = CAPTURE.replace("211600-beef.ogg]]", "211600-beef.ogg]]\n  Transcript: ready later")


def _wait_for(predicate):
    from PySide6.QtTest import QTest

    deadline = monotonic() + 5
    while not predicate() and monotonic() < deadline:
        QTest.qWait(10)
    return predicate()


@pytest.fixture
def capture(tmp_path, monkeypatch):
    vault = tmp_path / "vault"
    note = vault / "Inbox" / "Capture.md"
    note.parent.mkdir(parents=True)
    note.write_text(CAPTURE, encoding="utf-8")
    for relative in ("audio/20260926-211540-3fa9.m4a", "audio/20260926-211600-beef.ogg",
                     "video/20260926-211700-cafe.mp4"):
        media = note.parent / relative
        media.parent.mkdir(exist_ok=True)
        media.write_bytes(b"synthetic media")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))
    return SimpleNamespace(vault=vault, note=note, home=tmp_path / "home",
                           config={"voice_memo": {"vault_dir": str(vault)}})


def test_real_capture_shapes_and_transcript_completion(capture):
    config, home = capture.config, capture.home
    assert phone_memos.import_memos(config, home) == 4
    text, voice, pending, video = store.load_memos(home)
    assert {row["source"] for row in (text, voice, pending, video)} == {"phone"}
    assert text["text"] == "buy compost\nline one\n\nline two"
    assert text["at"] == "2026-09-26T21:14:00"
    assert voice["text"] == "the garden opens on saturday" and not voice["partial"]
    assert store.audio_path_for(voice, home) == capture.note.parent / "audio/20260926-211540-3fa9.m4a"
    assert pending["text"] == "" and pending["partial"]
    assert store.audio_path_for(pending, home).suffix == ".ogg"
    assert store.video_path_for(video, home).suffix == ".mp4"
    assert not video["partial"] and not video["audio"]
    original = store.index_file(home).read_bytes()
    assert phone_memos.import_memos(config, home) == 0
    assert store.index_file(home).read_bytes() == original

    store.set_category(pending["id"], "Errands", home)
    store.set_keep(pending["id"], True, home)
    capture.note.write_text(COMPLETED, encoding="utf-8")
    assert phone_memos.import_memos(config, home) == 1
    rows = store.load_memos(home)
    assert [r["id"] for r in rows] == [r["id"] for r in (text, voice, pending, video)]
    assert rows[2]["text"] == "ready later" and not rows[2]["partial"]
    assert rows[2]["category"] == "Errands" and rows[2]["keep"]
    assert phone_memos.import_memos(config, home) == 0
    assert not (store.memo_dir(home) / "audio").exists()


def test_offset_and_identical_text_captures(capture):
    heading = "- 2026-11-18T09:15:00-08:00 (text)\n  buy compost\n\n"
    capture.note.write_text("# Capture\n\n" + heading * 2, encoding="utf-8")
    assert phone_memos.import_memos(capture.config, capture.home) == 2
    rows = store.load_memos(capture.home)
    assert len({r["id"] for r in rows}) == 2
    assert {r["at"] for r in rows} == {"2026-11-18T09:15:00-08:00"}
    assert datetime.fromisoformat(rows[0]["at"]).astimezone(timezone.utc).hour == 17
    assert phone_memos.import_memos(capture.config, capture.home) == 0


@pytest.mark.parametrize("unreadable", [False, True])
def test_no_capture_note_leaves_store_byte_for_byte(capture, unreadable):
    capture.note.unlink()
    if unreadable:
        capture.note.write_bytes(b"\xff")
    assert phone_memos.import_memos(capture.config, capture.home) is None
    assert not capture.home.exists()
    store.add_memo("local thought", home=capture.home)
    paths = sorted(store.memo_dir(capture.home).iterdir())
    before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in paths}
    assert phone_memos.import_memos(capture.config, capture.home) is None
    assert {path: (path.read_bytes(), path.stat().st_mtime_ns)
            for path in store.memo_dir(capture.home).iterdir()} == before


def test_settings_and_sigil_discovery(capture):
    assert SETTINGS_SCHEMA["phone_memos.enabled"]["default"] is True
    assert SETTINGS_SCHEMA["phone_memos.vault_dir"]["default"] == ""
    assert SETTINGS_SCHEMA["phone_memos.note_relpath"]["default"] == phone_memos.DEFAULT_NOTE
    custom_note = capture.vault / "Inbox" / "Drop.md"
    capture.note.rename(custom_note)
    state = Path(os.environ["LOCALAPPDATA"]) / "Sigil"
    state.mkdir(parents=True)
    (state / "companion.json").write_text(
        json.dumps({"vault_root": str(capture.vault), "capture_note": "Inbox/Drop.md"}), encoding="utf-8")
    assert phone_memos.import_memos({"phone_memos": {"enabled": False}}, capture.home) is None
    assert phone_memos.import_memos({}, capture.home) == 4
    assert phone_memos.import_memos(capture.config, capture.home) is None
    settings = {"phone_memos": {"vault_dir": str(capture.vault), "note_relpath": "Inbox/Drop.md"}}
    assert phone_memos.import_memos(settings, capture.home) == 0
    settings["phone_memos"]["note_relpath"] = "../Outside.md"
    assert phone_memos.import_memos(settings, capture.home) is None


def test_vault_media_survives_retention_and_dismissal(capture):
    config = {**capture.config, "memo_retain_audio": False,
              "memo_audio_retention_days": 1, "memo_audio_max_mb": 1}
    home = capture.home
    assert phone_memos.import_memos(config, home) == 4
    # Also cover an older store row that points outside the owned WAV folder.
    phone_audio = store.audio_path_for(store.load_memos(home)[1], home)
    legacy = store.add_memo("existing external reference", home=home, audio_path=phone_audio)
    local_wav = store.retain_audio([0], 16000, home)
    local = store.add_memo("local voice", home=home, audio_path=local_wav)
    vault_files = {path: path.read_bytes() for path in capture.vault.rglob("*") if path.is_file()}
    assert store.prune_audio(config, home, now=datetime(2099, 1, 1)) == [local["id"]]
    assert not local_wav.exists()
    rows = store.load_memos(home)
    assert not any(r["audio_pruned"] for r in rows if r["id"] != local["id"])
    for row in (rows[1], rows[3], legacy):
        assert store.delete_memo(row["id"], home, config=config)
    assert phone_memos.import_memos(config, home) == 0
    assert len(store.load_memos(home)) == 3
    assert {path: path.read_bytes() for path in capture.vault.rglob("*") if path.is_file()} == vault_files


def test_retry_and_markdown_recovery_keep_local_text_and_stable_ids(capture, monkeypatch):
    home = capture.home
    local = store.add_memo("local thought", home=home)
    markdown = store.memo_file(home)
    with markdown.open("ab") as stream:
        stream.write(b"\r\nA handwritten line.\r\n")
    before = markdown.read_bytes()
    with monkeypatch.context() as replace:
        def fail_index(_records, _home):
            raise OSError("simulated index replacement failure")

        replace.setattr(store, "_write_index", fail_index)
        with pytest.raises(OSError):
            phone_memos.import_memos(capture.config, home)

    assert [r["id"] for r in store.load_memos(home)] == [local["id"]]
    assert phone_memos.import_memos(capture.config, home) == 4
    rows = store.load_memos(home)
    assert markdown.read_bytes().startswith(before)
    assert markdown.read_bytes().count(b"<!-- Samsara phone memos -->") == 1
    store.index_file(home).unlink()
    recovered = store.load_memos(home)
    assert [r for r in recovered if r["source"] == "phone"] == rows[1:]
    assert phone_memos.import_memos(capture.config, home) == 0


def test_concurrent_imports_and_local_edits_do_not_lose_rows(capture):
    local = store.add_memo("before edit", home=capture.home)
    barrier = threading.Barrier(3, timeout=5)

    def do_import():
        barrier.wait()
        return phone_memos.import_memos(capture.config, capture.home)

    def do_edit():
        barrier.wait()
        return store.edit_memo_text(local["id"], "after edit", capture.home)

    with ThreadPoolExecutor(max_workers=3) as pool:
        first, second, edit = (pool.submit(fn) for fn in (do_import, do_import, do_edit))
        assert sorted([first.result(), second.result()]) == [0, 4]
        assert edit.result()
    rows = store.load_memos(capture.home)
    assert len(rows) == 5
    assert next(r for r in rows if r["id"] == local["id"])["text"] == "after edit"


def test_startup_import_uses_the_configured_store_without_showing_a_window(capture, monkeypatch):
    from samsara.ui.main_window_qt import MainWindowQt

    completed = threading.Event()
    real_import = phone_memos.import_memos

    def observe(config, home):
        assert threading.current_thread() is not threading.main_thread()
        try:
            return real_import(config, home)
        finally:
            completed.set()

    monkeypatch.setattr(phone_memos, "import_memos", observe)
    target = capture.home / "custom.md"
    controller = MainWindowQt(SimpleNamespace(config={**capture.config, "memo_file": str(target)}))
    assert completed.wait(5)
    assert controller._window is None
    assert len(store.load_memos(target)) == 4


def test_memos_reload_refreshes_pending_voice_and_opens_video(capture, qapp, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from samsara.ui.memos_qt import MemosPage, OPEN_VIDEO, PLAY

    page = MemosPage(SimpleNamespace(config=capture.config), home=capture.home)
    assert _wait_for(lambda: len(page.rows) == 4)
    assert all("phone" in row for row in page.rows)
    page._search.setText("compost")
    assert len(page.rows) == 1
    page._search.clear()
    assert page._play_btn.text() == OPEN_VIDEO
    opened = []
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    assert page.play_selected()
    assert Path(opened[0]).suffix == ".mp4"

    page._list.setCurrentRow(1)
    assert page.selected["partial"] and page._play_btn.text() == PLAY
    assert "Partial video" not in page.rows[1]
    pending_id = page.selected["id"]
    capture.note.write_text(COMPLETED, encoding="utf-8")
    page.reload()
    page._list.setCurrentRow(1)
    assert _wait_for(lambda: page.detail_text == "ready later")
    assert page.selected["id"] == pending_id
    assert not page.selected["partial"]
    assert _wait_for(lambda: not page._phone_import_running)
    page.close()


def test_phone_audio_uses_qt_player_until_media_finishes(capture, qapp, monkeypatch):
    from PySide6 import QtMultimedia
    from PySide6.QtCore import QObject, QUrl, Signal
    from samsara.ui.memos_qt import MemosPage, PLAY, STOP

    class Player(QObject):
        mediaStatusChanged = Signal(object)
        errorOccurred = Signal()
        MediaStatus = SimpleNamespace(EndOfMedia="end")

        def setAudioOutput(self, output):
            self.output = output

        def setSource(self, url):
            self.source = url

        def play(self):
            self.playing = True

        def stop(self):
            self.playing = False

    monkeypatch.setattr(QtMultimedia, "QMediaPlayer", Player)
    monkeypatch.setattr(QtMultimedia, "QAudioOutput", QObject)
    page = MemosPage(SimpleNamespace(config=capture.config), home=capture.home)
    assert _wait_for(lambda: len(page.rows) == 4)
    for row, suffix in ((1, ".ogg"), (2, ".m4a")):
        page._list.setCurrentRow(row)
        assert page.play_selected()
        player = page._phone_player
        assert Path(player.source.toLocalFile()).suffix == suffix
        assert player.playing and page._play_btn.text() == STOP
        page._list.setCurrentRow(0)
        page._list.setCurrentRow(row)
        assert page._play_btn.text() == STOP
        player.mediaStatusChanged.emit(player.MediaStatus.EndOfMedia)
        assert not player.playing and player.source == QUrl()
        assert page._play_btn.text() == PLAY
    assert _wait_for(lambda: not page._phone_import_running)
    page.close()
