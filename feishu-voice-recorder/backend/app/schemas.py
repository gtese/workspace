from typing import Any, Literal

from pydantic import BaseModel, Field

Scene = Literal["meeting", "client", "memo"]
SummarySection = Literal["summary", "key_points", "decisions", "todos", "risks"]


class RecordingCreate(BaseModel):
    title: str = Field(default="未命名会议", max_length=200)
    scene: Scene = "meeting"


class RecordingOut(BaseModel):
    id: str
    title: str
    scene: str
    status: str
    duration_sec: int
    session_span_seconds: int = 0
    capture_gap_seconds: int = 0
    capture_warning: str = ""
    created_at: str
    segment_count: int = 0
    next_segment_index: int = 0
    error: str = ""
    attempt_count: int = 0
    max_attempts: int = 3
    next_retry_at: str | None = None
    cancel_requested: bool = False
    updated_at: str | None = None
    sensitivity: str = "normal"
    share_mode: str = "private"
    summary_version: int = 0
    summary_edited: bool = False
    # 详情接口才带出
    transcript: list[dict[str, Any]] | None = None
    summary: dict[str, Any] | None = None
    audio_url: str | None = None
    doc_url: str | None = None
    feishu_status: str | None = None
    doc_conflict: bool = False
    segment_indexes: list[int] = Field(default_factory=list)
    gaps: list[int] = Field(default_factory=list)


class SegmentOut(BaseModel):
    idx: int
    size: int
    duration_sec: float


class FinishOut(BaseModel):
    id: str
    status: str
    segment_count: int
    gaps: list[int] = Field(default_factory=list)


class HealthOut(BaseModel):
    status: str = "ok"
    version: str = "1.1.2"
    db_ok: bool = True


class SpeakerRenameIn(BaseModel):
    mapping: dict[str, str] = Field(default_factory=dict)


class SearchHit(BaseModel):
    id: str
    title: str
    status: str
    created_at: str
    snippet: str = ""


class SendIn(BaseModel):
    receive_id: str = ""
    receive_id_type: str = "open_id"


class FeishuLoginIn(BaseModel):
    code: str = Field(min_length=1)


class FeishuLoginOut(BaseModel):
    open_id: str
    name: str = ""
    mock: bool = False


class SummaryEditIn(BaseModel):
    summary: dict[str, Any] = Field(default_factory=dict)


class SummaryRegenerateIn(BaseModel):
    section: SummarySection
    instruction: str = Field(default="", max_length=500)


class GlossaryIn(BaseModel):
    term: str = Field(min_length=1, max_length=100)
    note: str = Field(default="", max_length=200)


ShareMode = Literal["org", "external"]
Sensitivity = Literal["normal", "sensitive", "confidential"]


class ShareCreateIn(BaseModel):
    mode: ShareMode = "org"
    days: int = Field(default=7)
    allow_download: bool = True
    allow_copy: bool = True


class PolicyIn(BaseModel):
    sensitivity: Sensitivity = "normal"
