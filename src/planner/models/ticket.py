"""Ticket models for the work-ticket workflow."""

from pydantic import BaseModel


class Ticket(BaseModel):
    id: int
    jira_key: str | None = None
    title: str
    description: str | None = None
    project_path: str | None = None
    branch: str = "main"
    plan_file: str | None = None
    status: str = "analyzing"
    current_step: int = 1
    step_name: str | None = None
    completed_items: list[str] = []
    in_progress_item: str | None = None
    remaining_items: list[str] = []
    key_decisions: list[str] = []
    modified_files: list[str] = []
    commit_hash: str | None = None
    jira_comment_id: str | None = None
    priority: str = "medium"
    goal_id: int | None = None
    blocked_reason: str | None = None
    waiting_on: str | None = None
    created_at: str
    updated_at: str
    completed_at: str | None = None
    paused_at: str | None = None
    tags: list[str] = []
    contacts: list[dict] = []
    log: list[dict] = []


class TicketLog(BaseModel):
    id: int
    ticket_id: int
    event: str
    from_step: int | None = None
    to_step: int | None = None
    snapshot: str | None = None
    content: str | None = None
    created_at: str
