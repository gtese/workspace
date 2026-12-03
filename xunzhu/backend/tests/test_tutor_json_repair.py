"""讲解 JSON 容错：LaTeX 非法转义与截断。"""
from __future__ import annotations

from app.ai.client import AIResult
from app.models import Attempt, Exercise, User
from app.services import tutor


def test_extract_json_repairs_latex_and_truncation():
    bad = (
        '{"steps":[{"no":1,"title":"t","content_md":"代入 $\\frac{1}{2}$ 与 $\\left(x\\right)$"}],'
        '"final_answer":"ok","is_correct":false,"kp_tags":["a"]}'
    )
    body = tutor._extract_json(bad)
    assert body["steps"][0]["content_md"].count("\\frac") == 1
    assert "\\left" in body["steps"][0]["content_md"]

    truncated = '{"steps":[{"no":1,"title":"t","content_md":"x"}],"final_answer":"ok"'
    assert tutor._extract_json(truncated)["final_answer"] == "ok"

    fenced = "```json\n" + bad + "\n```"
    assert tutor._extract_json(fenced)["is_correct"] is False


class _FakeAI:
    def __init__(self, text: str):
        self.text = text

    def chat(self, *_args, **_kwargs):
        return AIResult(self.text, "fake-model", 10, 10)


def test_analyze_survives_malformed_json(db, monkeypatch):
    student = User(feishu_open_id="stu-json", name="小明", role="student", grade="8年级", edition="沪教版")
    db.add(student)
    db.commit()
    exercise = Exercise(
        user_id=student.id,
        image_keys=[],
        image_sha256="f" * 64,
        questions=[{"no": 1, "stem": "求 $\\frac{1}{2}+\\frac{1}{3}$", "student_answer": "1/5"}],
        status="confirmed",
    )
    db.add(exercise)
    db.commit()

    malformed = (
        '{"steps":['
        '{"no":1,"title":"通分","content_md":"先通分：$\\frac{1}{2}+\\frac{1}{3}$","citation":"[教材 P57 §2.3]"},'
        '{"no":2,"title":"计算","content_md":"$\\left(3+2\\right)/6=5/6$","citation":"[教材 P57 §2.3]"}'
        '],"final_answer":"5/6","is_correct":false,"kp_tags":["分数加法"]}'
    )
    monkeypatch.setattr(tutor, "get_ai", lambda: _FakeAI(malformed))
    monkeypatch.setattr(tutor, "search", lambda *a, **k: [])

    events = list(tutor.analyze_exercise(db, exercise))
    kinds = [e["event"] for e in events]
    assert "done" in kinds, kinds
    done = next(e for e in events if e["event"] == "done")
    assert done["data"]["attempts"], done
    attempt = db.query(Attempt).filter(Attempt.exercise_id == exercise.id).one()
    assert attempt.status == "done"
    assert attempt.steps and "\\frac" in attempt.steps[0]["content_md"]


def test_extract_json_empty_raises():
    import pytest

    with pytest.raises(ValueError, match="未返回内容"):
        tutor._extract_json("   ")


class _EmptyThenOkAI:
    def __init__(self):
        self.calls = 0

    def chat(self, *_args, **_kwargs):
        self.calls += 1
        if self.calls == 1:
            return AIResult("", "fake-model", 100, 0, {"finish_reason": "length"})
        return AIResult('{"steps":[],"final_answer":"ok"}', "fake-model", 50, 20, {})


def test_json_chat_retries_empty_output(db, monkeypatch):
    student = User(feishu_open_id="stu-empty", name="小明", role="student", grade="8年级", edition="沪教版")
    db.add(student)
    db.commit()
    ai = _EmptyThenOkAI()
    result = tutor._json_chat(ai, db, student.id, [{"role": "user", "content": "输出 json"}])
    assert result.text.startswith("{")
    assert ai.calls == 2


def test_extract_json_wraps_top_level_step_array():
    arr = (
        '[{"step":1,"title":"t","content_md":"$\\\\frac{1}{2}$ 与 $\\\\left(x\\\\right)$"},'
        '{"step":2,"title":"u","content_md":"$\\\\triangle ABC$"}]'
    )
    body = tutor._extract_json(arr)
    assert len(body["steps"]) == 2
    assert "\\frac" in body["steps"][0]["content_md"]
