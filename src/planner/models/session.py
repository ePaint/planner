"""Session models."""

from pydantic import BaseModel


class Session(BaseModel):
    id: int
    started_at: str
    ended_at: str | None = None
    summary: str | None = None
    project_context: str | None = None
    notes: list["SessionNote"] = []


class SessionNote(BaseModel):
    id: int
    session_id: int
    content: str
    task_id: int | None = None
    created_at: str
