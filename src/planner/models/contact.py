"""Contact models."""

from pydantic import BaseModel


class TaskLink(BaseModel):
    task_id: int
    role: str = "stakeholder"


class Contact(BaseModel):
    id: int
    name: str
    email: str | None = None
    role: str | None = None
    created_at: str
    updated_at: str
    linked_tasks: list[TaskLink] = []
    linked_goals: list[int] = []
