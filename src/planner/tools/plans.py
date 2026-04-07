"""Daily/weekly plan management."""

from __future__ import annotations

from planner.db import get_conn
from planner.models.plan import Plan, PlanEntry


def _row_to_plan(row: dict, conn) -> Plan:
    """Convert a database row to a Plan model with entries."""
    entry_rows = conn.execute(
        """SELECT pe.*, t.title as task_title
           FROM plan_entries pe
           JOIN tasks t ON pe.task_id = t.id
           WHERE pe.plan_id = ?
           ORDER BY pe.position""",
        (row["id"],),
    ).fetchall()
    entries = [
        PlanEntry(
            id=e["id"],
            plan_id=e["plan_id"],
            task_id=e["task_id"],
            task_title=e["task_title"],
            position=e["position"],
            notes=e["notes"],
            completed=bool(e["completed"]),
        )
        for e in entry_rows
    ]
    return Plan(
        id=row["id"],
        plan_date=row["plan_date"],
        plan_type=row["plan_type"],
        notes=row["notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        entries=entries,
    )


def create_plan(
    plan_date: str,
    plan_type: str = "daily",
    task_ids: list[int] | None = None,
    notes: str | None = None,
) -> dict:
    """Create a daily or weekly plan.

    Args:
        plan_date: Date for the plan (YYYY-MM-DD)
        plan_type: Plan type (daily/weekly)
        task_ids: List of task IDs to include in order
        notes: Optional plan notes
    """
    conn = get_conn()

    # Upsert: delete existing plan for this date/type
    existing = conn.execute(
        "SELECT id FROM plans WHERE plan_date = ? AND plan_type = ?",
        (plan_date, plan_type),
    ).fetchone()
    if existing:
        conn.execute("DELETE FROM plans WHERE id = ?", (existing["id"],))

    cur = conn.execute(
        "INSERT INTO plans (plan_date, plan_type, notes) VALUES (?, ?, ?)",
        (plan_date, plan_type, notes),
    )
    plan_id = cur.lastrowid

    if task_ids:
        conn.executemany(
            "INSERT INTO plan_entries (plan_id, task_id, position) VALUES (?, ?, ?)",
            [(plan_id, tid, i) for i, tid in enumerate(task_ids)],
        )

    conn.commit()
    row = conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
    return _row_to_plan(row, conn).model_dump()


def get_plan(
    plan_date: str,
    plan_type: str = "daily",
) -> dict:
    """Get a plan for a given date and type.

    Args:
        plan_date: Date to look up (YYYY-MM-DD)
        plan_type: Plan type (daily/weekly)
    """
    conn = get_conn()
    row = conn.execute(
        "SELECT * FROM plans WHERE plan_date = ? AND plan_type = ?",
        (plan_date, plan_type),
    ).fetchone()
    if not row:
        return {"error": f"No {plan_type} plan found for {plan_date}"}
    return _row_to_plan(row, conn).model_dump()
