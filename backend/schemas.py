"""Request / response models (Pydantic)."""
from typing import Optional

from pydantic import BaseModel


class TaskRequest(BaseModel):
    description: str


class AvailabilityUpdate(BaseModel):
    available: bool


class TaskResponse(BaseModel):
    task_id: int
    status: str
    selected_agent: str
    task_category: str
    rebalanced: bool
    scheduler_score: float
    reason: str
    result: str
    duration_seconds: Optional[float] = None
