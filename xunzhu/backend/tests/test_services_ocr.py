"""ocr 单测：Pillow 预压、JSON 校验、confidence 裁剪、Mock 不走网络。"""
# ruff: noqa: E402,I001
from __future__ import annotations

import io
import json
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
from PIL import Image  # noqa: E402
from app.ai.client import AIResult  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.errors import AppError  # noqa: E402
from app.models import Exercise, UsageLog, User  # noqa: E402
from app.services import ocr  # noqa: E402


@pytest.fixture()
def db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _exercise(db) -> Exercise:
    user = User(feishu_open_id=f"u-{uuid.uuid4().hex[:8]}", role="student", grade="高一")
    db.add(user)
    db.commit()
    db.refresh(user)
    exercise = Exercise(
        user_id=user.id,
        image_keys=["exercises/a.jpg"],
        image_sha256=uuid.uuid4().hex * 2,
        status="uploaded",
    )
    db.add(exercise)
    db.commit()
    db.refresh(exercise)
    return exercise


def _make_image(path, size=(3000, 2000)) -> str:
    image = Image.new("RGB", size, (255, 255, 255))
    image.save(path, format="PNG")
    return str(path)


def test_recognize_with_mock_returns_validated_questions(db, tmp_path, monkeypatch):
    exercise = _exercise(db)
    image_path = _make_image(tmp_path / "hw.png")

    def _boom(*_args, **_kwargs):
        raise AssertionError("Mock 模式不应发起网络请求")

    monkeypatch.setattr(httpx, "Client", _boom)
    result = ocr.recognize_exercise(db, exercise, [image_path])
    assert result["ocr_text"]
    assert len(result["questions"]) == 2
    assert db.query(UsageLog).filter(UsageLog.kind == "ocr").count() == 1
    for question in result["questions"]:
        assert isinstance(question["no"], int)
        assert question["stem"]
        assert question["confidence"] is None or 0.0 <= question["confidence"] <= 1.0
        if question["bbox"] is not None:
            assert len(question["bbox"]) == 4
            assert all(0.0 <= value <= 1.0 for value in question["bbox"])


def test_recognize_precompresses_and_clamps_values(db, tmp_path, monkeypatch):
    exercise = _exercise(db)
    image_path = _make_image(tmp_path / "big.jpg", size=(3000, 2000))

    class FakeAI:
        def __init__(self):
            self.images: list[bytes] = []

        def vision(self, image_bytes, prompt, model=None, json_mode=True):
            self.images.append(image_bytes)
            body = {
                "questions": [
                    {
                        "no": 1,
                        "stem": "第一题",
                        "student_answer": "答案",
                        "bbox": [0.1, 0.2, 0.9, 0.4],
                        "confidence": 2.5,
                    },
                    {"no": 2, "stem": "", "confidence": 0.5},
                    {
                        "no": 3,
                        "stem": "第三题",
                        "bbox": [10, 20, 30, 40],
                        "confidence": -1,
                    },
                ],
                "ocr_text": "整页文字",
            }
            return AIResult("```json\n" + json.dumps(body, ensure_ascii=False) + "\n```", "qwen-vl-max")

    fake = FakeAI()
    monkeypatch.setattr(ocr, "get_ai", lambda: fake)
    result = ocr.recognize_exercise(db, exercise, [image_path])

    assert len(fake.images) == 1
    with Image.open(io.BytesIO(fake.images[0])) as compressed:
        assert compressed.format == "JPEG"
        assert max(compressed.size) <= 1568
    assert [item["no"] for item in result["questions"]] == [1, 3]
    assert result["questions"][0]["confidence"] == 1.0
    assert result["questions"][0]["bbox"] == [0.1, 0.2, 0.9, 0.4]
    assert result["questions"][1]["confidence"] == 0.0
    assert result["questions"][1]["bbox"] is None


def test_recognize_missing_file_raises(db):
    exercise = _exercise(db)
    with pytest.raises(AppError):
        ocr.recognize_exercise(db, exercise, ["/tmp/definitely-not-here-xz.png"])
