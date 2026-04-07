"""Contact CRUD and link/unlink operations."""

from __future__ import annotations

from planner.db import get_conn
from planner.models.contact import Contact, TaskLink


def _row_to_contact(row: dict, conn) -> Contact:
    """Convert a database row to a Contact model with linked tasks/goals."""
    contact_id = row["id"]
    linked_tasks = [
        TaskLink(task_id=r["task_id"], role=r["role"])
        for r in conn.execute(
            "SELECT task_id, role FROM task_contacts WHERE contact_id = ?", (contact_id,)
        ).fetchall()
    ]
    linked_goals = [r["goal_id"] for r in conn.execute(
        "SELECT goal_id FROM goal_contacts WHERE contact_id = ?", (contact_id,)
    ).fetchall()]
    return Contact(
        id=row["id"],
        name=row["name"],
        email=row["email"],
        role=row["role"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        linked_tasks=linked_tasks,
        linked_goals=linked_goals,
    )


def create_contact(
    name: str,
    email: str | None = None,
    role: str | None = None,
) -> dict:
    """Create a new contact.

    Args:
        name: Contact name
        email: Optional email address
        role: Optional role/title
    """
    conn = get_conn()
    cur = conn.execute(
        "INSERT INTO contacts (name, email, role) VALUES (?, ?, ?)",
        (name, email, role),
    )
    conn.commit()
    return get_contact(cur.lastrowid)


def list_contacts(name: str | None = None) -> list[dict]:
    """List contacts with optional name filter.

    Args:
        name: Optional substring filter on name (case-insensitive)
    """
    conn = get_conn()
    if name:
        rows = conn.execute(
            "SELECT * FROM contacts WHERE name LIKE ? ORDER BY name",
            (f"%{name}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM contacts ORDER BY name"
        ).fetchall()
    return [_row_to_contact(r, conn).model_dump() for r in rows]


def get_contact(contact_id: int) -> dict:
    """Get a single contact with full details.

    Args:
        contact_id: ID of the contact to retrieve
    """
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM contacts WHERE id = ?", (contact_id,)
    ).fetchone()
    if not row:
        return {"error": f"Contact {contact_id} not found"}
    return _row_to_contact(row, conn).model_dump()


def update_contact(
    contact_id: int,
    name: str | None = None,
    email: str | None = None,
    role: str | None = None,
) -> dict:
    """Update a contact's fields.

    Args:
        contact_id: ID of the contact to update
        name: New name
        email: New email
        role: New role
    """
    conn = get_conn()
    updates = []
    params = []

    if name is not None:
        updates.append("name = ?")
        params.append(name)
    if email is not None:
        updates.append("email = ?")
        params.append(email)
    if role is not None:
        updates.append("role = ?")
        params.append(role)

    if updates:
        updates.append("updated_at = datetime('now')")
        params.append(contact_id)
        conn.execute(
            f"UPDATE contacts SET {', '.join(updates)} WHERE id = ?",
            params,
        )
        conn.commit()

    return get_contact(contact_id)


def delete_contact(contact_id: int) -> dict:
    """Permanently remove a contact.

    Args:
        contact_id: ID of the contact to delete
    """
    conn = get_conn()
    row = conn.execute(
        "SELECT id, name FROM contacts WHERE id = ?", (contact_id,)
    ).fetchone()
    if not row:
        return {"error": f"Contact {contact_id} not found"}
    conn.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))
    conn.commit()
    return {"deleted": True, "id": row["id"], "name": row["name"]}


def link_contact(
    contact_id: int,
    task_id: int | None = None,
    goal_id: int | None = None,
    role: str = "stakeholder",
) -> dict:
    """Link a contact to a task, goal, or both.

    Args:
        contact_id: ID of the contact
        task_id: Optional task ID to link
        goal_id: Optional goal ID to link
        role: Role for task link - 'stakeholder' (wants updates) or 'action-needed' (I need something from them)
    """
    conn = get_conn()
    if task_id is not None:
        existing = conn.execute(
            "SELECT 1 FROM task_contacts WHERE task_id = ? AND contact_id = ?",
            (task_id, contact_id),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE task_contacts SET role = ? WHERE task_id = ? AND contact_id = ?",
                (role, task_id, contact_id),
            )
        else:
            conn.execute(
                "INSERT INTO task_contacts (task_id, contact_id, role) VALUES (?, ?, ?)",
                (task_id, contact_id, role),
            )
    if goal_id is not None:
        conn.execute(
            "INSERT OR IGNORE INTO goal_contacts (goal_id, contact_id) VALUES (?, ?)",
            (goal_id, contact_id),
        )
    conn.commit()
    return get_contact(contact_id)


def unlink_contact(
    contact_id: int,
    task_id: int | None = None,
    goal_id: int | None = None,
) -> dict:
    """Unlink a contact from a task, goal, or both.

    Args:
        contact_id: ID of the contact
        task_id: Optional task ID to unlink
        goal_id: Optional goal ID to unlink
    """
    conn = get_conn()
    if task_id is not None:
        conn.execute(
            "DELETE FROM task_contacts WHERE task_id = ? AND contact_id = ?",
            (task_id, contact_id),
        )
    if goal_id is not None:
        conn.execute(
            "DELETE FROM goal_contacts WHERE goal_id = ? AND contact_id = ?",
            (goal_id, contact_id),
        )
    conn.commit()
    return get_contact(contact_id)
