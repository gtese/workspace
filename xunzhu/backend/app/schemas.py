"""API 出入参 Schema（Pydantic v2）。前端契约见 docs/09-implementation-spec.md。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------- 鉴权
class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshIn(BaseModel):
    refresh_token: str


class DevLoginIn(BaseModel):
    open_id: str = Field(min_length=2, max_length=128)
    name: str | None = None
    role: str = "student"


class FeishuCallbackIn(BaseModel):
    code: str
    state: str | None = None


class PasswordLoginIn(BaseModel):
    username: str = Field(min_length=2, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class UserOut(ORMModel):
    id: int
    name: str | None
    role: str
    grade: str | None
    edition: str | None
    relation: str | None
    avatar_url: str | None


class ChildOut(BaseModel):
    id: int
    name: str | None
    grade: str | None
    edition: str | None
    is_primary: bool


class MeOut(BaseModel):
    user: UserOut
    children: list[ChildOut] = Field(default_factory=list)
    unread_mistakes: int = 0


class ProfilePatchIn(BaseModel):
    name: str | None = Field(default=None, max_length=64)
    grade: str | None = Field(default=None, max_length=32)
    edition: str | None = Field(default=None, max_length=32)
    relation: str | None = Field(default=None, max_length=16)


# ---------------------------------------------------------------- 教材
class TextbookOut(ORMModel):
    id: int
    subject: str
    grade: str
    edition: str
    volume: str | None
    title: str
    file_size: int | None
    page_count: int | None
    status: str
    parse_stats: dict | None
    is_active: bool
    created_at: datetime | None = None


class TextbookDetail(TextbookOut):
    pages_done: int = 0
    pages_total: int = 0
    chunks: int = 0


class UploadInitIn(BaseModel):
    filename: str = Field(min_length=1, max_length=200)
    size: int = Field(gt=0)
    sha256: str = Field(min_length=64, max_length=64)
    subject: str = Field(min_length=1, max_length=16)
    grade: str = Field(min_length=1, max_length=32)
    edition: str = "人教版"
    volume: str | None = None
    title: str = Field(min_length=1, max_length=200)


class UploadInitOut(BaseModel):
    upload_id: str
    part_size: int
    parts: int


class UploadCompleteIn(BaseModel):
    parts: int = Field(gt=0)
    sha256: str | None = None


class ParseStats(BaseModel):
    total_pages: int = 0
    l1: int = 0
    l2: int = 0
    l3: int = 0
    failed: int = 0
    cost_cny: float = 0.0
    elapsed_seconds: float = 0.0


# ---------------------------------------------------------------- 任务
class JobOut(ORMModel):
    id: str
    kind: str
    ref_id: int | None
    status: str
    progress: int
    total: int
    error: str | None
    result: dict | None = None


# ---------------------------------------------------------------- 作业
class QuestionItem(BaseModel):
    no: int
    stem: str
    student_answer: str | None = None
    bbox: list[float] | None = None
    confidence: float | None = None


class AttemptStep(BaseModel):
    no: int
    title: str
    content_md: str
    citation: str | None = None


class Citation(BaseModel):
    chunk_id: int | None = None
    textbook_id: int | None = None
    page_no: int | None = None
    heading_path: list[str] | None = None
    quote: str | None = None


class AttemptOut(ORMModel):
    id: int
    exercise_id: int
    q_no: int
    stem: str | None
    student_ans: str | None
    correct_ans: str | None
    is_correct: bool | None
    analysis_md: str | None
    steps: list | None
    citations: list | None
    kp_tags: list | None
    audio_key: str | None
    status: str
    created_at: datetime | None = None


class ExerciseOut(ORMModel):
    id: int
    status: str
    ocr_confirmed: bool
    questions: list | None
    ocr_text: str | None
    image_keys: list
    source_type: str
    created_at: datetime | None = None


class ExerciseDetail(ExerciseOut):
    image_urls: list[str] = Field(default_factory=list)
    attempts: list[AttemptOut] = Field(default_factory=list)


class ConfirmQuestionsIn(BaseModel):
    questions: list[QuestionItem] = Field(min_length=1, max_length=30)


class QAIn(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    subject: str | None = Field(default=None, max_length=16)
    textbook_id: int | None = None


class AskStepIn(BaseModel):
    step_no: int


# ---------------------------------------------------------------- 错题与学情
class MistakeOut(ORMModel):
    id: int
    attempt_id: int
    kp_id: int | None
    kp_name: str | None = None
    review_count: int
    next_review_at: datetime | None
    mastered: bool
    stem: str | None = None
    q_no: int | None = None


class ReviewIn(BaseModel):
    result: str = Field(pattern="^(again|hard|good|easy)$")


class MasteryItem(BaseModel):
    kp_id: int
    kp_name: str
    total: int
    wrong: int
    mastery: float
    sample_enough: bool = True


class MasteryOut(BaseModel):
    items: list[MasteryItem]
    weak: list[MasteryItem] = Field(default_factory=list)


class OverviewOut(BaseModel):
    exercises: int = 0
    attempts: int = 0
    correct_rate: float = 0.0
    mistakes_open: int = 0
    streak_days: int = 0


# ---------------------------------------------------------------- 家长
class BindIn(BaseModel):
    code: str = Field(min_length=4, max_length=64)


class InviteOut(BaseModel):
    code: str
    expires_at: datetime


class WeeklyReportOut(BaseModel):
    student_id: int
    student_name: str | None
    week_start: str
    exercises: int = 0
    attempts: int = 0
    correct_rate: float = 0.0
    top_weak: list[MasteryItem] = Field(default_factory=list)
    suggestion: str | None = None


# ---------------------------------------------------------------- 管理端
class AdminUserPatchIn(BaseModel):
    grade: str | None = Field(default=None, max_length=32)
    edition: str | None = Field(default=None, max_length=32)
    role: str | None = Field(default=None, pattern="^(student|parent|admin)$")
    status: str | None = Field(default=None, pattern="^(active|disabled)$")


class AdminUserOut(ORMModel):
    id: int
    name: str | None
    username: str | None = None
    role: str
    grade: str | None
    edition: str | None
    status: str
    created_at: datetime | None = None


class AdminUserCreateIn(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    name: str | None = Field(default=None, max_length=64)
    role: str = Field(pattern="^(student|parent|admin)$")
    grade: str | None = Field(default=None, max_length=32)
    edition: str | None = Field(default=None, max_length=32)
    relation: str | None = Field(default=None, max_length=16)


class AdminPasswordResetIn(BaseModel):
    password: str = Field(min_length=8, max_length=128)
    username: str | None = Field(default=None, min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")


class AdminStatsOut(BaseModel):
    users: dict
    textbooks: dict
    exercises: int
    attempts: int
    today_cost_cny: float
    month_cost_cny: float
    failed_jobs: int


class UsageDay(BaseModel):
    day: str
    cost_cny: float
    calls: int


class AuditOut(ORMModel):
    id: int
    user_id: int | None
    action: str
    target: str | None
    detail: dict | None
    created_at: datetime | None = None
