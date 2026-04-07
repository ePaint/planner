"""Plan models."""

from pydantic import BaseModel


class PlanEntry(BaseModel):
    id: int
    plan_id: int
    task_id: int
    task_title: str = ""
    position: int = 0
    notes: str | None = None
    completed: bool = False


class Plan(BaseModel):
    id: int
    plan_date: str
    plan_type: str
    notes: str | None = None
    created_at: str
    updated_at: str
    entries: list[PlanEntry] = []
