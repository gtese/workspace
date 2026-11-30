"""tts 单测：LaTeX 口语化、Mock 落 audio_text、真实模式缓存。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import hashlib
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

import pytest  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Attempt, Exercise, UsageLog, User  # noqa: E402
from app.services import tts  # noqa: E402
from app.storage import get_storage  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _attempt(db) -> Attempt:
    user = User(feishu_open_id=f"u-{uuid.uuid4().hex[:8]}", role="student", grade="高一")
    db.add(user)
    db.commit()
    db.refresh(user)
    exercise = Exercise(
        user_id=user.id,
        image_keys=["exercises/x.jpg"],
        image_sha256=uuid.uuid4().hex * 2,
        status="done",
    )
    db.add(exercise)
    db.commit()
    db.refresh(exercise)
    attempt = Attempt(
        exercise_id=exercise.id,
        user_id=user.id,
        q_no=1,
        stem="题",
        student_ans="答",
        analysis_md="由 $a=\\frac{F}{m}$ 得 $a=3\\,\\mathrm{m/s^2}$。",
        steps=[
            {
                "no": 1,
                "title": "受力分析",
                "content_md": "由 $F=ma$ 得 $a=\\frac{F}{m}$。",
                "citation": "[教材 P57 §2.3]",
            }
        ],
        status="done",
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    return attempt


def test_spoken_text_removes_latex_and_markdown():
    text = tts.spoken_text(
        "## 第 1 步\n由 $a=\\frac{F}{m}$ 得 $a=3\\,\\mathrm{m/s^2}$，"
        "面积 $S=\\pi r^2$，$\\sqrt{x^2+y^2}$。"
    )
    assert "\\frac" not in text
    assert "$" not in text
    assert "m 分之 F" in text
    assert "的平方" in text
    assert "根号" in text
    assert "派" in text
    assert "第 1 步" in text


def test_synthesize_mock_writes_audio_text(db):
    attempt = _attempt(db)
    key = tts.synthesize_tts(db, attempt, attempt.user_id)
    assert key is None
    db.refresh(attempt)
    assert attempt.audio_key is None
    assert attempt.audio_text
    assert "\\frac" not in (attempt.audio_text or "")


def test_synthesize_real_mode_caches_by_hash(db, monkeypatch):
    attempt = _attempt(db)

    class FakeAI:
        def __init__(self):
            self.calls = 0

        def tts(self, text):
            self.calls += 1
            return b"ID3FAKEAUDIO"

    fake = FakeAI()
    monkeypatch.setattr(tts.settings, "ai_mock", False)
    monkeypatch.setattr(tts, "get_ai", lambda: fake)
    monkeypatch.setattr(tts, "_dashscope_tts", lambda text: None)

    key = tts.synthesize_tts(db, attempt, attempt.user_id)
    expected = hashlib.sha1((attempt.audio_text or "").encode("utf-8")).hexdigest()
    assert key == f"tts/{expected}.mp3"
    assert get_storage().read_bytes(key) == b"ID3FAKEAUDIO"
    assert fake.calls == 1
    assert db.query(UsageLog).filter(UsageLog.kind == "tts").count() == 1

    # 第二次命中缓存，不再调用模型
    key2 = tts.synthesize_tts(db, attempt, attempt.user_id)
    assert key2 == key
    assert fake.calls == 1
