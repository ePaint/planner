"""Goal models."""

from pydantic import BaseModel


class Goal(BaseModel):
    id: int
    title: str
    description: str | None = None
    status: str = "active"
    target_date: str | None = None
    created_at: str
    updated_at: str
    task_count: int = 0
    tasks_done: int = 0
    progress_pct: float = 0.0
    jira_key: str | None = None
    contacts: list[dict] = []
