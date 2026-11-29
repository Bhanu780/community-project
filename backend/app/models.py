"""Pydantic schemas shared by the API, the extension and the eval script."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

Action = Literal["click", "type", "select", "check", "navigate", "scroll", "wait", "verify", "other"]
GroundStatus = Literal["match", "moved", "removed", "unsure"]


class Step(BaseModel):
    index: int
    action: Action = "click"
    target_text: str = Field("", description="Visible text/label of the element in the video")
    target_description: str = Field("", description="What the element is / where it sits")
    input_value: Optional[str] = None
    page_hint: str = ""
    timestamp: Optional[float] = None
    screenshot: Optional[str] = None  # URL path served by the backend, e.g. /files/frames/<plan>/003.jpg
    sensitive: bool = False  # password / OTP: guide only, never touch
    notes: str = ""

    @property
    def instruction(self) -> str:
        t = self.target_text or self.target_description or "the highlighted element"
        if self.action == "type":
            if self.sensitive:
                return f"Type your {t} yourself (Saksham never reads it)"
            return f"Enter {self.input_value!r} in '{t}'" if self.input_value else f"Fill in '{t}'"
        if self.action == "select":
            if not self.input_value:
                return f"Choose an option in '{t}'"
            return f"Select '{self.input_value}'" if self.input_value == t else f"Select '{self.input_value}' in '{t}'"
        if self.action == "check":
            return f"Tick '{t}'"
        if self.action == "navigate":
            return f"Go to {t}"
        if self.action == "verify":
            return f"Check that you see '{t}'"
        return f"Click '{t}'"


class Plan(BaseModel):
    id: str
    title: str = "Untitled tutorial"
    source_url: str = ""
    source_type: Literal["youtube", "upload", "demo"] = "youtube"
    video_date: Optional[str] = None  # YYYY-MM-DD
    target_site: str = ""
    status: Literal["processing", "ready", "error"] = "processing"
    progress: str = ""
    error: Optional[str] = None
    extractor: str = ""
    warnings: list[str] = []
    transcript: list[dict] = []  # [{start, text}]
    steps: list[Step] = []
    created_at: float = 0
    updated_at: float = 0


class PlanSummary(BaseModel):
    id: str
    title: str
    source_type: str
    video_date: Optional[str]
    target_site: str
    status: str
    step_count: int
    extractor: str
    updated_at: float


class CreatePlanRequest(BaseModel):
    video_url: str
    target_site: str = ""
    force: bool = False
    transcript: str = ""  # optional: pasted from YouTube's "Show transcript" when the server can't fetch it


class UpdatePlanRequest(BaseModel):
    title: Optional[str] = None
    target_site: Optional[str] = None
    steps: Optional[list[Step]] = None


class Rect(BaseModel):
    x: float = 0
    y: float = 0
    w: float = 0
    h: float = 0


class DomElement(BaseModel):
    id: str
    tag: str
    role: str = ""
    text: str = ""
    label: str = ""
    placeholder: str = ""
    name: str = ""
    type: str = ""
    href: str = ""
    section: str = ""
    nearby: str = ""
    visible: bool = True
    disabled: bool = False
    rect: Optional[Rect] = None


class PageSnapshot(BaseModel):
    url: str = ""
    title: str = ""
    headings: list[str] = []
    elements: list[DomElement] = []
    screenshot: Optional[str] = None  # optional data URL (jpeg) of the visible viewport


class GroundRequest(BaseModel):
    plan_id: Optional[str] = None
    step_index: int = 0
    step: Optional[Step] = None  # ground an ad-hoc step instead of a stored one
    page: PageSnapshot
    use_llm: bool = True


class Candidate(BaseModel):
    element_id: str
    score: float
    text: str


class Alternative(BaseModel):
    element_id: Optional[str] = None
    message: str = ""
    skip_to: Optional[int] = None


class GroundResult(BaseModel):
    step_index: int
    status: GroundStatus
    element_id: Optional[str] = None
    confidence: float = 0.0
    message: str = ""
    instruction: str = ""
    alternative: Optional[Alternative] = None
    candidates: list[Candidate] = []
    method: str = "heuristic"
