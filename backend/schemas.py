"""Request / response models (Pydantic)."""
from typing import List, Optional

from pydantic import BaseModel, Field


class TaskRequest(BaseModel):
    description: str


class AvailabilityUpdate(BaseModel):
    available: bool


class SourceLink(BaseModel):
    title: str
    url: str
    snippet: Optional[str] = None


class ResearchDetails(BaseModel):
    summary: Optional[str] = None
    key_findings: List[str] = Field(default_factory=list)
    analysis: Optional[str] = None
    used_web_search: bool = False
    search_query: Optional[str] = None
    search_status: str = "skipped"
    model: Optional[str] = None
    mode: str = "fallback"
    error: Optional[str] = None
    source_count: int = 0


class ResearchStatusResponse(BaseModel):
    agent: str = "Research Agent"
    groq_configured: bool
    tavily_configured: bool
    model: str
    search_mode: str
    search_depth: str
    max_results: int
    timeout_seconds: float
    status: str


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
    sources: List[SourceLink] = Field(default_factory=list)
    research_details: Optional[ResearchDetails] = None
