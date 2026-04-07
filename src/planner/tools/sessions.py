"""Session management tools."""

from __future__ import annotations

from planner.db import get_conn
from planner.models.session import Session, SessionNote


def _row_to_session(row: dict, conn, include_notes: bool = True) -> Session:
    """Convert a database row to a Session model."""
    notes = []
    if include_notes:
        note_rows = conn.execute(
            "SELECT * FROM session_notes WHERE session_id = ? ORDER BY created_at",
            (row["id"],),
        ).fetchall()
        notes = [
            SessionNote(
                id=n["id"],
                session_id=n["session_id"],
                content=n["content"],
                task_id=n["task_id"],
                created_at=n["created_at"],
            )
            for n in note_rows
        ]
    return Session(
        id=row["id"],
        started_at=row["started_at"],
        ended_at=row["ended_at"],
        summary=row["summary"],
        project_context=row["project_context"],
        notes=notes,
    )


def start_session(project_context: str | None = None) -> dict:
    """Begin a new session. Auto-closes any stale open session.

    Args:
        project_context: Optional context about what project/area you're working on
    """
    conn = get_conn()

    # Auto-close any open sessions
    open_sessions = conn.execute(
        "SELECT id FROM sessions WHERE ended_at IS NULL"
    ).fetchall()
    for s in open_sessions:
        conn.execute(
            "UPDATE sessions SET ended_at = datetime('now'), summary = '[auto-closed]' WHERE id = ?",
            (s["id"],),
        )

    cur = conn.execute(
        "INSERT INTO sessions (project_context) VALUES (?)",
        (project_context,),
    )
    conn.commit()
    session_id = cur.lastrowid
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session_id,)).fetchone()
    return _row_to_session(row, conn).model_dump()


def add_session_note(
    content: str,
    task_id: int | None = None,
) -> dict:
    """Add a note to the current open session.

    Args:
        content: Note content describing what happened
        task_id: Optional task ID this note relates to
    """
    conn = get_conn()
    session = conn.execute(
        "SELECT id FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if not session:
        # Auto-create a session so notes always work without ceremony
        cur = conn.execute("INSERT INTO sessions (project_context) VALUES (NULL)")
        conn.commit()
        session_id = cur.lastrowid
    else:
        session_id = session["id"]
    cur = conn.execute(
        "INSERT INTO session_notes (session_id, content, task_id) VALUES (?, ?, ?)",
        (session_id, content, task_id),
    )
    conn.commit()
    note_id = cur.lastrowid
    note_row = conn.execute(
        "SELECT * FROM session_notes WHERE id = ?", (note_id,)
    ).fetchone()
    return SessionNote(
        id=note_row["id"],
        session_id=note_row["session_id"],
        content=note_row["content"],
        task_id=note_row["task_id"],
        created_at=note_row["created_at"],
    ).model_dump()


def end_session(summary: str | None = None) -> dict:
    """End the current open session.

    Args:
        summary: Summary of what was accomplished
    """
    conn = get_conn()
    session = conn.execute(
        "SELECT id FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if not session:
        return {"error": "No open session to end."}

    conn.execute(
        "UPDATE sessions SET ended_at = datetime('now'), summary = ? WHERE id = ?",
        (summary, session["id"]),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM sessions WHERE id = ?", (session["id"],)).fetchone()
    return _row_to_session(row, conn).model_dump()
