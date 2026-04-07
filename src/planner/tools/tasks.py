"""Task CRUD operations."""

from __future__ import annotations

from planner.db import get_conn
from planner.models.task import Task


def _sync_blocked_status(task_id: int, conn) -> None:
    """Sync a task's blocked/todo status based on open (non-done) blockers.

    - If open blockers > 0 and status is todo/in-progress → set to blocked
    - If open blockers == 0 and status is blocked → set to todo, clear blocked_reason
    """
    open_blockers = conn.execute(
        """SELECT COUNT(*) AS cnt FROM task_dependencies td
           JOIN tasks t ON td.blocker_id = t.id
           WHERE td.blocked_id = ? AND t.status != 'done'""",
        (task_id,),
    ).fetchone()["cnt"]

    current = conn.execute(
        "SELECT status FROM tasks WHERE id = ?", (task_id,)
    ).fetchone()
    if not current:
        return
    status = current["status"]

    if open_blockers > 0 and status in ("todo", "in-progress"):
        conn.execute(
            "UPDATE tasks SET status = 'blocked', updated_at = datetime('now') WHERE id = ?",
            (task_id,),
        )
    elif open_blockers == 0 and status == "blocked":
        # Only auto-unblock if there's no waiting_on set
        waiting = conn.execute(
            "SELECT waiting_on FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not waiting or not waiting["waiting_on"]:
            conn.execute(
                "UPDATE tasks SET status = 'todo', blocked_reason = NULL, updated_at = datetime('now') WHERE id = ?",
                (task_id,),
            )


def _maybe_complete_goal(goal_id: int, conn) -> None:
    """Auto-complete a goal if all its tasks are done. Only affects active goals."""
    goal = conn.execute(
        "SELECT status FROM goals WHERE id = ?", (goal_id,)
    ).fetchone()
    if not goal or goal["status"] != "active":
        return

    total = conn.execute(
        "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ? AND archived_at IS NULL",
        (goal_id,),
    ).fetchone()["cnt"]
    if total == 0:
        return

    done = conn.execute(
        "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ? AND status = 'done' AND archived_at IS NULL",
        (goal_id,),
    ).fetchone()["cnt"]
    if done == total:
        conn.execute(
            "UPDATE goals SET status = 'completed', updated_at = datetime('now') WHERE id = ?",
            (goal_id,),
        )


def _row_to_task(row: dict, conn) -> Task:
    """Convert a database row to a Task model with tags and dependencies."""
    task_id = row["id"]
    tags = [r["tag"] for r in conn.execute(
        "SELECT tag FROM task_tags WHERE task_id = ?", (task_id,)
    ).fetchall()]
    blocked_by = [r["blocker_id"] for r in conn.execute(
        "SELECT blocker_id FROM task_dependencies WHERE blocked_id = ?", (task_id,)
    ).fetchall()]
    blocks = [r["blocked_id"] for r in conn.execute(
        "SELECT blocked_id FROM task_dependencies WHERE blocker_id = ?", (task_id,)
    ).fetchall()]
    contacts = [{"id": r["id"], "name": r["name"], "role": r["role"]} for r in conn.execute(
        "SELECT c.id, c.name, tc.role FROM contacts c JOIN task_contacts tc ON c.id = tc.contact_id WHERE tc.task_id = ?",
        (task_id,),
    ).fetchall()]
    return Task(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        status=row["status"],
        priority=row["priority"],
        goal_id=row["goal_id"],
        due_date=row["due_date"],
        blocked_reason=row["blocked_reason"],
        waiting_on=row["waiting_on"],
        archived_at=row["archived_at"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
        tags=tags,
        blocked_by=blocked_by,
        blocks=blocks,
        contacts=contacts,
    )


def create_task(
    title: str,
    description: str | None = None,
    priority: str = "medium",
    goal_id: int | None = None,
    due_date: str | None = None,
    tags: list[str] | None = None,
    blocked_by: list[int] | None = None,
    waiting_on: str | None = None,
) -> dict:
    """Create a new task.

    Args:
        title: Task title
        description: Task description
        priority: Priority level (high/medium/low)
        goal_id: Optional goal ID to link to
        due_date: Optional due date (YYYY-MM-DD)
        tags: Optional list of tags
        blocked_by: Optional list of task IDs that block this task
        waiting_on: Optional person/team this task is waiting on (auto-blocks)
    """
    conn = get_conn()

    # Auto-prefix title with goal name when linked to a goal
    if goal_id is not None:
        goal_row = conn.execute(
            "SELECT title FROM goals WHERE id = ?", (goal_id,)
        ).fetchone()
        if goal_row:
            prefix = f"{goal_row['title']}: "
            if not title.startswith(prefix):
                title = f"{prefix}{title}"

    cur = conn.execute(
        """INSERT INTO tasks (title, description, priority, goal_id, due_date, waiting_on)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (title, description, priority, goal_id, due_date, waiting_on),
    )
    task_id = cur.lastrowid

    if tags:
        conn.executemany(
            "INSERT INTO task_tags (task_id, tag) VALUES (?, ?)",
            [(task_id, tag) for tag in tags],
        )

    # Auto-block if waiting_on is set or has dependency blockers
    if waiting_on or blocked_by:
        if blocked_by:
            conn.executemany(
                "INSERT INTO task_dependencies (blocker_id, blocked_id) VALUES (?, ?)",
                [(bid, task_id) for bid in blocked_by],
            )
        conn.execute(
            "UPDATE tasks SET status = 'blocked' WHERE id = ?", (task_id,)
        )

    conn.commit()
    return get_task(task_id)


def update_task(
    task_id: int,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    goal_id: int | None = None,
    due_date: str | None = None,
    blocked_reason: str | None = None,
    waiting_on: str | None = None,
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    add_blocked_by: list[int] | None = None,
    remove_blocked_by: list[int] | None = None,
) -> dict:
    """Update a task's fields.

    Args:
        task_id: ID of the task to update
        title: New title
        description: New description
        status: New status (todo/in-progress/done/blocked)
        priority: New priority (high/medium/low)
        goal_id: New goal ID (-1 to unlink)
        due_date: New due date (YYYY-MM-DD)
        blocked_reason: Reason for blocked status
        waiting_on: Person/team this task is waiting on (auto-blocks when set, auto-unblocks when cleared to empty string)
        add_tags: Tags to add
        remove_tags: Tags to remove
        add_blocked_by: Task IDs to add as blockers
        remove_blocked_by: Task IDs to remove as blockers
    """
    conn = get_conn()
    updates = []
    params = []

    # Handle waiting_on before status so auto-block/unblock works
    waiting_on_set = False
    waiting_on_cleared = False
    if waiting_on is not None:
        if waiting_on == "":
            updates.append("waiting_on = NULL")
            waiting_on_cleared = True
        else:
            updates.append("waiting_on = ?")
            params.append(waiting_on)
            waiting_on_set = True

    if title is not None:
        updates.append("title = ?")
        params.append(title)
    if description is not None:
        updates.append("description = ?")
        params.append(description)
    if status is not None:
        updates.append("status = ?")
        params.append(status)
        if status == "done":
            updates.append("completed_at = datetime('now')")
        else:
            updates.append("completed_at = NULL")
    elif waiting_on_set:
        # Auto-block when waiting_on is set (and status not explicitly provided)
        updates.append("status = 'blocked'")
    elif waiting_on_cleared:
        # Auto-unblock when waiting_on is cleared (if no dependency blockers)
        open_blockers = conn.execute(
            """SELECT COUNT(*) AS cnt FROM task_dependencies td
               JOIN tasks t ON td.blocker_id = t.id
               WHERE td.blocked_id = ? AND t.status != 'done'""",
            (task_id,),
        ).fetchone()["cnt"]
        if open_blockers == 0:
            current = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if current and current["status"] == "blocked":
                updates.append("status = 'todo'")
                updates.append("blocked_reason = NULL")

    if priority is not None:
        updates.append("priority = ?")
        params.append(priority)
    if goal_id is not None:
        updates.append("goal_id = ?")
        params.append(None if goal_id == -1 else goal_id)
    if due_date is not None:
        updates.append("due_date = ?")
        params.append(due_date)
    if blocked_reason is not None:
        updates.append("blocked_reason = ?")
        params.append(blocked_reason if blocked_reason != "" else None)

    if updates:
        updates.append("updated_at = datetime('now')")
        params.append(task_id)
        conn.execute(
            f"UPDATE tasks SET {', '.join(updates)} WHERE id = ?",
            params,
        )

    if add_tags:
        conn.executemany(
            "INSERT OR IGNORE INTO task_tags (task_id, tag) VALUES (?, ?)",
            [(task_id, tag) for tag in add_tags],
        )
    if remove_tags:
        conn.executemany(
            "DELETE FROM task_tags WHERE task_id = ? AND tag = ?",
            [(task_id, tag) for tag in remove_tags],
        )
    if add_blocked_by:
        conn.executemany(
            "INSERT OR IGNORE INTO task_dependencies (blocker_id, blocked_id) VALUES (?, ?)",
            [(bid, task_id) for bid in add_blocked_by],
        )
    if remove_blocked_by:
        conn.executemany(
            "DELETE FROM task_dependencies WHERE blocker_id = ? AND blocked_id = ?",
            [(bid, task_id) for bid in remove_blocked_by],
        )

    # Auto-sync blocked status when dependencies changed
    if add_blocked_by or remove_blocked_by:
        _sync_blocked_status(task_id, conn)

    # Cascade unblock dependents when status changes to done
    if status == "done":
        dependents = conn.execute(
            "SELECT blocked_id FROM task_dependencies WHERE blocker_id = ?",
            (task_id,),
        ).fetchall()
        for dep in dependents:
            _sync_blocked_status(dep["blocked_id"], conn)

        # Auto-complete goal if all tasks under it are done
        task_row = conn.execute("SELECT goal_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if task_row and task_row["goal_id"]:
            _maybe_complete_goal(task_row["goal_id"], conn)

    conn.commit()
    return get_task(task_id)


def get_task(task_id: int) -> dict:
    """Get a single task with full details.

    Args:
        task_id: ID of the task to retrieve
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not row:
        return {"error": f"Task {task_id} not found"}
    return _row_to_task(row, conn).model_dump()


def list_tasks(
    status: str | None = None,
    priority: str | None = None,
    goal_id: int | None = None,
    tag: str | None = None,
    due_before: str | None = None,
    include_done: bool = False,
) -> list[dict]:
    """List tasks with optional filters.

    Args:
        status: Filter by status (todo/in-progress/done/blocked)
        priority: Filter by priority (high/medium/low)
        goal_id: Filter by goal ID
        tag: Filter by tag
        due_before: Filter tasks due before this date (YYYY-MM-DD)
        include_done: Include completed tasks (default False)
    """
    conn = get_conn()
    where = ["t.archived_at IS NULL"]
    params = []

    if status:
        where.append("t.status = ?")
        params.append(status)
    elif not include_done:
        where.append("t.status != 'done'")

    if priority:
        where.append("t.priority = ?")
        params.append(priority)
    if goal_id is not None:
        where.append("t.goal_id = ?")
        params.append(goal_id)
    if tag:
        where.append("t.id IN (SELECT task_id FROM task_tags WHERE tag = ?)")
        params.append(tag)
    if due_before:
        where.append("t.due_date IS NOT NULL AND t.due_date <= ?")
        params.append(due_before)

    clause = f" WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT * FROM tasks t{clause} ORDER BY t.created_at DESC", params
    ).fetchall()
    return [_row_to_task(r, conn).model_dump() for r in rows]


def complete_task(task_id: int) -> dict:
    """Mark a task as done and set completed_at. Auto-unblocks dependent tasks.
    Auto-completes the parent goal if all sibling tasks are done.

    Args:
        task_id: ID of the task to complete
    """
    conn = get_conn()
    conn.execute(
        "UPDATE tasks SET status = 'done', completed_at = datetime('now'), waiting_on = NULL, updated_at = datetime('now') WHERE id = ?",
        (task_id,),
    )

    # Cascade-unblock: sync status for every task this one was blocking
    dependents = conn.execute(
        "SELECT blocked_id FROM task_dependencies WHERE blocker_id = ?",
        (task_id,),
    ).fetchall()
    for dep in dependents:
        _sync_blocked_status(dep["blocked_id"], conn)

    # Auto-complete goal if all tasks under it are done
    task_row = conn.execute("SELECT goal_id FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if task_row and task_row["goal_id"]:
        _maybe_complete_goal(task_row["goal_id"], conn)

    conn.commit()
    return get_task(task_id)


def delete_task(task_id: int) -> dict:
    """Permanently remove a task.

    Args:
        task_id: ID of the task to delete
    """
    conn = get_conn()
    row = conn.execute("SELECT id, title FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if not row:
        return {"error": f"Task {task_id} not found"}
    conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
    conn.commit()
    return {"deleted": True, "id": row["id"], "title": row["title"]}


def merge_tasks(task_ids: list[int], title: str, description: str | None = None) -> dict:
    """Merge multiple tasks into one. Source tasks are archived (not deleted).

    The new task inherits: goal_id from first source, highest priority,
    earliest due_date, all tags and contacts (deduped), all dependencies.

    Args:
        task_ids: List of task IDs to merge
        title: Title for the merged task
        description: Optional description for the merged task
    """
    if len(task_ids) < 2:
        return {"error": "Need at least 2 task IDs to merge"}

    conn = get_conn()

    # Load source tasks
    placeholders = ",".join("?" * len(task_ids))
    sources = conn.execute(
        f"SELECT * FROM tasks WHERE id IN ({placeholders}) AND archived_at IS NULL",
        task_ids,
    ).fetchall()
    if len(sources) != len(task_ids):
        found = {r["id"] for r in sources}
        missing = [tid for tid in task_ids if tid not in found]
        return {"error": f"Tasks not found or already archived: {missing}"}

    # Determine inherited values
    priority_rank = {"high": 0, "medium": 1, "low": 2}
    best_priority = min(sources, key=lambda s: priority_rank.get(s["priority"], 1))["priority"]

    due_dates = [s["due_date"] for s in sources if s["due_date"]]
    earliest_due = min(due_dates) if due_dates else None

    goal_id = sources[0]["goal_id"]

    # Auto-prefix title with goal name
    final_title = title
    if goal_id is not None:
        goal_row = conn.execute("SELECT title FROM goals WHERE id = ?", (goal_id,)).fetchone()
        if goal_row:
            prefix = f"{goal_row['title']}: "
            if not final_title.startswith(prefix):
                final_title = f"{prefix}{final_title}"

    # Create merged task
    cur = conn.execute(
        """INSERT INTO tasks (title, description, priority, goal_id, due_date)
           VALUES (?, ?, ?, ?, ?)""",
        (final_title, description, best_priority, goal_id, earliest_due),
    )
    new_id = cur.lastrowid

    # Transfer tags (deduped)
    tags = conn.execute(
        f"SELECT DISTINCT tag FROM task_tags WHERE task_id IN ({placeholders})",
        task_ids,
    ).fetchall()
    if tags:
        conn.executemany(
            "INSERT OR IGNORE INTO task_tags (task_id, tag) VALUES (?, ?)",
            [(new_id, r["tag"]) for r in tags],
        )

    # Transfer contacts (deduped by contact_id, keep most important role)
    contacts = conn.execute(
        f"""SELECT contact_id, role FROM task_contacts
            WHERE task_id IN ({placeholders})
            ORDER BY CASE role WHEN 'action-needed' THEN 0 ELSE 1 END""",
        task_ids,
    ).fetchall()
    seen_contacts: set[int] = set()
    for c in contacts:
        if c["contact_id"] not in seen_contacts:
            conn.execute(
                "INSERT OR IGNORE INTO task_contacts (task_id, contact_id, role) VALUES (?, ?, ?)",
                (new_id, c["contact_id"], c["role"]),
            )
            seen_contacts.add(c["contact_id"])

    # Transfer dependencies: other tasks that blocked any source → block new task
    source_set = set(task_ids)
    incoming_deps = conn.execute(
        f"SELECT DISTINCT blocker_id FROM task_dependencies WHERE blocked_id IN ({placeholders})",
        task_ids,
    ).fetchall()
    for d in incoming_deps:
        if d["blocker_id"] not in source_set:
            conn.execute(
                "INSERT OR IGNORE INTO task_dependencies (blocker_id, blocked_id) VALUES (?, ?)",
                (d["blocker_id"], new_id),
            )

    # Transfer dependencies: tasks blocked by any source → blocked by new task
    outgoing_deps = conn.execute(
        f"SELECT DISTINCT blocked_id FROM task_dependencies WHERE blocker_id IN ({placeholders})",
        task_ids,
    ).fetchall()
    for d in outgoing_deps:
        if d["blocked_id"] not in source_set:
            conn.execute(
                "INSERT OR IGNORE INTO task_dependencies (blocker_id, blocked_id) VALUES (?, ?)",
                (new_id, d["blocked_id"]),
            )

    # Archive source tasks
    conn.execute(
        f"UPDATE tasks SET archived_at = datetime('now'), updated_at = datetime('now') WHERE id IN ({placeholders})",
        task_ids,
    )

    # Sync blocked status of the new task based on inherited dependencies
    _sync_blocked_status(new_id, conn)

    conn.commit()
    return get_task(new_id)
