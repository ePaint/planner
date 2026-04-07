"""Smart suggestion engine and context overview."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path

from planner.db import get_conn
from planner.models.suggestion import Suggestion

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path.home() / ".planner" / "config.json"

# Generic nudge keys that should always sort below real task work
_GENERIC_NUDGE_KEYS = {"no_session_today", "end_of_day_review"}


def _get_anthropic_key() -> str | None:
    """Load Anthropic API key from ~/.planner/config.json."""
    try:
        cfg = json.loads(_CONFIG_PATH.read_text())
        return cfg.get("anthropic_api_key")
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _llm_rerank(suggestions: list[Suggestion], limit: int) -> list[Suggestion]:
    """Use Claude to re-rank the top suggestions by real-world priority."""
    api_key = _get_anthropic_key()
    if not api_key:
        return suggestions[:limit]

    try:
        import anthropic
    except ImportError:
        return suggestions[:limit]

    # Feed more candidates than needed so the LLM can promote buried items
    candidates = suggestions[: limit * 2]
    if len(candidates) <= 1:
        return candidates[:limit]

    items_text = "\n".join(
        f"{i + 1}. [score={s.score}] {s.title}"
        + (f" (due: {s.due_date})" if s.due_date else "")
        + (f" — waiting on: {s.waiting_on}" if s.waiting_on else "")
        + (f" | {'; '.join(s.reasons)}" if s.reasons else "")
        for i, s in enumerate(candidates)
    )

    try:
        client = anthropic.Anthropic(api_key=api_key)
        response = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=256,
            system=(
                "You are a personal productivity assistant. "
                "Re-rank these task suggestions by what a busy engineer should tackle next. "
                "Prioritize: deadlines today/overdue > direct requests from people > "
                "high-priority tasks with stakeholders > in-progress work > nudges. "
                "Generic nudges like 'start a session' or 'end of day review' should always be last. "
                "Reply with ONLY the original item numbers in your new order, comma-separated. "
                "Example: 1,3,5,2,4"
            ),
            messages=[{"role": "user", "content": items_text}],
        )
        ranking_text = response.content[0].text.strip()
        indices = [int(x.strip()) - 1 for x in ranking_text.split(",") if x.strip().isdigit()]
        # Build reranked list, fall back to original order for any missing
        seen = set()
        reranked = []
        for idx in indices:
            if 0 <= idx < len(candidates) and idx not in seen:
                reranked.append(candidates[idx])
                seen.add(idx)
        for idx, s in enumerate(candidates):
            if idx not in seen:
                reranked.append(s)
        return reranked[:limit]
    except Exception:
        logger.exception("LLM re-rank failed, falling back to heuristic order")
        return suggestions[:limit]


# ── Task scoring helpers ─────────────────────────────────────────────────────


def _score_priority(priority: str) -> tuple[int, str]:
    """Score based on priority level (0-35)."""
    scores = {"high": 35, "medium": 20, "low": 5}
    score = scores.get(priority, 0)
    if score > 0:
        return score, f"{priority} priority (+{score})"
    return 0, ""


def _score_due_date(due_date: str | None) -> tuple[int, str]:
    """Score based on due date urgency (0-35)."""
    if not due_date:
        return 0, ""
    try:
        due = date.fromisoformat(due_date)
    except ValueError:
        return 0, ""
    today = date.today()
    days_until = (due - today).days

    if days_until < 0:
        return 35, f"overdue by {-days_until} day(s) (+35)"
    elif days_until == 0:
        return 33, "due today (+33)"
    elif days_until <= 3:
        return 28, f"due in {days_until} day(s) (+28)"
    elif days_until <= 7:
        return 20, f"due in {days_until} day(s) (+20)"
    elif days_until <= 14:
        return 10, f"due in {days_until} day(s) (+10)"
    return 0, ""


def _score_continuity(task_id: int, last_session_task_ids: set[int]) -> tuple[int, str]:
    """Score continuity bonus (0-15)."""
    if task_id in last_session_task_ids:
        return 15, "worked on in last session (+15)"
    return 0, ""


def _score_dependency_unlock(task_id: int, conn) -> tuple[int, str]:
    """Score based on how many tasks this unblocks (0-15)."""
    count = conn.execute(
        "SELECT COUNT(*) as cnt FROM task_dependencies WHERE blocker_id = ?",
        (task_id,),
    ).fetchone()["cnt"]
    if count > 0:
        score = min(count * 5, 15)
        return score, f"unblocks {count} task(s) (+{score})"
    return 0, ""


def _score_people_waiting(task_id: int, contact_roles: dict[int, list[str]]) -> tuple[int, str]:
    """Score based on linked contacts (0-20)."""
    roles = contact_roles.get(task_id, [])
    if not roles:
        return 0, ""
    action_count = roles.count("action-needed")
    stakeholder_count = roles.count("stakeholder")
    score = action_count * 10 + stakeholder_count * 5
    score = min(score, 20)
    parts = []
    if action_count:
        parts.append(f"{action_count} action-needed")
    if stakeholder_count:
        parts.append(f"{stakeholder_count} stakeholder(s)")
    return score, f"{', '.join(parts)} linked (+{score})"


# ── Nudge generators ────────────────────────────────────────────────────────


def _nudge_stale_in_progress(conn) -> list[Suggestion]:
    """Tasks stuck in in-progress with no session note activity in 2+ days."""
    nudges = []
    stale = conn.execute(
        """SELECT id, title, updated_at FROM tasks
           WHERE status = 'in-progress'
           AND updated_at < datetime('now', '-2 days')
           ORDER BY updated_at ASC"""
    ).fetchall()
    for t in stale:
        try:
            updated = datetime.fromisoformat(t["updated_at"])
            days_stale = (datetime.now() - updated).days
        except (ValueError, TypeError):
            days_stale = 3

        # Check if there's recent session note activity on this task
        recent_note = conn.execute(
            """SELECT id FROM session_notes
               WHERE task_id = ? AND created_at >= datetime('now', '-2 days')
               LIMIT 1""",
            (t["id"],),
        ).fetchone()
        if recent_note:
            continue

        score = min(40 + days_stale * 5, 80)
        nudges.append(Suggestion(
            task_id=t["id"],
            title=f"Status check: \"{t['title']}\" has been in-progress for {days_stale} days",
            score=score,
            reasons=[
                f"in-progress for {days_stale} day(s) without updates",
                "consider updating status or adding a note",
            ],
            suggestion_type="nudge",
            nudge_key=f"stale_task:{t['id']}",
            action=f"Update task {t['id']} — still working on it, blocked, or done?",
        ))
    return nudges


def _nudge_no_session_today(conn) -> list[Suggestion]:
    """No session started today — prompt to log what you're doing."""
    today = date.today().isoformat()
    session_today = conn.execute(
        "SELECT id FROM sessions WHERE date(started_at) = ? LIMIT 1",
        (today,),
    ).fetchone()
    if session_today:
        return []

    # Check how many open tasks exist to calibrate urgency
    open_count = conn.execute(
        "SELECT COUNT(*) as cnt FROM tasks WHERE status NOT IN ('done', 'blocked')"
    ).fetchone()["cnt"]
    if open_count == 0:
        return []

    score = 45 if open_count >= 3 else 30
    return [Suggestion(
        title="Start a session — you haven't logged anything today",
        score=score,
        reasons=[
            "no session started today",
            f"{open_count} open task(s) waiting for attention",
        ],
        suggestion_type="nudge",
        nudge_key="no_session_today",
        action="Run start_session to begin tracking your work",
    )]


def _nudge_end_of_day_review(conn) -> list[Suggestion]:
    """After 17:00, if there's an open session, prompt to wrap up."""
    now = datetime.now()
    if now.hour < 17:
        return []

    open_session = conn.execute(
        "SELECT id, started_at FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    if not open_session:
        return []

    score = 55 if now.hour >= 18 else 40
    return [Suggestion(
        title="End of day — wrap up your session and review progress",
        score=score,
        reasons=[
            f"it's {now.strftime('%H:%M')} and you have an open session",
            "good time to summarize what you accomplished",
        ],
        suggestion_type="nudge",
        nudge_key="end_of_day_review",
        action="Run end_session with a summary of what you did today",
    )]


def _nudge_forgotten_tasks(conn) -> list[Suggestion]:
    """Tasks not updated in 5+ days that aren't done."""
    nudges = []
    forgotten = conn.execute(
        """SELECT id, title, status, updated_at FROM tasks
           WHERE status NOT IN ('done', 'blocked')
           AND updated_at < datetime('now', '-5 days')
           ORDER BY updated_at ASC
           LIMIT 5"""
    ).fetchall()
    for t in forgotten:
        try:
            updated = datetime.fromisoformat(t["updated_at"])
            days_stale = (datetime.now() - updated).days
        except (ValueError, TypeError):
            days_stale = 7

        score = min(30 + days_stale * 3, 65)
        nudges.append(Suggestion(
            task_id=t["id"],
            title=f"Check in: \"{t['title']}\" hasn't been touched in {days_stale} days",
            score=score,
            reasons=[
                f"no updates for {days_stale} day(s)",
                f"currently {t['status']} — still relevant?",
            ],
            suggestion_type="nudge",
            nudge_key=f"forgotten_task:{t['id']}",
            action=f"Update task {t['id']}, complete it, or delete it if no longer needed",
        ))
    return nudges


def _nudge_goal_stale(conn) -> list[Suggestion]:
    """Active goals with no task completions in 7+ days."""
    nudges = []
    goals = conn.execute(
        "SELECT id, title, target_date FROM goals WHERE status = 'active'"
    ).fetchall()
    for g in goals:
        task_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM tasks WHERE goal_id = ?", (g["id"],)
        ).fetchone()["cnt"]
        if task_count == 0:
            continue

        recent_completion = conn.execute(
            """SELECT completed_at FROM tasks
               WHERE goal_id = ? AND status = 'done' AND completed_at IS NOT NULL
               ORDER BY completed_at DESC LIMIT 1""",
            (g["id"],),
        ).fetchone()

        if recent_completion:
            try:
                last_done = datetime.fromisoformat(recent_completion["completed_at"])
                days_idle = (datetime.now() - last_done).days
            except (ValueError, TypeError):
                days_idle = 10
            if days_idle < 7:
                continue
        else:
            # No completions ever — check goal age
            days_idle = 7

        score = min(35 + days_idle * 2, 60)

        target_note = ""
        if g["target_date"]:
            try:
                target = date.fromisoformat(g["target_date"])
                days_left = (target - date.today()).days
                if days_left < 0:
                    target_note = f" (target date passed {-days_left} day(s) ago!)"
                elif days_left <= 14:
                    target_note = f" (target date in {days_left} day(s))"
            except ValueError:
                pass

        nudges.append(Suggestion(
            title=f"Goal stalling: \"{g['title']}\" — no progress in {days_idle} days{target_note}",
            score=score,
            reasons=[
                f"no task completed for this goal in {days_idle} day(s)",
                "review tasks under this goal and pick one to work on",
            ],
            suggestion_type="nudge",
            nudge_key=f"goal_stale:{g['id']}",
            action=f"List tasks for goal {g['id']} and pick the next one to tackle",
        ))
    return nudges


def _nudge_overdue_no_action(conn) -> list[Suggestion]:
    """Overdue tasks that haven't been touched since before the due date."""
    nudges = []
    today = date.today().isoformat()
    overdue = conn.execute(
        """SELECT id, title, due_date, updated_at FROM tasks
           WHERE status NOT IN ('done', 'blocked')
           AND due_date IS NOT NULL AND due_date < ?
           AND updated_at <= due_date
           ORDER BY due_date ASC
           LIMIT 5""",
        (today,),
    ).fetchall()
    for t in overdue:
        try:
            due = date.fromisoformat(t["due_date"])
            days_overdue = (date.today() - due).days
        except ValueError:
            days_overdue = 1

        score = min(50 + days_overdue * 5, 85)
        nudges.append(Suggestion(
            task_id=t["id"],
            title=f"Overdue & untouched: \"{t['title']}\" was due {days_overdue} day(s) ago",
            score=score,
            reasons=[
                f"overdue by {days_overdue} day(s)",
                "hasn't been updated since before the due date",
            ],
            suggestion_type="nudge",
            nudge_key=f"overdue_untouched:{t['id']}",
            action=f"Reschedule task {t['id']}, work on it now, or mark it done/deleted",
        ))
    return nudges


def _nudge_todo_but_action_needed(conn) -> list[Suggestion]:
    """Tasks marked 'todo' that have an 'action-needed' contact — likely should be blocked."""
    nudges = []
    rows = conn.execute(
        """SELECT t.id, t.title, c.name AS contact_name
           FROM tasks t
           JOIN task_contacts tc ON t.id = tc.task_id
           JOIN contacts c ON tc.contact_id = c.id
           WHERE t.status = 'todo' AND t.archived_at IS NULL
             AND tc.role = 'action-needed'
           ORDER BY t.updated_at DESC
           LIMIT 5"""
    ).fetchall()
    for r in rows:
        nudges.append(Suggestion(
            task_id=r["id"],
            title=f"Waiting on someone? \"{r['title']}\" is todo but has action-needed contact ({r['contact_name']})",
            score=45,
            reasons=[
                f"marked as todo but {r['contact_name']} is action-needed",
                "should this be blocked with waiting_on set?",
            ],
            suggestion_type="nudge",
            nudge_key=f"todo_action_needed:{r['id']}",
            action=f"Update task {r['id']} — set waiting_on=\"{r['contact_name']}\" if you're waiting on them",
        ))
    return nudges


def _nudge_past_due_stale(conn) -> list[Suggestion]:
    """Tasks with past due dates, still 'todo', and due_date never updated."""
    nudges = []
    today = date.today().isoformat()
    rows = conn.execute(
        """SELECT id, title, due_date FROM tasks
           WHERE status = 'todo' AND archived_at IS NULL
             AND due_date IS NOT NULL AND due_date < ?
           ORDER BY due_date ASC
           LIMIT 5""",
        (today,),
    ).fetchall()
    for r in rows:
        try:
            due = date.fromisoformat(r["due_date"])
            days_overdue = (date.today() - due).days
        except ValueError:
            days_overdue = 1
        score = min(40 + days_overdue * 3, 70)
        nudges.append(Suggestion(
            task_id=r["id"],
            title=f"Past due: \"{r['title']}\" was due {days_overdue} day(s) ago and is still todo",
            score=score,
            reasons=[
                f"due date passed {days_overdue} day(s) ago",
                "reschedule or complete?",
            ],
            suggestion_type="nudge",
            nudge_key=f"past_due_stale:{r['id']}",
            action=f"Reschedule task {r['id']} or mark it done",
        ))
    return nudges


# ── Main functions ───────────────────────────────────────────────────────────


def whats_next(context: str | None = None, limit: int = 5) -> list[dict]:
    """Get smart suggestions: tasks to work on + proactive nudges about stale
    items, missing sessions, end-of-day reviews, and forgotten tasks.

    Task scoring (0-120):
    - Priority: high=35, medium=20, low=5
    - Due date urgency: overdue=35, today=33, <=3d=28, <=7d=20, <=14d=10
    - People waiting: +10 per action-needed contact, +5 per stakeholder (max 20)
    - Continuity: +15 if worked on in last session
    - Dependency unlock: +5 per task it unblocks (max 15)

    Nudges are scored 30-85 based on severity and mixed in with task suggestions.

    Args:
        context: Optional context filter (matches task title, description, or tags)
        limit: Maximum suggestions to return (default 5)
    """
    conn = get_conn()

    # ── Task suggestions ─────────────────────────────────────────────────

    # Get last session's task IDs for continuity scoring
    last_session = conn.execute(
        "SELECT id FROM sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 1"
    ).fetchone()
    last_session_task_ids: set[int] = set()
    if last_session:
        note_rows = conn.execute(
            "SELECT DISTINCT task_id FROM session_notes WHERE session_id = ? AND task_id IS NOT NULL",
            (last_session["id"],),
        ).fetchall()
        last_session_task_ids = {r["task_id"] for r in note_rows}

    tasks = conn.execute(
        "SELECT * FROM tasks WHERE status != 'done' AND archived_at IS NULL"
    ).fetchall()

    if context:
        context_lower = context.lower()
        filtered = []
        for t in tasks:
            if context_lower in (t["title"] or "").lower():
                filtered.append(t)
                continue
            if context_lower in (t["description"] or "").lower():
                filtered.append(t)
                continue
            tags = [r["tag"] for r in conn.execute(
                "SELECT tag FROM task_tags WHERE task_id = ?", (t["id"],)
            ).fetchall()]
            if any(context_lower in tag.lower() for tag in tags):
                filtered.append(t)
        tasks = filtered

    # Build set of dependency-blocked tasks (open blocker in task_dependencies)
    dep_blocked_ids: set[int] = set()
    for t in tasks:
        open_blockers = conn.execute(
            """SELECT blocker_id FROM task_dependencies
               WHERE blocked_id = ?
               AND blocker_id IN (SELECT id FROM tasks WHERE status != 'done')""",
            (t["id"],),
        ).fetchall()
        if open_blockers:
            dep_blocked_ids.add(t["id"])

    # Pre-load action-needed contacts for blocked tasks
    blocked_task_ids = [t["id"] for t in tasks if t["status"] == "blocked" or t["id"] in dep_blocked_ids]
    waiting_on_map: dict[int, str] = {}
    if blocked_task_ids:
        placeholders = ",".join("?" * len(blocked_task_ids))
        rows = conn.execute(
            f"""SELECT tc.task_id, c.name FROM task_contacts tc
                JOIN contacts c ON tc.contact_id = c.id
                WHERE tc.role = 'action-needed' AND tc.task_id IN ({placeholders})""",
            blocked_task_ids,
        ).fetchall()
        for r in rows:
            waiting_on_map.setdefault(r["task_id"], r["name"])

    # Pre-load contact roles for ALL tasks (for people-waiting scoring)
    all_task_ids = [t["id"] for t in tasks]
    contact_roles: dict[int, list[str]] = {}
    if all_task_ids:
        placeholders = ",".join("?" * len(all_task_ids))
        role_rows = conn.execute(
            f"""SELECT task_id, role FROM task_contacts
                WHERE task_id IN ({placeholders})""",
            all_task_ids,
        ).fetchall()
        for r in role_rows:
            contact_roles.setdefault(r["task_id"], []).append(r["role"])

    all_suggestions: list[Suggestion] = []

    for t in tasks:
        is_blocked = t["status"] == "blocked" or t["id"] in dep_blocked_ids

        if is_blocked:
            # Include blocked tasks that have waiting_on (from task field or contact lookup)
            task_waiting_on = t["waiting_on"] or waiting_on_map.get(t["id"])
            if not task_waiting_on:
                continue

            # Score blocked tasks but heavily reduce so they sort to bottom
            reasons = []
            total = 0
            s, r = _score_priority(t["priority"])
            total += s
            if r:
                reasons.append(r)
            s, r = _score_due_date(t["due_date"])
            total += s
            if r:
                reasons.append(r)
            total = total // 3  # Heavy reduction for blocked tasks
            reasons.append(f"blocked — waiting on {task_waiting_on}")

            all_suggestions.append(Suggestion(
                task_id=t["id"],
                title=t["title"],
                priority=t["priority"],
                due_date=t["due_date"],
                status="blocked",
                score=total,
                reasons=reasons,
                suggestion_type="task",
                waiting_on=task_waiting_on,
            ))
            continue

        reasons = []
        total = 0

        s, r = _score_priority(t["priority"])
        total += s
        if r:
            reasons.append(r)

        s, r = _score_due_date(t["due_date"])
        total += s
        if r:
            reasons.append(r)

        s, r = _score_people_waiting(t["id"], contact_roles)
        total += s
        if r:
            reasons.append(r)

        s, r = _score_continuity(t["id"], last_session_task_ids)
        total += s
        if r:
            reasons.append(r)

        s, r = _score_dependency_unlock(t["id"], conn)
        total += s
        if r:
            reasons.append(r)

        # Prefer task's own waiting_on field over contact-based lookup
        task_waiting = t["waiting_on"] or waiting_on_map.get(t["id"])

        all_suggestions.append(Suggestion(
            task_id=t["id"],
            title=t["title"],
            priority=t["priority"],
            due_date=t["due_date"],
            status=t["status"],
            score=total,
            reasons=reasons,
            suggestion_type="task",
            waiting_on=task_waiting,
        ))

    # ── Nudges ───────────────────────────────────────────────────────────

    all_suggestions.extend(_nudge_stale_in_progress(conn))
    all_suggestions.extend(_nudge_forgotten_tasks(conn))
    all_suggestions.extend(_nudge_goal_stale(conn))
    all_suggestions.extend(_nudge_overdue_no_action(conn))
    all_suggestions.extend(_nudge_todo_but_action_needed(conn))
    all_suggestions.extend(_nudge_past_due_stale(conn))

    # ── Suppress goal nudges already covered by task-level entries ───────
    #    Also suppress goal nudges when ALL tasks under the goal are blocked
    #    (nothing actionable — the nudge is just noise).

    task_ids_in_suggestions = [
        s.task_id for s in all_suggestions if s.task_id is not None
    ]
    covered_goal_ids: set[int] = set()
    if task_ids_in_suggestions:
        placeholders = ",".join("?" * len(task_ids_in_suggestions))
        goal_rows = conn.execute(
            f"SELECT DISTINCT goal_id FROM tasks WHERE id IN ({placeholders}) AND goal_id IS NOT NULL",
            task_ids_in_suggestions,
        ).fetchall()
        covered_goal_ids = {r["goal_id"] for r in goal_rows}

    # Find goals where every open task is blocked — nudging is pointless
    all_blocked_goal_rows = conn.execute(
        """SELECT goal_id FROM tasks
           WHERE goal_id IS NOT NULL AND status != 'done'
           GROUP BY goal_id
           HAVING COUNT(*) = COUNT(CASE WHEN status = 'blocked' THEN 1 END)"""
    ).fetchall()
    fully_blocked_goal_ids = {r["goal_id"] for r in all_blocked_goal_rows}

    suppressed_goal_ids = covered_goal_ids | fully_blocked_goal_ids

    if suppressed_goal_ids:
        all_suggestions = [
            s for s in all_suggestions
            if not (s.nudge_key and s.nudge_key.startswith("goal_stale:")
                    and int(s.nudge_key.split(":")[1]) in suppressed_goal_ids)
        ]

    # ── Sort and return ──────────────────────────────────────────────────

    # Deduplicate: if a task appears as both a task suggestion and a nudge,
    # keep whichever has the higher score
    seen_task_ids: dict[int, int] = {}  # task_id -> best index
    deduped: list[Suggestion] = []
    for s in all_suggestions:
        if s.task_id is not None and s.task_id in seen_task_ids:
            existing_idx = seen_task_ids[s.task_id]
            if s.score > deduped[existing_idx].score:
                deduped[existing_idx] = s
            continue
        if s.task_id is not None:
            seen_task_ids[s.task_id] = len(deduped)
        deduped.append(s)

    # ── Heuristic demotion: generic nudges always below real tasks ──────

    # Find the lowest task-suggestion score so generic nudges sink below it
    task_scores = [s.score for s in deduped if s.suggestion_type == "task"]
    if task_scores:
        floor = min(task_scores) - 1
        for s in deduped:
            if s.nudge_key in _GENERIC_NUDGE_KEYS and s.score > floor:
                s.score = floor

    deduped.sort(key=lambda s: s.score, reverse=True)

    # ── LLM re-rank (final pass) ─────────────────────────────────────────

    result = _llm_rerank(deduped, limit)
    return [s.model_dump() for s in result]


def weekly_report() -> dict:
    """Generate a weekly status report with bullet points for the past week
    and past month, suitable for reading aloud in a status meeting.

    Returns:
        this_week: Bullets covering the last 7 days (completions, sessions, WIP)
        this_month: Bullets covering the last 30 days (excluding this-week items)
        goals: Active goals with progress and monthly task counts
        stats: Numeric summary (tasks_done_week, tasks_done_month, sessions_week)
    """
    conn = get_conn()

    # ── Completed tasks: week & month ────────────────────────────────────

    week_tasks = conn.execute(
        """SELECT t.id, t.title, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'done'
             AND t.completed_at >= datetime('now', '-7 days')
           ORDER BY t.completed_at DESC"""
    ).fetchall()
    week_task_ids = {r["id"] for r in week_tasks}

    month_tasks = conn.execute(
        """SELECT t.id, t.title, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'done'
             AND t.completed_at >= datetime('now', '-30 days')
           ORDER BY t.completed_at DESC"""
    ).fetchall()

    # ── Group helper ─────────────────────────────────────────────────────

    def _group_by_goal(rows) -> list[str]:
        groups: dict[str, list[str]] = {}
        for r in rows:
            key = r["goal_title"] or "Other"
            groups.setdefault(key, []).append(r["title"])
        bullets = []
        for goal, titles in groups.items():
            if len(titles) == 1:
                if goal == "Other":
                    bullets.append(f"Completed: {titles[0]}")
                else:
                    bullets.append(f"Completed: {titles[0]} ({goal})")
            else:
                bullets.append(f"Completed {len(titles)} tasks for {goal}: {', '.join(titles)}")
        return bullets

    # ── This-week bullets ────────────────────────────────────────────────

    this_week: list[str] = _group_by_goal(week_tasks)

    # Session summaries (non-null) from last 7 days
    week_sessions = conn.execute(
        """SELECT summary FROM sessions
           WHERE ended_at >= datetime('now', '-7 days')
             AND summary IS NOT NULL
           ORDER BY ended_at DESC"""
    ).fetchall()
    for s in week_sessions:
        this_week.append(f"Session: {s['summary']}")

    # Currently in-progress work
    in_progress = conn.execute(
        "SELECT title FROM tasks WHERE status = 'in-progress' ORDER BY updated_at DESC"
    ).fetchall()
    for t in in_progress:
        this_week.append(f"In progress: {t['title']}")

    # ── This-month bullets (excluding week items) ────────────────────────

    month_only = [r for r in month_tasks if r["id"] not in week_task_ids]
    this_month: list[str] = _group_by_goal(month_only)

    # Goals completed or abandoned this month
    finished_goals = conn.execute(
        """SELECT title, status FROM goals
           WHERE status IN ('completed', 'abandoned')
             AND updated_at >= datetime('now', '-30 days')
           ORDER BY updated_at DESC"""
    ).fetchall()
    for g in finished_goals:
        this_month.append(f"Goal {g['status']}: {g['title']}")

    # Session activity count for the month
    month_session_count = conn.execute(
        "SELECT COUNT(*) AS cnt FROM sessions WHERE ended_at >= datetime('now', '-30 days')"
    ).fetchone()["cnt"]
    week_session_count = len(week_sessions)
    if month_session_count > 0:
        this_month.append(f"{month_session_count} work sessions logged this month")

    # ── Active goals with progress ───────────────────────────────────────

    goal_rows = conn.execute(
        "SELECT id, title FROM goals WHERE status = 'active' ORDER BY created_at DESC"
    ).fetchall()
    goals_out: list[dict] = []
    for g in goal_rows:
        total = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ?", (g["id"],)
        ).fetchone()["cnt"]
        done_total = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ? AND status = 'done'",
            (g["id"],),
        ).fetchone()["cnt"]
        done_month = conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ? AND status = 'done'
                 AND completed_at >= datetime('now', '-30 days')""",
            (g["id"],),
        ).fetchone()["cnt"]
        goals_out.append({
            "title": g["title"],
            "progress_pct": round((done_total / total * 100) if total > 0 else 0, 1),
            "tasks_done_this_month": done_month,
        })

    # ── Blocked tasks ─────────────────────────────────────────────────────

    blocked_rows = conn.execute(
        """SELECT t.id, t.title, t.blocked_reason, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'blocked'
           ORDER BY t.updated_at DESC"""
    ).fetchall()
    blocked = [
        {
            "task_id": r["id"],
            "title": r["title"],
            "blocked_reason": r["blocked_reason"],
            "goal": r["goal_title"],
        }
        for r in blocked_rows
    ]

    # ── Stats ────────────────────────────────────────────────────────────

    stats = {
        "tasks_done_week": len(week_task_ids),
        "tasks_done_month": len(month_tasks),
        "sessions_week": week_session_count,
    }

    return {
        "this_week": this_week,
        "this_month": this_month,
        "goals": goals_out,
        "blocked": blocked,
        "stats": stats,
    }


def meeting_prep(contact_id: int) -> dict:
    """Generate a meeting prep briefing for a contact.

    Returns updates to share (tasks where they're a stakeholder),
    things to ask about (tasks where they have action-needed),
    their linked goals with progress, and recent session notes.

    Args:
        contact_id: ID of the contact to prep for
    """
    conn = get_conn()

    # Contact info
    contact_row = conn.execute(
        "SELECT id, name, role, email FROM contacts WHERE id = ?", (contact_id,)
    ).fetchone()
    if not contact_row:
        return {"error": f"Contact {contact_id} not found"}
    contact_info = {
        "id": contact_row["id"],
        "name": contact_row["name"],
        "role": contact_row["role"],
        "email": contact_row["email"],
    }

    # Tasks linked to this contact, with role
    task_links = conn.execute(
        """SELECT tc.task_id, tc.role, t.title, t.status, t.priority,
                  t.due_date, t.blocked_reason, g.title AS goal_title
           FROM task_contacts tc
           JOIN tasks t ON tc.task_id = t.id
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE tc.contact_id = ?""",
        (contact_id,),
    ).fetchall()

    updates = []
    ask_about = []
    for tl in task_links:
        entry = {
            "task_id": tl["task_id"],
            "title": tl["title"],
            "status": tl["status"],
            "priority": tl["priority"],
            "due_date": tl["due_date"],
            "goal": tl["goal_title"],
        }
        if tl["role"] == "action-needed":
            entry["blocked_reason"] = tl["blocked_reason"]
            ask_about.append(entry)
        else:
            updates.append(entry)

    # Sort updates: blocked first, then in-progress, then todo, then done
    status_order = {"blocked": 0, "in-progress": 1, "todo": 2, "done": 3}
    updates.sort(key=lambda t: status_order.get(t["status"], 9))
    ask_about.sort(key=lambda t: status_order.get(t["status"], 9))

    # Their goals (via goal_contacts)
    their_goals = []
    goal_links = conn.execute(
        """SELECT g.id, g.title
           FROM goal_contacts gc
           JOIN goals g ON gc.goal_id = g.id
           WHERE gc.contact_id = ? AND g.status = 'active'""",
        (contact_id,),
    ).fetchall()
    for gl in goal_links:
        task_count = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ?", (gl["id"],)
        ).fetchone()["cnt"]
        tasks_done = conn.execute(
            "SELECT COUNT(*) AS cnt FROM tasks WHERE goal_id = ? AND status = 'done'",
            (gl["id"],),
        ).fetchone()["cnt"]
        their_goals.append({
            "title": gl["title"],
            "progress_pct": round((tasks_done / task_count * 100) if task_count > 0 else 0, 1),
            "task_count": task_count,
            "tasks_done": tasks_done,
        })

    # Recent session notes on linked tasks (last 7 days)
    linked_task_ids = {tl["task_id"] for tl in task_links}
    recent_notes = []
    if linked_task_ids:
        placeholders = ",".join("?" * len(linked_task_ids))
        notes = conn.execute(
            f"""SELECT sn.content, sn.created_at, t.title AS task_title
                FROM session_notes sn
                JOIN tasks t ON sn.task_id = t.id
                WHERE sn.task_id IN ({placeholders})
                  AND sn.created_at >= datetime('now', '-7 days')
                ORDER BY sn.created_at DESC""",
            list(linked_task_ids),
        ).fetchall()
        recent_notes = [
            {"content": n["content"], "task_title": n["task_title"], "created_at": n["created_at"]}
            for n in notes
        ]

    # ── Broader activity (for general status updates) ────────────────

    # Recently completed tasks (last 7 days), excluding ones already in updates/ask_about
    completed_rows = conn.execute(
        """SELECT t.id, t.title, t.completed_at, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'done'
             AND t.completed_at >= datetime('now', '-7 days')
           ORDER BY t.completed_at DESC"""
    ).fetchall()
    recent_completions = [
        {"task_id": r["id"], "title": r["title"], "completed_at": r["completed_at"], "goal": r["goal_title"]}
        for r in completed_rows if r["id"] not in linked_task_ids
    ]

    # In-progress tasks not already linked to this contact
    in_progress_rows = conn.execute(
        """SELECT t.id, t.title, t.priority, t.due_date, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'in-progress'
           ORDER BY t.updated_at DESC"""
    ).fetchall()
    in_progress = [
        {"task_id": r["id"], "title": r["title"], "priority": r["priority"],
         "due_date": r["due_date"], "goal": r["goal_title"]}
        for r in in_progress_rows if r["id"] not in linked_task_ids
    ]

    # Blocked tasks not already linked
    blocked_rows = conn.execute(
        """SELECT t.id, t.title, t.blocked_reason, g.title AS goal_title
           FROM tasks t
           LEFT JOIN goals g ON t.goal_id = g.id
           WHERE t.status = 'blocked'
           ORDER BY t.updated_at DESC"""
    ).fetchall()
    blocked = [
        {"task_id": r["id"], "title": r["title"], "blocked_reason": r["blocked_reason"], "goal": r["goal_title"]}
        for r in blocked_rows if r["id"] not in linked_task_ids
    ]

    # Recent session summaries (last 7 days)
    session_rows = conn.execute(
        """SELECT summary, ended_at, project_context
           FROM sessions
           WHERE ended_at >= datetime('now', '-7 days')
             AND summary IS NOT NULL
           ORDER BY ended_at DESC"""
    ).fetchall()
    recent_sessions = [
        {"summary": s["summary"], "ended_at": s["ended_at"], "project_context": s["project_context"]}
        for s in session_rows
    ]

    return {
        "contact": contact_info,
        "updates": updates,
        "ask_about": ask_about,
        "their_goals": their_goals,
        "recent_notes": recent_notes,
        "activity": {
            "recent_completions": recent_completions,
            "in_progress": in_progress,
            "blocked": blocked,
            "recent_sessions": recent_sessions,
        },
    }


def time_allocation_snapshot(week_of: str | None = None) -> list[dict]:
    """Get a time-aware snapshot of goal activity for a specific week.

    Returns per-goal metrics scoped to the Mon–Sun window containing `week_of`,
    for goals that have a jira_key set. Used to inform Jira time tracking weights.

    Signal priority for weight reasoning:
    1. session_notes_count — direct evidence of time spent
    2. tasks_completed — delivered work
    3. tasks_in_progress — ongoing effort
    4. high_priority_tasks — urgency signal
    5. tasks_blocked — reduce weight (nothing to do)

    Args:
        week_of: Date within the target week (YYYY-MM-DD). Defaults to current week.
    """
    conn = get_conn()

    if week_of:
        try:
            ref_date = date.fromisoformat(week_of)
        except ValueError:
            return [{"error": f"Invalid date format: {week_of}. Use YYYY-MM-DD."}]
    else:
        ref_date = date.today()

    # Compute Monday–Sunday window
    monday = ref_date - timedelta(days=ref_date.weekday())
    sunday = monday + timedelta(days=6)
    week_start = monday.isoformat()
    week_end = (sunday + timedelta(days=1)).isoformat()  # exclusive upper bound

    # Get goals with jira_key that were active during this week
    # Include goals that are active, or were completed/abandoned AFTER the week started
    goal_rows = conn.execute(
        """SELECT id, title, jira_key, status, updated_at FROM goals
           WHERE jira_key IS NOT NULL
             AND (status = 'active'
                  OR (status IN ('completed', 'abandoned') AND updated_at >= ?))
           ORDER BY title""",
        (week_start,),
    ).fetchall()

    results = []
    for g in goal_rows:
        goal_id = g["id"]

        # Session notes on this goal's tasks during the week
        session_notes_count = conn.execute(
            """SELECT COUNT(*) AS cnt FROM session_notes sn
               JOIN tasks t ON sn.task_id = t.id
               WHERE t.goal_id = ?
                 AND sn.created_at >= ? AND sn.created_at < ?""",
            (goal_id, week_start, week_end),
        ).fetchone()["cnt"]

        # Tasks completed during the week
        tasks_completed = conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ?
                 AND status = 'done'
                 AND completed_at >= ? AND completed_at < ?""",
            (goal_id, week_start, week_end),
        ).fetchone()["cnt"]

        # Tasks that were in-progress during the week
        # (status is currently in-progress, or was updated during the week)
        tasks_in_progress = conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ?
                 AND (status = 'in-progress'
                      OR (updated_at >= ? AND updated_at < ? AND status != 'done'))""",
            (goal_id, week_start, week_end),
        ).fetchone()["cnt"]

        # Tasks that were blocked during the week
        tasks_blocked = conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ?
                 AND status = 'blocked'
                 AND updated_at < ?""",
            (goal_id, week_end),
        ).fetchone()["cnt"]

        # High-priority open tasks at end of week
        high_priority_tasks = conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ?
                 AND priority = 'high'
                 AND status NOT IN ('done')
                 AND created_at < ?""",
            (goal_id, week_end),
        ).fetchone()["cnt"]

        had_activity = session_notes_count > 0 or tasks_completed > 0 or conn.execute(
            """SELECT COUNT(*) AS cnt FROM tasks
               WHERE goal_id = ?
                 AND updated_at >= ? AND updated_at < ?""",
            (goal_id, week_start, week_end),
        ).fetchone()["cnt"] > 0

        results.append({
            "goal_id": goal_id,
            "title": g["title"],
            "jira_key": g["jira_key"],
            "week_start": week_start,
            "week_end": sunday.isoformat(),
            "session_notes_count": session_notes_count,
            "tasks_completed": tasks_completed,
            "tasks_in_progress": tasks_in_progress,
            "tasks_blocked": tasks_blocked,
            "high_priority_tasks": high_priority_tasks,
            "had_activity": had_activity,
        })

    return results


def get_context() -> dict:
    """Get overview for session pickup: last session, open session, today's plan,
    in-progress tasks, overdue tasks, recent completions, goal progress, and
    proactive nudges.
    """
    conn = get_conn()
    today = date.today().isoformat()

    # Last completed session
    last_session = conn.execute(
        "SELECT * FROM sessions WHERE ended_at IS NOT NULL ORDER BY ended_at DESC LIMIT 1"
    ).fetchone()
    last_session_dict = None
    if last_session:
        last_session_dict = {
            "id": last_session["id"],
            "started_at": last_session["started_at"],
            "ended_at": last_session["ended_at"],
            "summary": last_session["summary"],
            "project_context": last_session["project_context"],
        }

    # Current open session
    open_session = conn.execute(
        "SELECT * FROM sessions WHERE ended_at IS NULL ORDER BY started_at DESC LIMIT 1"
    ).fetchone()
    open_session_dict = None
    if open_session:
        open_session_dict = {
            "id": open_session["id"],
            "started_at": open_session["started_at"],
            "project_context": open_session["project_context"],
        }

    # Today's plan
    plan = conn.execute(
        "SELECT * FROM plans WHERE plan_date = ? AND plan_type = 'daily'",
        (today,),
    ).fetchone()
    today_plan = None
    if plan:
        entries = conn.execute(
            """SELECT pe.*, t.title as task_title, t.status as task_status
               FROM plan_entries pe
               JOIN tasks t ON pe.task_id = t.id
               WHERE pe.plan_id = ?
               ORDER BY pe.position""",
            (plan["id"],),
        ).fetchall()
        today_plan = {
            "notes": plan["notes"],
            "entries": [
                {
                    "task_id": e["task_id"],
                    "task_title": e["task_title"],
                    "task_status": e["task_status"],
                    "completed": bool(e["completed"]),
                }
                for e in entries
            ],
        }

    # In-progress tasks
    in_progress = conn.execute(
        "SELECT id, title, priority, due_date FROM tasks WHERE status = 'in-progress' ORDER BY priority"
    ).fetchall()

    # Overdue tasks
    overdue = conn.execute(
        "SELECT id, title, priority, due_date FROM tasks WHERE status NOT IN ('done', 'blocked') AND due_date < ? ORDER BY due_date",
        (today,),
    ).fetchall()

    # Recent completions (last 7 days)
    recent_done = conn.execute(
        "SELECT id, title, completed_at FROM tasks WHERE status = 'done' AND completed_at >= date('now', '-7 days') ORDER BY completed_at DESC"
    ).fetchall()

    # Goal progress
    goals_rows = conn.execute(
        "SELECT * FROM goals WHERE status = 'active' ORDER BY created_at DESC"
    ).fetchall()
    goal_progress = []
    for g in goals_rows:
        task_count = conn.execute(
            "SELECT COUNT(*) as cnt FROM tasks WHERE goal_id = ?", (g["id"],)
        ).fetchone()["cnt"]
        tasks_done = conn.execute(
            "SELECT COUNT(*) as cnt FROM tasks WHERE goal_id = ? AND status = 'done'",
            (g["id"],),
        ).fetchone()["cnt"]
        goal_progress.append({
            "id": g["id"],
            "title": g["title"],
            "target_date": g["target_date"],
            "task_count": task_count,
            "tasks_done": tasks_done,
            "progress_pct": round((tasks_done / task_count * 100) if task_count > 0 else 0, 1),
        })

    # Nudges
    nudges = []
    nudges.extend(_nudge_stale_in_progress(conn))
    nudges.extend(_nudge_forgotten_tasks(conn))
    nudges.extend(_nudge_goal_stale(conn))
    nudges.extend(_nudge_overdue_no_action(conn))
    nudges.extend(_nudge_todo_but_action_needed(conn))
    nudges.extend(_nudge_past_due_stale(conn))
    nudges.sort(key=lambda s: s.score, reverse=True)

    return {
        "last_session": last_session_dict,
        "open_session": open_session_dict,
        "today_plan": today_plan,
        "in_progress_tasks": [dict(r) for r in in_progress],
        "overdue_tasks": [dict(r) for r in overdue],
        "recent_completions": [dict(r) for r in recent_done],
        "goal_progress": goal_progress,
        "nudges": [n.model_dump() for n in nudges],
    }
