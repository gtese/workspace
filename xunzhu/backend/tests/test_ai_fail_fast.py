"""AI 调用失败快速失败与解析中止测试。"""
from __future__ import annotations

import json

import pytest

import app.ai.client as ai_client
from app.ai.client import AIAuthError, AIError, AIModelError, DashScopeAI
from app.models import Textbook, TextbookPage, User
from app.services import pdf_parser
from app.storage import get_storage


class _FakeResponse:
    def __init__(self, status: int, body: dict):
        self.status_code = status
        self.text = json.dumps(body, ensure_ascii=False)

    def json(self):
        return json.loads(self.text)


class _FakeClient:
    def __init__(self, status: int, body: dict):
        self._resp = _FakeResponse(status, body)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def post(self, *args, **kwargs):
        return self._resp


def _fake_http(monkeypatch, status: int, body: dict, calls: list | None = None):
    class Client:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, *a, **kw):
            if calls is not None:
                calls.append(1)
            return _FakeResponse(status, body)

    monkeypatch.setattr(ai_client.httpx, "Client", Client)


def _ai(monkeypatch) -> DashScopeAI:
    monkeypatch.setattr(ai_client.settings, "dashscope_api_key", "test-key", raising=False)
    monkeypatch.setattr(ai_client.settings, "dashscope_base_url", "https://example.invalid/v1", raising=False)
    return DashScopeAI()


def test_quota_403_is_fatal_without_retry(monkeypatch):
    calls: list = []
    _fake_http(
        monkeypatch,
        403,
        {"error": {"message": "Free quota exhausted", "code": "insufficient_quota"}},
        calls,
    )
    ai = _ai(monkeypatch)
    with pytest.raises(AIAuthError) as exc:
        ai.chat([{"role": "user", "content": "hi"}])
    assert "quota" in str(exc.value).lower() or "额度" in str(exc.value)
    assert len(calls) == 1


def test_model_404_is_fatal(monkeypatch):
    _fake_http(monkeypatch, 404, {"error": {"message": "Model not exist.", "code": "model_not_found"}})
    ai = _ai(monkeypatch)
    with pytest.raises(AIModelError):
        ai.chat([{"role": "user", "content": "hi"}], model="qwen-vl-max")


def test_500_retries_three_times(monkeypatch):
    calls: list = []
    _fake_http(monkeypatch, 500, {"error": {"message": "boom"}}, calls)
    monkeypatch.setattr(ai_client.time, "sleep", lambda *_: None)
    ai = _ai(monkeypatch)
    with pytest.raises(AIError):
        ai.chat([{"role": "user", "content": "hi"}])
    assert len(calls) == 3


def _make_pdf(path, pages: int = 3) -> None:
    import fitz

    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} content for parser test.")
    doc.save(path)
    doc.close()


def test_parse_aborts_immediately_on_auth_error(db, monkeypatch, tmp_path):
    admin = User(feishu_open_id="admin-x", name="管理员", role="admin", edition="人教版")
    db.add(admin)
    db.commit()

    pdf_path = tmp_path / "book.pdf"
    _make_pdf(pdf_path, pages=5)
    key = "textbooks/aa/parse-fail.pdf"
    get_storage().save_bytes(key, pdf_path.read_bytes())

    book = Textbook(
        subject="数学",
        grade="8年级",
        edition="沪教版",
        volume="上册",
        title="解析失败测试",
        file_key=key,
        file_sha256="b" * 64,
        file_size=pdf_path.stat().st_size,
        status="pending",
        created_by=admin.id,
    )
    db.add(book)
    db.commit()

    def _boom(*_args, **_kwargs):
        raise AIAuthError("AI 额度不足或无权限：Free quota exhausted")

    monkeypatch.setattr(pdf_parser, "_parse_page", _boom)
    stats = pdf_parser.parse_textbook(db, book.id)

    db.refresh(book)
    assert stats.get("fatal_error")
    assert "额度" in stats["fatal_error"] or "quota" in stats["fatal_error"].lower()
    assert book.status == "failed"
    # 只处理了第一页就中止，不会把整册跑完
    pages = db.query(TextbookPage).filter(TextbookPage.textbook_id == book.id).all()
    assert len(pages) == 1
    assert pages[0].status == "failed"
    assert book.parse_stats.get("fatal_error")


def test_json_mode_falls_back_when_model_rejects_response_format(monkeypatch):
    responses = [
        _FakeResponse(
            400,
            {
                "error": {
                    "message": "'messages' must contain the word 'json' in some form",
                    "code": "invalid_parameter_error",
                }
            },
        ),
        _FakeResponse(200, {"choices": [{"message": {"content": '{"ok": true}'}}]}),
    ]
    payloads: list[dict] = []

    class Client:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def post(self, *a, **kw):
            payloads.append(dict(kw.get("json") or {}))
            return responses.pop(0)

    monkeypatch.setattr(ai_client.httpx, "Client", Client)
    ai = _ai(monkeypatch)
    result = ai.chat([{"role": "user", "content": "输出 json"}], json_mode=True)
    assert result.text.startswith("{")
    assert "response_format" in payloads[0]
    assert "response_format" not in payloads[1]
