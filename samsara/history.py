"""Persistent dictation history backed by SQLite.

Stores every transcription attempt -- including failures and empty results --
so the user can recover text, audit mistakes, and verify the app is working.
The database lives in ~/.samsara/history.db (user data, not project data).
"""

import sqlite3
import threading
import uuid
from datetime import datetime
from pathlib import Path

from samsara.paths import samsara_home_dir

DB_PATH = samsara_home_dir() / "history.db"


class HistoryManager:
    """Thread-safe SQLite store for dictation history."""

    def __init__(self, db_path=None):
        path = Path(db_path) if db_path is not None else DB_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self.session_id = str(uuid.uuid4())
        self._create_tables()
        self._migrate()

    def _create_tables(self):
        with self._lock:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS history (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    app_context TEXT DEFAULT '',
                    raw_text TEXT NOT NULL,
                    display_text TEXT NOT NULL,
                    duration_ms INTEGER DEFAULT 0,
                    mode TEXT DEFAULT 'hold',
                    status TEXT DEFAULT 'success',
                    audio_path TEXT DEFAULT NULL,
                    correction_source TEXT DEFAULT NULL
                )
            """)
            self._conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_timestamp
                ON history(timestamp DESC)
            """)
            self._conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_status
                ON history(status)
            """)
            self._conn.commit()

    def _migrate(self):
        """Add new columns when upgrading from an older schema. Safe to run every start."""
        new_cols = [
            ("session_id",       "TEXT DEFAULT ''"),
            ("entry_type",       "TEXT DEFAULT 'dictation'"),
            ("log_prob",         "REAL DEFAULT NULL"),
            ("matched_command",  "TEXT DEFAULT NULL"),
            ("privacy_reason",   "TEXT DEFAULT ''"),
            ("target_app",       "TEXT DEFAULT ''"),
            ("microphone_name",  "TEXT DEFAULT ''"),
        ]
        with self._lock:
            existing = {
                row[1]
                for row in self._conn.execute("PRAGMA table_info(history)").fetchall()
            }
            for col, definition in new_cols:
                if col not in existing:
                    self._conn.execute(
                        f"ALTER TABLE history ADD COLUMN {col} {definition}")
            self._conn.commit()

    def add(self, raw_text, display_text="", app_context="",
            duration_ms=0, mode="hold", status="success",
            audio_path=None, entry_type="dictation",
            log_prob=None, matched_command=None, privacy_reason="", target_app="", microphone_name="",
            entry_id=None, store_unverified_text=True):
        """Add a transcription to history. Returns the row id."""
        if not display_text:
            display_text = raw_text
        from samsara.recent_privacy import withhold_history
        if withhold_history(privacy_reason, store_unverified_text):
            raw_text = display_text = app_context = ""
            audio_path = matched_command = None
        timestamp = datetime.now().isoformat()
        with self._lock:
            if entry_id is not None:
                previous = self._conn.execute('SELECT * FROM history WHERE id=?', (entry_id,)).fetchone()
                if previous is None:
                    return None  # A cleared take must never be recreated by its retry.
                if previous['privacy_reason'] and (withhold_history(previous['privacy_reason'], store_unverified_text)
                        or not (previous['raw_text'] or previous['display_text'])):
                    if privacy_reason != 'password_field':
                        privacy_reason, target_app = previous['privacy_reason'], previous['target_app']
                    raw_text = display_text = app_context = ''
                    audio_path = matched_command = None
                else:
                    if previous['privacy_reason'] == 'unverified_target' and not withhold_history(privacy_reason, store_unverified_text):
                        privacy_reason, target_app = previous['privacy_reason'], previous['target_app']
                    if status == 'failed' and not raw_text and not withhold_history(privacy_reason, store_unverified_text) and previous['raw_text']:
                        raw_text, display_text = previous['raw_text'], previous['display_text']
                self._conn.execute('''
                    UPDATE history SET app_context=?, raw_text=?, display_text=?, duration_ms=?,
                        mode=?, status=?, audio_path=?, entry_type=?, log_prob=?, matched_command=?,
                        privacy_reason=?, target_app=?, microphone_name=? WHERE id=?
                ''', (app_context, raw_text, display_text, duration_ms, mode, status, audio_path,
                      entry_type, log_prob, matched_command, privacy_reason, target_app, microphone_name, entry_id))
                self._conn.commit()
                return entry_id
            cursor = self._conn.execute("""
                INSERT INTO history
                    (timestamp, app_context, raw_text, display_text,
                     duration_ms, mode, status, audio_path,
                     session_id, entry_type, log_prob, matched_command, privacy_reason, target_app, microphone_name)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (timestamp, app_context, raw_text, display_text,
                  duration_ms, mode, status, audio_path,
                  self.session_id, entry_type, log_prob, matched_command, privacy_reason, target_app, microphone_name))
            self._conn.commit()
            return cursor.lastrowid

    def conceal_delivery(self, text, reason, target_app="", store_unverified_text=True):
        """Conceal any matching pre-delivery record before protected injection."""
        with self._lock:
            ids = tuple(row[0] for row in self._conn.execute(
                "SELECT id FROM history WHERE entry_type='dictation' AND TRIM(display_text)=?",
                (text.strip(),)))
            from samsara.recent_privacy import withhold_history
            if not withhold_history(reason, store_unverified_text):
                self._conn.execute("""
                    UPDATE history SET privacy_reason=?, target_app=?
                    WHERE entry_type='dictation' AND TRIM(display_text)=? AND privacy_reason!='password_field'
                """, (reason, target_app, text.strip()))
                self._conn.commit()
                return ids
            self._conn.execute("""
                UPDATE history SET raw_text='', display_text='', app_context='',
                    audio_path=NULL, matched_command=NULL, correction_source=NULL,
                    privacy_reason=?, target_app=?
                WHERE entry_type='dictation' AND TRIM(display_text)=?
            """, (reason, target_app, text.strip()))
            self._conn.commit()
            return ids

    def matches_recovery(self, row_id, text):
        """Check the exact retained row; a cached History card may be stale."""
        with self._lock:
            return self._conn.execute(
                "SELECT 1 FROM history WHERE id=? AND entry_type='dictation' "
                "AND privacy_reason='unverified_target' AND status NOT IN ('empty','transcribing','pending') "
                "AND COALESCE(NULLIF(display_text,''),raw_text)=?", (row_id, text)).fetchone() is not None

    def mark_stream_recovered(self, row_id, display_text):
        """Correct the provisional status only; never recreate or unredact a row."""
        with self._lock, self._conn:
            return self._conn.execute(
                "UPDATE history SET status='recovered' WHERE id=? AND mode='streaming' "
                "AND entry_type='dictation' AND status='success' AND display_text=? "
                "AND privacy_reason IN ('', 'unverified_target') AND TRIM(display_text)!=''",
                (row_id, display_text)).rowcount == 1

    def update_status(self, row_id, status, display_text=None):
        """Update status (e.g., transcribing -> success or failed)."""
        with self._lock:
            if display_text:
                self._conn.execute(
                    "UPDATE history SET status=?, display_text=CASE WHEN privacy_reason='' OR "
                    "(privacy_reason='unverified_target' AND (raw_text!='' OR display_text!='')) THEN ? ELSE '' END WHERE id=?",
                    (status, display_text, row_id))
            else:
                self._conn.execute(
                    "UPDATE history SET status=? WHERE id=?",
                    (status, row_id))
            self._conn.commit()

    def search(self, query, limit=50):
        """Substring search across raw_text and display_text."""
        with self._lock:
            return self._conn.execute("""
                SELECT * FROM history
                WHERE raw_text LIKE ? OR display_text LIKE ?
                ORDER BY timestamp DESC LIMIT ?
            """, (f"%{query}%", f"%{query}%", limit)).fetchall()

    def recent(self, limit=50, offset=0):
        """Get most recent entries. Optional offset for scroll-driven pagination."""
        with self._lock:
            return self._conn.execute("""
                SELECT * FROM history
                ORDER BY timestamp DESC, id DESC
                LIMIT ? OFFSET ?
            """, (limit, offset)).fetchall()

    def recent_filtered(self, status, limit=500, offset=0):
        """Get recent entries filtered by status. Pushes filter to SQL."""
        with self._lock:
            return self._conn.execute("""
                SELECT * FROM history WHERE status = ?
                ORDER BY timestamp DESC
                LIMIT ? OFFSET ?
            """, (status, limit, offset)).fetchall()

    def recent_for_microphone(self, name, limit=100):
        """Read a device's own recent attempts without scanning other mics."""
        with self._lock:
            return self._conn.execute(
                "SELECT * FROM history WHERE microphone_name=? AND privacy_reason='' "
                "ORDER BY id DESC LIMIT ?", (name, limit)).fetchall()

    def recent_windowed(self, search=None, entry_type=None, limit=200, before_id=None,
                         on_date=None, since=None):
        """Unified windowed query for the list-style history view: optional
        substring search, optional entry_type filter (dictation/command/
        wake_command/failed), optional on_date ("YYYY-MM-DD", for the date
        picker's "jump to day" navigation), and before_id-based "load
        older" pagination -- all pushed to SQL rather than filtered
        client-side. search in particular scans the WHOLE table, not just
        whatever page happened to be loaded already -- the LIMIT is applied
        AFTER the WHERE filter, so a match far outside the currently-loaded
        page is still found.

        Ordered by id DESC (not timestamp DESC like the older methods above)
        because before_id IS the pagination cursor -- keeping the order key
        and the cursor key the same column avoids skipped/duplicate rows
        across pages if two entries ever share a timestamp. on_date composes
        with before_id the same way (paging within a single day) since
        `timestamp` is stored ISO8601 and SQLite's date() reads it directly.
        """
        clauses = []
        params = []
        if search:
            clauses.append("(raw_text LIKE ? OR display_text LIKE ?)")
            params.extend([f"%{search}%", f"%{search}%"])
        if entry_type:
            clauses.append("entry_type = ?")
            params.append(entry_type)
        if on_date:
            clauses.append("date(timestamp) = ?")
            params.append(on_date)
        if since:
            clauses.append("timestamp >= ?")
            params.append(since)
        if before_id is not None:
            clauses.append("id < ?")
            params.append(before_id)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._lock:
            return self._conn.execute(
                f"SELECT * FROM history {where} ORDER BY id DESC LIMIT ?",
                params,
            ).fetchall()

    def get_sessions(self, limit=20):
        """Return distinct sessions ordered newest first, with start time and entry count."""
        with self._lock:
            rows = self._conn.execute("""
                SELECT
                    session_id,
                    MIN(timestamp) AS session_start,
                    COUNT(*)       AS entry_count
                FROM history
                GROUP BY session_id
                ORDER BY session_start DESC
                LIMIT ?
            """, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def get_session_stats(self, session_id):
        """Return dict with stats for a session: total, successes, failures, session_start."""
        with self._lock:
            row = self._conn.execute("""
                SELECT
                    COUNT(*) AS total,
                    COALESCE(SUM(CASE WHEN status = 'success' THEN 1 ELSE 0 END), 0) AS successes,
                    COALESCE(SUM(CASE WHEN status = 'failed'  THEN 1 ELSE 0 END), 0) AS failures,
                    MIN(timestamp) AS session_start
                FROM history WHERE session_id = ?
            """, (session_id,)).fetchone()
        if row is None:
            return {'total': 0, 'successes': 0, 'failures': 0, 'session_start': None}
        return dict(row)

    def delete(self, row_id):
        """Delete a single entry."""
        with self._lock:
            self._conn.execute("DELETE FROM history WHERE id=?", (row_id,))
            self._conn.commit()

    def prune(self, max_entries=10000):
        """Remove oldest entries beyond the limit."""
        with self._lock:
            self._conn.execute("""
                DELETE FROM history WHERE id NOT IN (
                    SELECT id FROM history ORDER BY timestamp DESC LIMIT ?
                )
            """, (max_entries,))
            self._conn.commit()

    def get_failed(self):
        """Get all failed transcriptions."""
        with self._lock:
            return self._conn.execute("""
                SELECT * FROM history WHERE status='failed'
                ORDER BY timestamp DESC
            """).fetchall()

    def close(self):
        with self._lock:
            self._conn.close()
