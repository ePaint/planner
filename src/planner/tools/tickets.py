"""Ticket CRUD and workflow operations."""

from __future__ import annotations

import json

from planner.db import get_conn
from planner.models.ticket import Ticket

STEP_NAMES = {
    1: "Gather Context",
    2: "Codebase Analysis",
    3: "Create Plan",
    4: "Implement",
    5: "Verify",
    6: "Update Documentation",
    7: "Commit",
    8: "Jira Update",
}


def _snapshot(row) -> str:
    """Capture the current state fields as a JSON snapshot for the audit log."""
    return json.dumps({
        "status": row["status"],
        "current_step": row["current_step"],
        "step_name": row["step_name"],
        "completed_items": json.loads(row["completed_items"] or "[]"),
        "in_progress_item": row["in_progress_item"],
        "remaining_items": json.loads(row["remaining_items"] or "[]"),
        "key_decisions": json.loads(row["key_decisions"] or "[]"),
        "modified_files": json.loads(row["modified_files"] or "[]"),
    })


def _log(conn, ticket_id: int, event: str, content: str | None = None,
         from_step: int | None = None, to_step: int | None = None,
         snapshot: str | None = None) -> None:
    """Append an entry to the ticket audit log."""
    conn.execute(
        """INSERT INTO ticket_log (ticket_id, event, from_step, to_step, snapshot, content)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (ticket_id, event, from_step, to_step, snapshot, content),
    )


def _row_to_ticket(row, conn, log_limit: int = 20) -> Ticket:
    """Convert a database row to a Ticket model with tags, contacts, and log."""
    ticket_id = row["id"]

    tags = [r["tag"] for r in conn.execute(
        "SELECT tag FROM ticket_tags WHERE ticket_id = ?", (ticket_id,)
    ).fetchall()]

    contacts = [{"id": r["id"], "name": r["name"], "role": r["role"]} for r in conn.execute(
        """SELECT c.id, c.name, tc.role FROM contacts c
           JOIN ticket_contacts tc ON c.id = tc.contact_id
           WHERE tc.ticket_id = ?""",
        (ticket_id,),
    ).fetchall()]

    log_rows = conn.execute(
        "SELECT * FROM ticket_log WHERE ticket_id = ? ORDER BY created_at DESC LIMIT ?",
        (ticket_id, log_limit),
    ).fetchall()
    log = [{"id": r["id"], "event": r["event"], "from_step": r["from_step"],
            "to_step": r["to_step"], "content": r["content"], "created_at": r["created_at"]}
           for r in log_rows]

    return Ticket(
        id=row["id"],
        jira_key=row["jira_key"],
        title=row["title"],
        description=row["description"],
        project_path=row["project_path"],
        branch=row["branch"],
        plan_file=row["plan_file"],
        status=row["status"],
        current_step=row["current_step"],
        step_name=row["step_name"],
        completed_items=json.loads(row["completed_items"] or "[]"),
        in_progress_item=row["in_progress_item"],
        remaining_items=json.loads(row["remaining_items"] or "[]"),
        key_decisions=json.loads(row["key_decisions"] or "[]"),
        modified_files=json.loads(row["modified_files"] or "[]"),
        commit_hash=row["commit_hash"],
        jira_comment_id=row["jira_comment_id"],
        priority=row["priority"],
        goal_id=row["goal_id"],
        blocked_reason=row["blocked_reason"],
        waiting_on=row["waiting_on"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        completed_at=row["completed_at"],
        paused_at=row["paused_at"],
        tags=tags,
        contacts=contacts,
        log=log,
    )


def create_ticket(
    title: str,
    jira_key: str | None = None,
    description: str | None = None,
    project_path: str | None = None,
    branch: str = "main",
    priority: str = "medium",
    goal_id: int | None = None,
    tags: list[str] | None = None,
) -> dict:
    """Create a new ticket and log the creation event.

    Args:
        title: Ticket title (e.g., "[TUTOR-612] Auto-focus chat input")
        jira_key: Optional Jira issue key (e.g., "TUTOR-612")
        description: Original description (never overwritten by state updates)
        project_path: Absolute path to the project root
        branch: Git branch (default "main")
        priority: Priority level (high/medium/low)
        goal_id: Optional goal ID to link to
        tags: Optional list of tags
    """
    conn = get_conn()
    step_name = STEP_NAMES.get(1, "Gather Context")

    cur = conn.execute(
        """INSERT INTO tickets
           (title, jira_key, description, project_path, branch, priority, goal_id,
            current_step, step_name, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, 'analyzing')""",
        (title, jira_key, description, project_path, branch, priority, goal_id, step_name),
    )
    ticket_id = cur.lastrowid

    if tags:
        conn.executemany(
            "INSERT INTO ticket_tags (ticket_id, tag) VALUES (?, ?)",
            [(ticket_id, tag) for tag in tags],
        )

    _log(conn, ticket_id, "created", content=f"Ticket created: {title}", to_step=1)
    conn.commit()
    return get_ticket(ticket_id)


def get_ticket(ticket_id: int) -> dict:
    """Get a ticket with full details including tags, contacts, and audit log.

    Args:
        ticket_id: ID of the ticket to retrieve
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}
    return _row_to_ticket(row, conn).model_dump()


def update_ticket(
    ticket_id: int,
    title: str | None = None,
    plan_file: str | None = None,
    branch: str | None = None,
    priority: str | None = None,
    goal_id: int | None = None,
    blocked_reason: str | None = None,
    waiting_on: str | None = None,
    in_progress_item: str | None = None,
    commit_hash: str | None = None,
    jira_comment_id: str | None = None,
    add_completed: list[str] | None = None,
    add_remaining: list[str] | None = None,
    remove_remaining: list[str] | None = None,
    set_remaining: list[str] | None = None,
    add_decisions: list[str] | None = None,
    add_files: list[str] | None = None,
    remove_files: list[str] | None = None,
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
) -> dict:
    """Update a ticket's fields. JSON arrays are merged, not replaced.

    Args:
        ticket_id: ID of the ticket to update
        title: New title
        plan_file: Path to the plan file
        branch: Git branch
        priority: Priority level (high/medium/low)
        goal_id: Goal ID (-1 to unlink)
        blocked_reason: Reason for blocked status
        waiting_on: Person/team blocking (empty string to clear and unblock)
        in_progress_item: Current work item
        commit_hash: Final commit SHA
        jira_comment_id: Jira comment ID
        add_completed: Items to append to completed_items
        add_remaining: Items to append to remaining_items
        remove_remaining: Items to remove from remaining_items
        set_remaining: Replace remaining_items entirely (use only on initial plan setup)
        add_decisions: Decisions to append to key_decisions
        add_files: Files to append to modified_files
        remove_files: Files to remove from modified_files
        add_tags: Tags to add
        remove_tags: Tags to remove
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}

    updates = []
    params = []
    changes = []

    if title is not None:
        updates.append("title = ?")
        params.append(title)
    if plan_file is not None:
        updates.append("plan_file = ?")
        params.append(plan_file)
    if branch is not None:
        updates.append("branch = ?")
        params.append(branch)
    if priority is not None:
        updates.append("priority = ?")
        params.append(priority)
    if goal_id is not None:
        updates.append("goal_id = ?")
        params.append(None if goal_id == -1 else goal_id)
    if commit_hash is not None:
        updates.append("commit_hash = ?")
        params.append(commit_hash)
    if jira_comment_id is not None:
        updates.append("jira_comment_id = ?")
        params.append(jira_comment_id)
    if in_progress_item is not None:
        updates.append("in_progress_item = ?")
        val = in_progress_item if in_progress_item != "" else None
        params.append(val)

    # waiting_on with auto-block/unblock
    if waiting_on is not None:
        if waiting_on == "":
            updates.append("waiting_on = NULL")
            if row["status"] == "blocked":
                updates.append("status = 'implementing'")
                updates.append("blocked_reason = NULL")
                changes.append("Unblocked")
        else:
            updates.append("waiting_on = ?")
            params.append(waiting_on)
            updates.append("status = 'blocked'")
            changes.append(f"Blocked on {waiting_on}")

    if blocked_reason is not None:
        updates.append("blocked_reason = ?")
        params.append(blocked_reason if blocked_reason != "" else None)

    # JSON array merges
    if add_completed:
        current = json.loads(row["completed_items"] or "[]")
        current.extend(add_completed)
        updates.append("completed_items = ?")
        params.append(json.dumps(current))
        changes.append(f"Completed: {', '.join(add_completed)}")

    if set_remaining is not None:
        updates.append("remaining_items = ?")
        params.append(json.dumps(set_remaining))
    elif add_remaining or remove_remaining:
        current = json.loads(row["remaining_items"] or "[]")
        if remove_remaining:
            remove_set = set(remove_remaining)
            current = [item for item in current if item not in remove_set]
        if add_remaining:
            current.extend(add_remaining)
        updates.append("remaining_items = ?")
        params.append(json.dumps(current))

    if add_decisions:
        current = json.loads(row["key_decisions"] or "[]")
        current.extend(add_decisions)
        updates.append("key_decisions = ?")
        params.append(json.dumps(current))
        changes.append(f"Decision: {', '.join(add_decisions)}")

    if add_files or remove_files:
        current = json.loads(row["modified_files"] or "[]")
        if remove_files:
            remove_set = set(remove_files)
            current = [f for f in current if f not in remove_set]
        if add_files:
            current.extend(add_files)
        updates.append("modified_files = ?")
        params.append(json.dumps(current))

    if updates:
        updates.append("updated_at = datetime('now')")
        params.append(ticket_id)
        conn.execute(
            f"UPDATE tickets SET {', '.join(updates)} WHERE id = ?",
            params,
        )

    if add_tags:
        conn.executemany(
            "INSERT OR IGNORE INTO ticket_tags (ticket_id, tag) VALUES (?, ?)",
            [(ticket_id, tag) for tag in add_tags],
        )
    if remove_tags:
        conn.executemany(
            "DELETE FROM ticket_tags WHERE ticket_id = ? AND tag = ?",
            [(ticket_id, tag) for tag in remove_tags],
        )

    if changes:
        _log(conn, ticket_id, "updated", content="; ".join(changes))

    conn.commit()
    return get_ticket(ticket_id)


def list_tickets(
    status: str | None = None,
    project_path: str | None = None,
    jira_key: str | None = None,
    goal_id: int | None = None,
    tag: str | None = None,
    include_done: bool = False,
) -> list[dict]:
    """List tickets with optional filters. Excludes done tickets by default.

    Args:
        status: Filter by status
        project_path: Filter by project path (substring match)
        jira_key: Filter by Jira key (exact match)
        goal_id: Filter by goal ID
        tag: Filter by tag
        include_done: Include completed tickets (default False)
    """
    conn = get_conn()
    where = []
    params = []

    if status:
        where.append("t.status = ?")
        params.append(status)
    elif not include_done:
        where.append("t.status != 'done'")

    if project_path:
        where.append("t.project_path LIKE ?")
        params.append(f"%{project_path}%")
    if jira_key:
        where.append("t.jira_key = ?")
        params.append(jira_key)
    if goal_id is not None:
        where.append("t.goal_id = ?")
        params.append(goal_id)
    if tag:
        where.append("t.id IN (SELECT ticket_id FROM ticket_tags WHERE tag = ?)")
        params.append(tag)

    clause = f" WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT * FROM tickets t{clause} ORDER BY t.created_at DESC", params
    ).fetchall()
    return [_row_to_ticket(r, conn, log_limit=5).model_dump() for r in rows]


def advance_ticket(ticket_id: int, next_step: int | None = None) -> dict:
    """Advance a ticket to the next step. Snapshots current state before advancing.

    Moves in_progress_item to completed_items, increments step, updates step_name.
    The pre-advance snapshot is stored in the audit log for revert support.

    Args:
        ticket_id: ID of the ticket to advance
        next_step: Explicit step to advance to (default: current_step + 1)
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}

    current = row["current_step"]
    target = next_step if next_step is not None else current + 1

    if target <= current:
        return {"error": f"Cannot advance from step {current} to {target}. Use revert_ticket to go back."}
    if target > 8:
        return {"error": f"Step {target} exceeds maximum (8). Use complete_ticket instead."}

    # Snapshot current state before advancing
    snap = _snapshot(row)

    # Move in_progress_item to completed if present
    completed = json.loads(row["completed_items"] or "[]")
    if row["in_progress_item"]:
        completed.append(row["in_progress_item"])

    step_name = STEP_NAMES.get(target, f"Step {target}")

    # Map step to status
    status_map = {
        1: "analyzing", 2: "planning", 3: "planning",
        4: "implementing", 5: "verifying", 6: "documenting",
        7: "committing", 8: "committing",
    }
    new_status = status_map.get(target, "implementing")

    conn.execute(
        """UPDATE tickets SET
           current_step = ?, step_name = ?, status = ?,
           completed_items = ?, in_progress_item = NULL,
           updated_at = datetime('now')
           WHERE id = ?""",
        (target, step_name, new_status, json.dumps(completed), ticket_id),
    )

    _log(conn, ticket_id, "step_changed",
         content=f"{STEP_NAMES.get(current, f'Step {current}')} → {step_name}",
         from_step=current, to_step=target, snapshot=snap)

    conn.commit()
    return get_ticket(ticket_id)


def revert_ticket(ticket_id: int, to_step: int) -> dict:
    """Revert a ticket to a previous step by restoring state from the audit log.

    Finds the snapshot taken when the ticket last left the target step and
    restores all state fields from it. Creates a "reverted" log entry.

    Args:
        ticket_id: ID of the ticket to revert
        to_step: Step number to revert to (1-8)
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}

    current = row["current_step"]
    if to_step >= current:
        return {"error": f"Cannot revert from step {current} to {to_step}. Target must be a previous step."}
    if to_step < 1:
        return {"error": "Cannot revert before step 1."}

    # Find the snapshot from when we left to_step (the advance that moved us FROM to_step)
    log_row = conn.execute(
        """SELECT snapshot FROM ticket_log
           WHERE ticket_id = ? AND event = 'step_changed' AND from_step = ?
           ORDER BY created_at DESC LIMIT 1""",
        (ticket_id, to_step),
    ).fetchone()

    if not log_row or not log_row["snapshot"]:
        return {"error": f"No snapshot found for step {to_step}. Cannot revert without history."}

    snap = json.loads(log_row["snapshot"])

    # Snapshot current state before reverting
    current_snap = _snapshot(row)

    # Restore state from the snapshot
    conn.execute(
        """UPDATE tickets SET
           current_step = ?, step_name = ?, status = ?,
           completed_items = ?, in_progress_item = ?,
           remaining_items = ?, key_decisions = ?, modified_files = ?,
           updated_at = datetime('now')
           WHERE id = ?""",
        (
            to_step,
            snap.get("step_name", STEP_NAMES.get(to_step)),
            snap.get("status", "analyzing"),
            json.dumps(snap.get("completed_items", [])),
            snap.get("in_progress_item"),
            json.dumps(snap.get("remaining_items", [])),
            json.dumps(snap.get("key_decisions", [])),
            json.dumps(snap.get("modified_files", [])),
            ticket_id,
        ),
    )

    _log(conn, ticket_id, "reverted",
         content=f"Reverted from {STEP_NAMES.get(current, f'Step {current}')} back to {STEP_NAMES.get(to_step, f'Step {to_step}')}",
         from_step=current, to_step=to_step, snapshot=current_snap)

    conn.commit()
    return get_ticket(ticket_id)


def pause_ticket(ticket_id: int) -> dict:
    """Pause a ticket. Sets status to 'paused' and records the timestamp.

    Args:
        ticket_id: ID of the ticket to pause
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}

    snap = _snapshot(row)

    conn.execute(
        """UPDATE tickets SET status = 'paused', paused_at = datetime('now'),
           updated_at = datetime('now') WHERE id = ?""",
        (ticket_id,),
    )

    step = row["current_step"]
    _log(conn, ticket_id, "paused",
         content=f"Paused at {STEP_NAMES.get(step, f'Step {step}')}",
         from_step=step, snapshot=snap)

    conn.commit()
    return get_ticket(ticket_id)


def complete_ticket(ticket_id: int, commit_hash: str | None = None) -> dict:
    """Mark a ticket as done. Records commit hash and completion timestamp.

    Args:
        ticket_id: ID of the ticket to complete
        commit_hash: Optional final commit SHA
    """
    conn = get_conn()
    row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
    if not row:
        return {"error": f"Ticket {ticket_id} not found"}

    updates = "status = 'done', completed_at = datetime('now'), updated_at = datetime('now')"
    params = []
    if commit_hash:
        updates += ", commit_hash = ?"
        params.append(commit_hash)
    params.append(ticket_id)

    conn.execute(f"UPDATE tickets SET {updates} WHERE id = ?", params)

    content = "Ticket completed"
    if commit_hash:
        content += f" (commit: {commit_hash})"

    _log(conn, ticket_id, "done", content=content,
         from_step=row["current_step"])

    conn.commit()
    return get_ticket(ticket_id)
