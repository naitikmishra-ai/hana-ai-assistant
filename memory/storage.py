"""
storage.py — SQLite persistence layer for the memory system.

Tables:
  memories  — structured facts, preferences, events
  habits    — learned behavioral patterns with time awareness

Thread-safe: all writes go through a single writer thread via queue.
Reads use WAL mode for non-blocking concurrent access.
"""

import sqlite3
import threading
import queue
import os
import logging
from datetime import datetime, timezone
from contextlib import contextmanager

from memory.config import DB_PATH, LOG_DIR, MEMORY_LOG_FILE, DEBUG_MODE

# ── Logging setup ───────────────────────────────────────────────────────

os.makedirs(LOG_DIR, exist_ok=True)

_logger = logging.getLogger("hana.memory")
_logger.setLevel(logging.DEBUG if DEBUG_MODE else logging.INFO)
_logger.propagate = False

if not _logger.handlers:
    fh = logging.FileHandler(MEMORY_LOG_FILE, encoding="utf-8")
    fh.setLevel(logging.DEBUG if DEBUG_MODE else logging.INFO)
    fh.setFormatter(logging.Formatter(
        "%(asctime)s │ %(levelname)-5s │ %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    ))
    _logger.addHandler(fh)


# ── Schema DDL ──────────────────────────────────────────────────────────

_SCHEMA = """
CREATE TABLE IF NOT EXISTS memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    type        TEXT    NOT NULL CHECK(type IN ('fact','preference','habit','event')),
    key         TEXT    NOT NULL,
    value       TEXT    NOT NULL,
    importance  REAL    DEFAULT 0.5,
    frequency   INTEGER DEFAULT 1,
    created_at  TEXT    NOT NULL,
    last_used   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(type);
CREATE INDEX IF NOT EXISTS idx_memories_key  ON memories(key);

CREATE TABLE IF NOT EXISTS habits (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    action          TEXT    NOT NULL,
    time_pattern    TEXT,
    frequency       INTEGER DEFAULT 1,
    last_triggered  TEXT
);

CREATE INDEX IF NOT EXISTS idx_habits_action ON habits(action);

CREATE TABLE IF NOT EXISTS memory_embeddings (
    memory_id   INTEGER PRIMARY KEY,
    embedding   BLOB    NOT NULL,
    FOREIGN KEY (memory_id) REFERENCES memories(id) ON DELETE CASCADE
);
"""


# ── Write Queue (single-writer pattern) ─────────────────────────────────

class _WriteQueue:
    """Serializes all writes through one thread to avoid SQLite lock contention."""

    def __init__(self, db_path):
        self._db_path = db_path
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._worker, daemon=True)
        self._thread.start()

    def _worker(self):
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA synchronous=NORMAL")
        while True:
            item = self._queue.get()
            if item is None:
                conn.close()
                break
            sql, params, result_event, result_holder = item
            try:
                cursor = conn.execute(sql, params)
                conn.commit()
                result_holder["lastrowid"] = cursor.lastrowid
                result_holder["rowcount"] = cursor.rowcount
                result_holder["error"] = None
            except Exception as e:
                result_holder["error"] = e
                _logger.error(f"Write error: {e} | SQL: {sql[:100]}")
            finally:
                result_event.set()

    def execute(self, sql, params=()):
        """Execute a write query synchronously (blocks until committed)."""
        result = {"lastrowid": None, "rowcount": 0, "error": None}
        event = threading.Event()
        self._queue.put((sql, params, event, result))
        event.wait(timeout=10)
        if result["error"]:
            raise result["error"]
        return result

    def shutdown(self):
        self._queue.put(None)
        self._thread.join(timeout=5)


# ── Storage class ───────────────────────────────────────────────────────

class MemoryStorage:
    """Thread-safe SQLite storage for memories and habits."""

    def __init__(self, db_path=None):
        self._db_path = db_path or DB_PATH
        self._init_schema()
        self._writer = _WriteQueue(self._db_path)
        _logger.info(f"Storage initialized: {self._db_path}")

    def _init_schema(self):
        """Create tables if they don't exist."""
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.executescript(_SCHEMA)
        conn.close()

    @contextmanager
    def _read_conn(self):
        """Read-only connection context manager (WAL allows concurrent reads)."""
        conn = sqlite3.connect(self._db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        try:
            yield conn
        finally:
            conn.close()

    # ── Memory CRUD ─────────────────────────────────────────────────────

    def insert_memory(self, mem_type, key, value, importance=0.5):
        """Insert a new memory. Returns the new row ID."""
        now = datetime.now(timezone.utc).isoformat()
        result = self._writer.execute(
            "INSERT INTO memories (type, key, value, importance, frequency, created_at, last_used) "
            "VALUES (?, ?, ?, ?, 1, ?, ?)",
            (mem_type, key, value, importance, now, now)
        )
        mem_id = result["lastrowid"]
        _logger.info(f"INSERT memory #{mem_id}: [{mem_type}] {key} = {value[:60]}")
        return mem_id

    def update_memory(self, mem_id, value=None, importance=None, bump_frequency=True):
        """Update an existing memory (value, importance, usage stats)."""
        now = datetime.now(timezone.utc).isoformat()
        parts, params = [], []

        if value is not None:
            parts.append("value = ?")
            params.append(value)
        if importance is not None:
            parts.append("importance = ?")
            params.append(importance)
        if bump_frequency:
            parts.append("frequency = frequency + 1")

        parts.append("last_used = ?")
        params.append(now)
        params.append(mem_id)

        self._writer.execute(
            f"UPDATE memories SET {', '.join(parts)} WHERE id = ?", params
        )
        _logger.info(f"UPDATE memory #{mem_id}")

    def get_memory_by_id(self, mem_id):
        """Fetch a single memory by ID."""
        with self._read_conn() as conn:
            row = conn.execute("SELECT * FROM memories WHERE id = ?", (mem_id,)).fetchone()
            return dict(row) if row else None

    def get_all_memories(self):
        """Fetch all memories (for embedding rebuild / evolution sweep)."""
        with self._read_conn() as conn:
            rows = conn.execute("SELECT * FROM memories ORDER BY last_used DESC").fetchall()
            return [dict(r) for r in rows]

    def find_memories_by_key(self, key):
        """Find memories with a matching key (case-insensitive)."""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM memories WHERE LOWER(key) = LOWER(?)", (key,)
            ).fetchall()
            return [dict(r) for r in rows]

    def find_memories_by_type(self, mem_type):
        """Fetch all memories of a given type."""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM memories WHERE type = ? ORDER BY importance DESC", (mem_type,)
            ).fetchall()
            return [dict(r) for r in rows]

    def delete_memory(self, mem_id):
        """Delete a memory and its embedding."""
        self._writer.execute("DELETE FROM memory_embeddings WHERE memory_id = ?", (mem_id,))
        self._writer.execute("DELETE FROM memories WHERE id = ?", (mem_id,))
        _logger.info(f"DELETE memory #{mem_id}")

    def count_memories(self):
        """Total memory count."""
        with self._read_conn() as conn:
            return conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]

    # ── Embedding storage ───────────────────────────────────────────────

    def store_embedding(self, mem_id, embedding_bytes):
        """Store or replace the embedding blob for a memory."""
        self._writer.execute(
            "INSERT OR REPLACE INTO memory_embeddings (memory_id, embedding) VALUES (?, ?)",
            (mem_id, embedding_bytes)
        )

    def get_all_embeddings(self):
        """Fetch all (memory_id, embedding_blob) pairs."""
        with self._read_conn() as conn:
            rows = conn.execute("SELECT memory_id, embedding FROM memory_embeddings").fetchall()
            return [(r[0], r[1]) for r in rows]

    # ── Habit CRUD ──────────────────────────────────────────────────────

    def insert_habit(self, action, time_pattern=None):
        """Insert a new habit. Returns the new row ID."""
        now = datetime.now(timezone.utc).isoformat()
        result = self._writer.execute(
            "INSERT INTO habits (action, time_pattern, frequency, last_triggered) "
            "VALUES (?, ?, 1, ?)",
            (action, time_pattern, now)
        )
        _logger.info(f"INSERT habit: {action} @ {time_pattern}")
        return result["lastrowid"]

    def update_habit(self, habit_id, time_pattern=None, bump_frequency=True):
        """Update an existing habit."""
        now = datetime.now(timezone.utc).isoformat()
        parts, params = [], []

        if time_pattern is not None:
            parts.append("time_pattern = ?")
            params.append(time_pattern)
        if bump_frequency:
            parts.append("frequency = frequency + 1")

        parts.append("last_triggered = ?")
        params.append(now)
        params.append(habit_id)

        self._writer.execute(
            f"UPDATE habits SET {', '.join(parts)} WHERE id = ?", params
        )

    def find_habit(self, action):
        """Find a habit by action text (case-insensitive substring match)."""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM habits WHERE LOWER(action) LIKE LOWER(?)",
                (f"%{action}%",)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_all_habits(self):
        """Fetch all habits."""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM habits ORDER BY frequency DESC"
            ).fetchall()
            return [dict(r) for r in rows]

    def get_triggerable_habits(self, min_frequency):
        """Fetch habits that have crossed the frequency threshold."""
        with self._read_conn() as conn:
            rows = conn.execute(
                "SELECT * FROM habits WHERE frequency >= ?", (min_frequency,)
            ).fetchall()
            return [dict(r) for r in rows]

    # ── Bulk operations (for evolution) ─────────────────────────────────

    def bulk_update_importance(self, updates):
        """Apply a batch of (mem_id, new_importance) updates.
        
        Args:
            updates: list of (mem_id, new_importance) tuples
        """
        for mem_id, new_imp in updates:
            self._writer.execute(
                "UPDATE memories SET importance = ? WHERE id = ?",
                (new_imp, mem_id)
            )

    def delete_low_importance(self, threshold):
        """Remove memories below the importance threshold. Returns count deleted."""
        with self._read_conn() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM memories WHERE importance < ?", (threshold,)
            ).fetchone()[0]

        if count > 0:
            # Delete embeddings first (foreign key cascade may handle this, but be explicit)
            self._writer.execute(
                "DELETE FROM memory_embeddings WHERE memory_id IN "
                "(SELECT id FROM memories WHERE importance < ?)", (threshold,)
            )
            self._writer.execute(
                "DELETE FROM memories WHERE importance < ?", (threshold,)
            )
            _logger.info(f"PRUNE: deleted {count} memories below importance {threshold}")
        return count

    def shutdown(self):
        """Graceful shutdown of the write queue."""
        self._writer.shutdown()
        _logger.info("Storage shut down")
