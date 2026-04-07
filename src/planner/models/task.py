"""Task models."""

from pydantic import BaseModel


class Task(BaseModel):
    id: int
    title: str
    description: str | None = None
    status: str = "todo"
    priority: str = "medium"
    goal_id: int | None = None
    due_date: str | None = None
    blocked_reason: str | None = None
    waiting_on: str | None = None
    archived_at: str | None = None
    created_at: str
    updated_at: str
    completed_at: str | None = None
    tags: list[str] = []
    blocked_by: list[int] = []
    blocks: list[int] = []
    contacts: list[dict] = []


class TaskTag(BaseModel):
    task_id: int
    tag: str


class TaskDependency(BaseModel):
    blocker_id: int
    blocked_id: int
