"""Planner MCP Server - Personal task, goal, session, and plan management."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP

from planner.tools import tasks, goals, sessions, plans, suggestions, contacts, tickets

mcp = FastMCP("planner")

# ── Tasks (7 tools) ──────────────────────────────────────────────────────────


@mcp.tool()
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
        waiting_on: Person/team this task is waiting on (auto-sets status to blocked)
    """
    return tasks.create_task(
        title=title,
        description=description,
        priority=priority,
        goal_id=goal_id,
        due_date=due_date,
        tags=tags,
        blocked_by=blocked_by,
        waiting_on=waiting_on,
    )


@mcp.tool()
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
        waiting_on: Person/team this task is waiting on (auto-blocks when set, pass empty string to clear and auto-unblock)
        add_tags: Tags to add
        remove_tags: Tags to remove
        add_blocked_by: Task IDs to add as blockers
        remove_blocked_by: Task IDs to remove as blockers
    """
    return tasks.update_task(
        task_id=task_id,
        title=title,
        description=description,
        status=status,
        priority=priority,
        goal_id=goal_id,
        due_date=due_date,
        blocked_reason=blocked_reason,
        waiting_on=waiting_on,
        add_tags=add_tags,
        remove_tags=remove_tags,
        add_blocked_by=add_blocked_by,
        remove_blocked_by=remove_blocked_by,
    )


@mcp.tool()
def get_task(task_id: int) -> dict:
    """Get a single task with full details including tags and dependencies.

    Args:
        task_id: ID of the task to retrieve
    """
    return tasks.get_task(task_id)


@mcp.tool()
def list_tasks(
    status: str | None = None,
    priority: str | None = None,
    goal_id: int | None = None,
    tag: str | None = None,
    due_before: str | None = None,
    include_done: bool = False,
) -> list[dict]:
    """List tasks with optional filters. Excludes done tasks by default.

    Args:
        status: Filter by status (todo/in-progress/done/blocked)
        priority: Filter by priority (high/medium/low)
        goal_id: Filter by goal ID
        tag: Filter by tag
        due_before: Filter tasks due before this date (YYYY-MM-DD)
        include_done: Include completed tasks (default False)
    """
    return tasks.list_tasks(
        status=status,
        priority=priority,
        goal_id=goal_id,
        tag=tag,
        due_before=due_before,
        include_done=include_done,
    )


@mcp.tool()
def complete_task(task_id: int) -> dict:
    """Mark a task as done and set completed_at timestamp.

    Args:
        task_id: ID of the task to complete
    """
    return tasks.complete_task(task_id)


@mcp.tool()
def delete_task(task_id: int) -> dict:
    """Permanently remove a task.

    Args:
        task_id: ID of the task to delete
    """
    return tasks.delete_task(task_id)


@mcp.tool()
def merge_tasks(task_ids: list[int], title: str, description: str | None = None) -> dict:
    """Merge multiple tasks into one. Source tasks are archived (preserved for history).

    The merged task inherits: goal_id from first source, highest priority,
    earliest due_date, all tags and contacts (deduped), all dependencies.

    Args:
        task_ids: List of task IDs to merge (minimum 2)
        title: Title for the merged task
        description: Optional description for the merged task
    """
    return tasks.merge_tasks(task_ids=task_ids, title=title, description=description)


# ── Tickets (8 tools) ────────────────────────────────────────────────────────


@mcp.tool()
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
    """Create a new work ticket for end-to-end issue tracking.

    Tickets track structured workflow state (steps, completed items, decisions,
    modified files) with an append-only audit log. Use for Jira issues or
    manually described bugs/features worked via the work-ticket skill.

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
    return tickets.create_ticket(
        title=title, jira_key=jira_key, description=description,
        project_path=project_path, branch=branch, priority=priority,
        goal_id=goal_id, tags=tags,
    )


@mcp.tool()
def get_ticket(ticket_id: int) -> dict:
    """Get a ticket with full details: structured state, tags, contacts, and audit log.

    This is the resume tool — returns everything needed to continue working on a
    paused ticket in a new session.

    Args:
        ticket_id: ID of the ticket to retrieve
    """
    return tickets.get_ticket(ticket_id)


@mcp.tool()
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
    return tickets.update_ticket(
        ticket_id=ticket_id, title=title, plan_file=plan_file, branch=branch,
        priority=priority, goal_id=goal_id, blocked_reason=blocked_reason,
        waiting_on=waiting_on, in_progress_item=in_progress_item,
        commit_hash=commit_hash, jira_comment_id=jira_comment_id,
        add_completed=add_completed, add_remaining=add_remaining,
        remove_remaining=remove_remaining, set_remaining=set_remaining,
        add_decisions=add_decisions, add_files=add_files, remove_files=remove_files,
        add_tags=add_tags, remove_tags=remove_tags,
    )


@mcp.tool()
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
        status: Filter by status (analyzing/planning/implementing/verifying/documenting/committing/done/paused/blocked)
        project_path: Filter by project path (substring match)
        jira_key: Filter by Jira key (exact match)
        goal_id: Filter by goal ID
        tag: Filter by tag
        include_done: Include completed tickets (default False)
    """
    return tickets.list_tickets(
        status=status, project_path=project_path, jira_key=jira_key,
        goal_id=goal_id, tag=tag, include_done=include_done,
    )


@mcp.tool()
def advance_ticket(ticket_id: int, next_step: int | None = None) -> dict:
    """Advance a ticket to the next workflow step.

    Snapshots current state before advancing (for revert support). Moves
    in_progress_item to completed_items, increments step, updates status.

    Steps: 1=Gather Context, 2=Codebase Analysis, 3=Create Plan,
    4=Implement, 5=Verify, 6=Update Documentation, 7=Commit, 8=Jira Update.

    Args:
        ticket_id: ID of the ticket to advance
        next_step: Explicit step to advance to (default: current_step + 1)
    """
    return tickets.advance_ticket(ticket_id=ticket_id, next_step=next_step)


@mcp.tool()
def revert_ticket(ticket_id: int, to_step: int) -> dict:
    """Revert a ticket to a previous step by restoring state from the audit log.

    Finds the snapshot taken when the ticket last left the target step and
    restores all state fields. Also snapshots the current state before reverting.

    Args:
        ticket_id: ID of the ticket to revert
        to_step: Step number to revert to (must be less than current step)
    """
    return tickets.revert_ticket(ticket_id=ticket_id, to_step=to_step)


@mcp.tool()
def pause_ticket(ticket_id: int) -> dict:
    """Pause a ticket. Snapshots state and sets status to 'paused'.

    Args:
        ticket_id: ID of the ticket to pause
    """
    return tickets.pause_ticket(ticket_id)


@mcp.tool()
def complete_ticket(ticket_id: int, commit_hash: str | None = None) -> dict:
    """Mark a ticket as done. Records commit hash and completion timestamp.

    Args:
        ticket_id: ID of the ticket to complete
        commit_hash: Optional final commit SHA
    """
    return tickets.complete_ticket(ticket_id=ticket_id, commit_hash=commit_hash)


# ── Goals (3 tools) ──────────────────────────────────────────────────────────


@mcp.tool()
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
    return goals.create_goal(title=title, description=description, target_date=target_date, jira_key=jira_key)


@mcp.tool()
def list_goals(status: str | None = None) -> list[dict]:
    """List goals with computed progress (task_count, tasks_done, progress_pct).

    Args:
        status: Filter by status (active/completed/abandoned). Defaults to all.
    """
    return goals.list_goals(status=status)


@mcp.tool()
def update_goal(
    goal_id: int,
    title: str | None = None,
    description: str | None = None,
    status: str | None = None,
    target_date: str | None = None,
    jira_key: str | None = None,
) -> dict:
    """Update a goal's fields or mark completed/abandoned.

    Args:
        goal_id: ID of the goal to update
        title: New title
        description: New description
        status: New status (active/completed/abandoned)
        target_date: New target date (YYYY-MM-DD)
        jira_key: Jira issue key for time tracking (e.g. CS-46)
    """
    return goals.update_goal(
        goal_id=goal_id,
        title=title,
        description=description,
        status=status,
        target_date=target_date,
        jira_key=jira_key,
    )


# ── Contacts (5 tools) ───────────────────────────────────────────────────────


@mcp.tool()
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
    return contacts.create_contact(name=name, email=email, role=role)


@mcp.tool()
def list_contacts(name: str | None = None) -> list[dict]:
    """List contacts with optional name filter.

    Args:
        name: Optional substring filter on name (case-insensitive)
    """
    return contacts.list_contacts(name=name)


@mcp.tool()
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
    return contacts.update_contact(
        contact_id=contact_id, name=name, email=email, role=role
    )


@mcp.tool()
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
    return contacts.link_contact(
        contact_id=contact_id, task_id=task_id, goal_id=goal_id, role=role
    )


@mcp.tool()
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
    return contacts.unlink_contact(
        contact_id=contact_id, task_id=task_id, goal_id=goal_id
    )


@mcp.tool()
def delete_contact(contact_id: int) -> dict:
    """Permanently remove a contact.

    Args:
        contact_id: ID of the contact to delete
    """
    return contacts.delete_contact(contact_id=contact_id)


# ── Sessions (3 tools) ───────────────────────────────────────────────────────


@mcp.tool()
def start_session(project_context: str | None = None) -> dict:
    """Begin a new session. Auto-closes any stale open session.

    Args:
        project_context: Optional context about what project/area you're working on
    """
    return sessions.start_session(project_context=project_context)


@mcp.tool()
def add_session_note(content: str, task_id: int | None = None) -> dict:
    """Log what happened in the current session, optionally linked to a task.

    Args:
        content: Note content describing what happened
        task_id: Optional task ID this note relates to
    """
    return sessions.add_session_note(content=content, task_id=task_id)


@mcp.tool()
def end_session(summary: str | None = None) -> dict:
    """Close the current session with a summary.

    Args:
        summary: Summary of what was accomplished
    """
    return sessions.end_session(summary=summary)


# ── Plans (2 tools) ──────────────────────────────────────────────────────────


@mcp.tool()
def create_plan(
    plan_date: str,
    plan_type: str = "daily",
    task_ids: list[int] | None = None,
    notes: str | None = None,
) -> dict:
    """Create a daily or weekly plan with tasks.

    Args:
        plan_date: Date for the plan (YYYY-MM-DD)
        plan_type: Plan type (daily/weekly)
        task_ids: List of task IDs to include in order
        notes: Optional plan notes
    """
    return plans.create_plan(
        plan_date=plan_date,
        plan_type=plan_type,
        task_ids=task_ids,
        notes=notes,
    )


@mcp.tool()
def get_plan(plan_date: str, plan_type: str = "daily") -> dict:
    """Retrieve a plan for a given date and type.

    Args:
        plan_date: Date to look up (YYYY-MM-DD)
        plan_type: Plan type (daily/weekly)
    """
    return plans.get_plan(plan_date=plan_date, plan_type=plan_type)


# ── Intelligence (2 tools) ───────────────────────────────────────────────────


@mcp.tool()
def whats_next(context: str | None = None, limit: int = 5) -> list[dict]:
    """Smart task suggestions scored by priority, urgency, continuity, and impact.

    Scoring (0-100):
    - Priority: high=35, medium=20, low=5
    - Due date urgency: overdue=35, today=33, <=3d=28, <=7d=20, <=14d=10
    - Continuity: +15 if worked on in last session
    - Dependency unlock: +5 per task it unblocks (max 15)

    Args:
        context: Optional context filter (matches task title, description, or tags)
        limit: Maximum suggestions to return (default 5)
    """
    return suggestions.whats_next(context=context, limit=limit)


@mcp.tool()
def get_context() -> dict:
    """Get overview for session pickup: last session summary, open session,
    today's plan, in-progress tasks, overdue tasks, recent completions,
    and goal progress.
    """
    return suggestions.get_context()


@mcp.tool()
def meeting_prep(contact_id: int) -> dict:
    """Generate a meeting prep briefing for a contact.

    Returns:
    - updates: tasks where they're a stakeholder (share progress)
    - ask_about: tasks where action is needed from them
    - their_goals: linked goals with progress stats
    - recent_notes: session notes on linked tasks (last 7 days)
    - activity: broader context (recent completions, in-progress,
      blocked tasks, session summaries) for general status updates

    Args:
        contact_id: ID of the contact to prep for
    """
    return suggestions.meeting_prep(contact_id=contact_id)


@mcp.tool()
def time_allocation_snapshot(week_of: str | None = None) -> list[dict]:
    """Get per-goal activity metrics for a specific week, for goals linked to Jira issues.

    Returns session note counts, task completions, in-progress/blocked counts,
    and activity flags scoped to the Mon–Sun window containing the given date.
    Used to inform Jira time tracking weight allocation.

    Args:
        week_of: Date within the target week (YYYY-MM-DD). Defaults to current week.
    """
    return suggestions.time_allocation_snapshot(week_of=week_of)


@mcp.tool()
def weekly_report() -> dict:
    """Generate a weekly status report with bullet points ready to read aloud.

    Returns structured bullets covering:
    - this_week: Completed tasks (grouped by goal), session summaries, WIP
    - this_month: Completed tasks from prior weeks, finished goals, session count
    - goals: Active goals with progress_pct and tasks_done_this_month
    - stats: tasks_done_week, tasks_done_month, sessions_week
    """
    return suggestions.weekly_report()


# ── Main ─────────────────────────────────────────────────────────────────────


def main():
    mcp.run()


if __name__ == "__main__":
    main()
