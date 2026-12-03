"""tutor 单测：流式问答拒答、引用校验、状态机、失败降级、superseded。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import os
import tempfile
import uuid

if "DATABASE_URL" not in os.environ:
    _TMP = tempfile.mkdtemp(prefix="xunzhu-svc-")
    os.environ.update(
        {
            "APP_ENV": "test",
            "AI_MOCK": "1",
            "DEV_AUTH": "1",
            "APP_SECRET_KEY": "test-secret-key-not-for-production",
            "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
            "STORAGE_LOCAL_DIR": f"{_TMP}/files",
            "REDIS_URL": "",
        }
    )

import httpx  # noqa: E402
import pytest  # noqa: E402
from app.ai.client import AIResult  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.models import Attempt, Exercise, KpMastery, UsageLog, User  # noqa: E402
from app.schemas import AttemptOut  # noqa: E402
from app.services import tutor  # noqa: E402
from app.services.retrieval import ChunkHit  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _student(db) -> User:
    user = User(
        feishu_open_id=f"u-{uuid.uuid4().hex[:8]}",
        name="小明",
        role="student",
        grade="高一",
        edition="人教版",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _exercise(db, user, *, status="confirmed", questions=None) -> Exercise:
    exercise = Exercise(
        user_id=user.id,
        image_keys=["exercises/x.jpg"],
        image_sha256=uuid.uuid4().hex * 2,
        ocr_confirmed=status in {"confirmed", "analyzing", "done"},
        status=status,
        questions=questions
        or [
            {
                "no": 1,
                "stem": "已知物体质量 m=2kg，受到水平恒力 F=6N，求加速度 a。",
                "student_answer": "a = 3 m/s²",
            }
        ],
    )
    db.add(exercise)
    db.commit()
    db.refresh(exercise)
    return exercise


def _hits(pages=(57, 58, 59)) -> list[ChunkHit]:
    headings = {57: ["2.3 牛顿第二定律"], 58: ["2.3 牛顿第二定律"], 59: ["2.4 摩擦力"]}
    return [
        ChunkHit(
            chunk_id=page,
            textbook_id=1,
            page_no=page,
            heading_path=headings.get(page, ["9.9 无关"]),
            content=f"页码 {page} 的教材内容",
            score=0.1,
            vector_score=0.8,
        )
        for page in pages
    ]


def test_stream_qa_refuses_without_hits(db):
    student = _student(db)
    assert "".join(tutor.stream_qa(db, student, "牛顿第二定律是什么", [])) == tutor.REFUSAL_TEXT


def test_stream_qa_streams_with_hits_and_no_network(db, monkeypatch):
    student = _student(db)

    def _boom(*_args, **_kwargs):
        raise AssertionError("Mock 模式不应发起网络请求")

    monkeypatch.setattr(httpx, "Client", _boom)
    text = "".join(tutor.stream_qa(db, student, "牛顿第二定律", _hits()))
    assert text
    assert "牛顿" in text or "加速度" in text
    assert db.query(UsageLog).filter(UsageLog.kind == "qa").count() == 1


def test_analyze_requires_confirmed_state(db):
    student = _student(db)
    exercise = _exercise(db, student, status="uploaded")
    with pytest.raises(AppError):
        list(tutor.analyze_exercise(db, exercise))


def test_analyze_citation_validation_and_attempt_shape(db, monkeypatch):
    student = _student(db)
    exercise = _exercise(db, student)
    monkeypatch.setattr(tutor, "search", lambda *_a, **_k: _hits())

    events = list(tutor.analyze_exercise(db, exercise))
    assert events[-1]["event"] == "done"
    stages = [event["data"]["stage"] for event in events if event["event"] == "stage"]
    assert "ocr" in stages and "retrieval" in stages and "generating" in stages

    payload = events[-1]["data"]["attempts"][0]
    # AttemptOut 兼容性：路由层会把它转成 AttemptOut
    validated = AttemptOut.model_validate(payload)
    assert validated.q_no == 1
    assert validated.status == "done"
    assert len(validated.steps or []) >= 2
    assert len(validated.citations or []) == 3
    assert all(step["citation"] for step in validated.steps)

    attempt = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).one()
    assert attempt.superseded is False
    assert attempt.status == "done"
    assert attempt.analysis_md and "未溯源" not in attempt.analysis_md
    # 掌握度/错题联动
    assert db.query(KpMastery).count() >= 2
    db.refresh(exercise)
    assert exercise.status == "done"
    assert db.query(UsageLog).filter(UsageLog.kind == "tutor").count() >= 2


def test_analyze_drops_unmatched_citation(db, monkeypatch):
    student = _student(db)
    exercise = _exercise(db, student)
    monkeypatch.setattr(tutor, "search", lambda *_a, **_k: _hits(pages=(3,)))

    events = list(tutor.analyze_exercise(db, exercise))
    assert events[-1]["event"] == "done"
    attempt = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).one()
    assert attempt.citations == []
    assert all(step["citation"] is None for step in attempt.steps)
    assert "未溯源" in (attempt.analysis_md or "")


def test_analyze_parse_failure_yields_error_not_raise(db, monkeypatch):
    student = _student(db)
    exercise = _exercise(db, student)

    class BrokenAI:
        def chat(self, messages, model=None, json_mode=False, **_kwargs):
            prompt = messages[0]["content"]
            if "[[TASK:KP]]" in prompt:
                return AIResult('{"kp_tags":["牛顿第二定律"]}', model or "mock")
            return AIResult("这不是 JSON", model or "mock")

    monkeypatch.setattr(tutor, "get_ai", lambda: BrokenAI())
    monkeypatch.setattr(tutor, "search", lambda *_a, **_k: _hits())

    events = list(tutor.analyze_exercise(db, exercise))
    assert any(event["event"] == "error" for event in events)
    assert events[-1]["event"] == "done"
    attempt = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).one()
    assert attempt.status == "failed"
    assert attempt.steps is None
    # 解析失败也要保住已发生的模型调用用量
    assert db.query(UsageLog).filter(UsageLog.kind == "tutor").count() >= 1


def test_regenerate_supersedes_old_attempts(db, monkeypatch):
    student = _student(db)
    exercise = _exercise(db, student)
    monkeypatch.setattr(tutor, "search", lambda *_a, **_k: _hits())

    list(tutor.analyze_exercise(db, exercise))
    first = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).all()
    assert first and all(not item.superseded for item in first)

    db.refresh(exercise)
    exercise.status = "confirmed"
    db.commit()
    list(tutor.analyze_exercise(db, exercise))

    rows = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).all()
    active = [row for row in rows if not row.superseded]
    superseded = [row for row in rows if row.superseded]
    assert len(active) == 1
    assert len(superseded) == 1
