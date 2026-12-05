"""SQLite storage layer. Uses only Python's built-in sqlite3 module."""
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from backend import config

logger = logging.getLogger("cogniroute")

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents (
    name           TEXT PRIMARY KEY,
    available      INTEGER NOT NULL DEFAULT 1,
    max_concurrent INTEGER NOT NULL DEFAULT 3
);
CREATE TABLE IF NOT EXISTS tasks (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    description      TEXT NOT NULL,
    task_category    TEXT,
    selected_agent   TEXT,
    status           TEXT NOT NULL DEFAULT 'pending',
    scheduler_score  REAL,
    reason           TEXT,
    result           TEXT,
    duration_seconds REAL,
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    completed_at     TEXT
);
CREATE TABLE IF NOT EXISTS execution_logs (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id    INTEGER,
    level      TEXT NOT NULL,
    event      TEXT NOT NULL,
    message    TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_conn():
    """Open a connection, commit on success, always close."""
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Create tables, seed the agents, and clean up after a crash."""
    with get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        for name in config.AGENT_NAMES:
            conn.execute(
                "INSERT OR IGNORE INTO agents (name, available, max_concurrent) VALUES (?, 1, ?)",
                (name, config.MAX_CONCURRENT_PER_AGENT),
            )
        # Tasks left 'running' by a previous crash would block agents forever.
        conn.execute(
            "UPDATE tasks SET status='failed', result='Interrupted by server restart', "
            "completed_at=? WHERE status IN ('pending', 'running')",
            (_now(),),
        )


def reset_db():
    """Wipe all data (used by the tests)."""
    with get_conn() as conn:
        conn.execute("DELETE FROM tasks")
        conn.execute("DELETE FROM execution_logs")
        conn.execute("UPDATE agents SET available=1")


# ---------------------------------------------------------------- logs
def add_log(event, message, task_id=None, level="INFO"):
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO execution_logs (task_id, level, event, message, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (task_id, level, event, message, _now()),
        )
    logger.log(getattr(logging, level, logging.INFO), "%s | task=%s | %s", event, task_id, message)


def list_logs(limit=50):
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM execution_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


# --------------------------------------------------------------- tasks
def create_task(description, category):
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO tasks (description, task_category, status, created_at) "
            "VALUES (?, ?, 'pending', ?)",
            (description, category, _now()),
        )
        return cur.lastrowid


def assign_agent(task_id, agent, score, reason):
    with get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET selected_agent=?, scheduler_score=?, reason=?, "
            "status='running', started_at=? WHERE id=?",
            (agent, score, reason, _now(), task_id),
        )


def complete_task(task_id, status, result, duration):
    with get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET status=?, result=?, duration_seconds=?, completed_at=? WHERE id=?",
            (status, result, round(duration, 3), _now(), task_id),
        )


def reject_task(task_id, reason):
    with get_conn() as conn:
        conn.execute(
            "UPDATE tasks SET status='rejected', result=?, completed_at=? WHERE id=?",
            (reason, _now(), task_id),
        )


def get_task(task_id):
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    return dict(row) if row else None


def list_tasks(limit=50):
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# -------------------------------------------------------------- agents
def get_agent_summary():
    """One row per agent: availability, current workload and lifetime stats."""
    sql = """
        SELECT a.name, a.available, a.max_concurrent,
               COALESCE(SUM(CASE WHEN t.status='running'   THEN 1 ELSE 0 END), 0) AS running,
               COALESCE(SUM(CASE WHEN t.status='completed' THEN 1 ELSE 0 END), 0) AS completed,
               COALESCE(SUM(CASE WHEN t.status='failed'    THEN 1 ELSE 0 END), 0) AS failed,
               AVG(CASE WHEN t.status='completed' THEN t.duration_seconds END)    AS avg_duration
        FROM agents a LEFT JOIN tasks t ON t.selected_agent = a.name
        GROUP BY a.name, a.available, a.max_concurrent
        ORDER BY a.name
    """
    with get_conn() as conn:
        rows = conn.execute(sql).fetchall()
    result = []
    for r in rows:
        d = dict(r)
        d["available"] = bool(d["available"])
        d["avg_duration"] = round(d["avg_duration"], 3) if d["avg_duration"] is not None else None
        result.append(d)
    return result


def get_agent_states():
    """{name: {available, running, max_concurrent}} for the scheduler."""
    return {
        a["name"]: {"available": a["available"], "running": a["running"],
                    "max_concurrent": a["max_concurrent"]}
        for a in get_agent_summary()
    }


def get_agent_history(window=None):
    """Recent results per agent: {name: {count, success_rate, avg_duration}}."""
    window = window or config.HISTORY_WINDOW
    history = {}
    with get_conn() as conn:
        for name in config.AGENT_NAMES:
            rows = conn.execute(
                "SELECT status, duration_seconds FROM tasks "
                "WHERE selected_agent=? AND status IN ('completed', 'failed') "
                "ORDER BY id DESC LIMIT ?",
                (name, window),
            ).fetchall()
            if not rows:
                continue
            done = [r for r in rows if r["status"] == "completed"]
            durations = [r["duration_seconds"] for r in done if r["duration_seconds"] is not None]
            history[name] = {
                "count": len(rows),
                "success_rate": len(done) / len(rows),
                "avg_duration": sum(durations) / len(durations) if durations else config.REFERENCE_DURATION,
            }
    return history


def set_agent_availability(name, available):
    with get_conn() as conn:
        cur = conn.execute("UPDATE agents SET available=? WHERE name=?", (1 if available else 0, name))
        return cur.rowcount > 0


# --------------------------------------------------------------- stats
def get_stats():
    with get_conn() as conn:
        by_status = {r["status"]: r["c"] for r in conn.execute(
            "SELECT status, COUNT(*) AS c FROM tasks GROUP BY status")}
        rejected_requests = conn.execute(
            "SELECT COUNT(*) FROM execution_logs WHERE event='VALIDATION_REJECTED'").fetchone()[0]
        avg = conn.execute(
            "SELECT AVG(duration_seconds) FROM tasks WHERE status='completed'").fetchone()[0]
    return {
        "total_tasks": sum(by_status.values()),
        "by_status": by_status,
        "rejected_requests": rejected_requests,
        "avg_duration": round(avg, 3) if avg is not None else None,
    }
