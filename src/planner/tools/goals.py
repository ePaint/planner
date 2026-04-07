"""Goal CRUD operations."""

from __future__ import annotations

from planner.db import get_conn
from planner.models.goal import Goal


def _row_to_goal(row: dict, conn) -> Goal:
    """Convert a database row to a Goal model with computed progress."""
    goal_id = row["id"]
    task_count = conn.execute(
        "SELECT COUNT(*) as cnt FROM tasks WHERE goal_id = ?", (goal_id,)
    ).fetchone()["cnt"]
    tasks_done = conn.execute(
        "SELECT COUNT(*) as cnt FROM tasks WHERE goal_id = ? AND status = 'done'",
        (goal_id,),
    ).fetchone()["cnt"]
    progress_pct = round((tasks_done / task_count * 100) if task_count > 0 else 0, 1)
    contacts = [{"id": r["id"], "name": r["name"]} for r in conn.execute(
        "SELECT c.id, c.name FROM contacts c JOIN goal_contacts gc ON c.id = gc.contact_id WHERE gc.goal_id = ?",
        (goal_id,),
    ).fetchall()]

    return Goal(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        status=row["status"],
        target_date=row["target_date"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        task_count=task_count,
        tasks_done=tasks_done,
        progress_pct=progress_pct,
        jira_key=row["jira_key"],
        contacts=contacts,
    )


def create_goal(
    title: str,
    description: str | None = None,
    target_date: str | None = None,
    jira_key: str | None = None,
) -> dict:
    """Create a new goal.

    Args:
        title: Goal title
        description: Goal description
        target_date: Target completion date (YYYY-MM-DD)
        jira_key: Optional Jira issue key for time tracking (e.g. CS-46)
    """
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO goals (title, description, target_date, jira_key) VALUES (?, ?, ?, ?)",
        (title, description, target_date, jira_key),
    )
    conn.commit()
    goal_id = cur.lastrowid
    row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    return _row_to_goal(row, conn).model_dump()


def list_goals(
    status: str | None = None,
) -> list[dict]:
    """List goals with computed progress.

    Args:
        status: Filter by status (active/completed/abandoned). Defaults to all.
    """
    conn = get_conn()
    if status:
        rows = conn.execute(
            "SELECT * FROM goals WHERE status = ? ORDER BY created_at DESC",
            (status,),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM goals ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_goal(r, conn).model_dump() for r in rows]


def update_goal(
    goal_id: int,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    target_date: str | None = None,
    jira_key: str | None = None,
) -> dict:
    """Update a goal's fields.

    Args:
        goal_id: ID of the goal to update
        title: New title
        description: New description
        status: New status (active/completed/abandoned)
        target_date: New target date (YYYY-MM-DD)
        jira_key: Jira issue key for time tracking (e.g. CS-46)
    """
    conn = get_conn()
    updates = []
    params = []

    if title is not None:
        updates.append("title = ?")
        params.append(title)
    if description is not None:
        updates.append("description = ?")
        params.append(description)
    if status is not None:
        updates.append("status = ?")
        params.append(status)
    if target_date is not None:
        updates.append("target_date = ?")
        params.append(target_date)
    if jira_key is not None:
        updates.append("jira_key = ?")
        params.append(jira_key)

    if updates:
        updates.append("updated_at = datetime('now')")
        params.append(goal_id)
        conn.execute(
            f"UPDATE goals SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        conn.commit()

    row = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
    if not row:
        return {"error": f"Goal {goal_id} not found"}
    return _row_to_goal(row, conn).model_dump()
