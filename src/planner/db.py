"""SQLite database singleton and schema initialization."""

import sqlite3
from pathlib import Path

_DB_DIR = Path.home() / ".planner"
_DB_PATH = _DB_DIR / "planner.db"
_conn: sqlite3.Connection | None = None


def get_conn() -> sqlite3.Connection:
    """Get or create the singleton database connection."""
    global _conn
    if _conn is None:
        _DB_DIR.mkdir(parents=True, exist_ok=True)
        _conn = sqlite3.connect(str(_DB_PATH))
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _init_schema(_conn)
    return _conn


def _init_schema(conn: sqlite3.Connection) -> None:
    """Create all tables if they don't exist."""
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active', 'completed', 'abandoned')),
            target_date TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            status TEXT NOT NULL DEFAULT 'todo' CHECK(status IN ('todo', 'in-progress', 'done', 'blocked')),
            priority TEXT NOT NULL DEFAULT 'medium' CHECK(priority IN ('high', 'medium', 'low')),
            goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
            due_date TEXT,
            blocked_reason TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS task_tags (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            PRIMARY KEY (task_id, tag)
        );

        CREATE TABLE IF NOT EXISTS task_dependencies (
            blocker_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            blocked_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            PRIMARY KEY (blocker_id, blocked_id)
        );

        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_at TEXT NOT NULL DEFAULT (datetime('now')),
            ended_at TEXT,
            summary TEXT,
            project_context TEXT
        );

        CREATE TABLE IF NOT EXISTS session_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
            content TEXT NOT NULL,
            task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_date TEXT NOT NULL,
            plan_type TEXT NOT NULL CHECK(plan_type IN ('daily', 'weekly')),
            notes TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(plan_date, plan_type)
        );

        CREATE TABLE IF NOT EXISTS plan_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            notes TEXT,
            completed INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            jira_key TEXT,
            title TEXT NOT NULL,
            description TEXT,
            project_path TEXT,
            branch TEXT DEFAULT 'main',
            plan_file TEXT,
            status TEXT NOT NULL DEFAULT 'analyzing'
                CHECK(status IN ('analyzing', 'planning', 'implementing',
                                 'verifying', 'documenting', 'committing',
                                 'done', 'paused', 'blocked')),
            current_step INTEGER NOT NULL DEFAULT 1,
            step_name TEXT,
            completed_items TEXT DEFAULT '[]',
            in_progress_item TEXT,
            remaining_items TEXT DEFAULT '[]',
            key_decisions TEXT DEFAULT '[]',
            modified_files TEXT DEFAULT '[]',
            commit_hash TEXT,
            jira_comment_id TEXT,
            priority TEXT NOT NULL DEFAULT 'medium' CHECK(priority IN ('high', 'medium', 'low')),
            goal_id INTEGER REFERENCES goals(id) ON DELETE SET NULL,
            blocked_reason TEXT,
            waiting_on TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            completed_at TEXT,
            paused_at TEXT
        );

        CREATE TABLE IF NOT EXISTS ticket_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            event TEXT NOT NULL,
            from_step INTEGER,
            to_step INTEGER,
            snapshot TEXT,
            content TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS ticket_tags (
            ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            tag TEXT NOT NULL,
            PRIMARY KEY (ticket_id, tag)
        );

        CREATE TABLE IF NOT EXISTS ticket_contacts (
            ticket_id INTEGER NOT NULL REFERENCES tickets(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            role TEXT NOT NULL DEFAULT 'stakeholder',
            PRIMARY KEY (ticket_id, contact_id)
        );

        CREATE TABLE IF NOT EXISTS contacts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT,
            role TEXT,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );

        CREATE TABLE IF NOT EXISTS task_contacts (
            task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            PRIMARY KEY (task_id, contact_id)
        );

        CREATE TABLE IF NOT EXISTS goal_contacts (
            goal_id INTEGER NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
            contact_id INTEGER NOT NULL REFERENCES contacts(id) ON DELETE CASCADE,
            PRIMARY KEY (goal_id, contact_id)
        );
    """)
    conn.commit()

    # Migrations
    try:
        conn.execute("ALTER TABLE task_contacts ADD COLUMN role TEXT NOT NULL DEFAULT 'stakeholder'")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    try:
        conn.execute("ALTER TABLE tasks ADD COLUMN waiting_on TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    try:
        conn.execute("ALTER TABLE tasks ADD COLUMN archived_at TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    try:
        conn.execute("ALTER TABLE goals ADD COLUMN jira_key TEXT")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    # Startup heal: unblock tasks whose dependency blockers are all done
    conn.execute("""
        UPDATE tasks SET status = 'todo', blocked_reason = NULL, updated_at = datetime('now')
        WHERE status = 'blocked'
          AND waiting_on IS NULL
          AND id NOT IN (
              SELECT td.blocked_id FROM task_dependencies td
              JOIN tasks t ON td.blocker_id = t.id
              WHERE t.status != 'done'
          )
          AND id IN (SELECT blocked_id FROM task_dependencies)
    """)
    conn.commit()
