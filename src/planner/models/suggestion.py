"""Suggestion model for what's next."""

from pydantic import BaseModel


class Suggestion(BaseModel):
    task_id: int | None = None
    title: str
    priority: str = ""
    due_date: str | None = None
    status: str = ""
    score: int
    reasons: list[str]
    suggestion_type: str = "task"
    nudge_key: str | None = None
    action: str | None = None
    waiting_on: str | None = None
