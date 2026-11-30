"""问答 SSE 契约测试（检索命中/未命中/异常）。"""
from __future__ import annotations

import json

import app.routers.qa as qa_module
from app.services.retrieval import ChunkHit


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _events(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.splitlines()
        events.append((lines[0][len("event: ") :], json.loads(lines[1][len("data: ") :])))
    return events


def test_qa_stream_with_hits(client, student, monkeypatch):
    hits = [
        ChunkHit(
            chunk_id=7,
            textbook_id=1,
            page_no=57,
            heading_path=["第二章", "2.3"],
            content="牛顿第二定律 F=ma",
            score=0.9,
        )
    ]
    monkeypatch.setattr(
        qa_module,
        "prepare_qa",
        lambda db, stu, q, subject=None, textbook_id=None: hits,
    )

    def fake_stream(db, stu, question, hits_arg):
        yield "根据教材，"
        yield "F=ma。"

    monkeypatch.setattr(qa_module, "stream_qa", fake_stream)
    headers = _headers(client, student)
    resp = client.post("/api/qa/stream", headers=headers, json={"question": "牛顿第二定律"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["x-accel-buffering"] == "no"
    events = _events(resp.text)
    assert [event for event, _ in events] == ["meta", "delta", "delta", "done"]
    meta = events[0][1]
    assert meta["hits"] == 1
    assert meta["citations"][0]["chunk_id"] == 7
    assert meta["citations"][0]["page_no"] == 57
    assert events[-1][1]["text"] == "根据教材，F=ma。"
    assert events[-1][1]["citations"] == meta["citations"]


def test_qa_stream_refuses_without_hits(client, student, monkeypatch):
    monkeypatch.setattr(
        qa_module,
        "prepare_qa",
        lambda db, stu, q, subject=None, textbook_id=None: [],
    )
    headers = _headers(client, student)
    resp = client.post("/api/qa/stream", headers=headers, json={"question": "超纲内容"})
    assert resp.status_code == 200
    events = _events(resp.text)
    assert [event for event, _ in events] == ["meta", "delta", "done"]
    assert events[0][1] == {"citations": [], "hits": 0}
    assert events[1][1]["text"] == "教材未覆盖该内容"
    assert events[-1][1]["text"] == "教材未覆盖该内容"


def test_qa_stream_retrieval_error_emits_error_event(client, student, monkeypatch):
    def boom(db, stu, q, subject=None, textbook_id=None):
        raise RuntimeError("retrieval down")

    monkeypatch.setattr(qa_module, "prepare_qa", boom)
    headers = _headers(client, student)
    resp = client.post("/api/qa/stream", headers=headers, json={"question": "问题"})
    assert resp.status_code == 200
    assert "retrieval down" not in resp.text
    events = _events(resp.text)
    assert events[-1][0] == "error"
    assert events[-1][1]["message"]


def test_qa_stream_generation_error_emits_error_after_meta(client, student, monkeypatch):
    hits = [ChunkHit(chunk_id=1, textbook_id=1, page_no=1, content="片段", score=0.8)]
    monkeypatch.setattr(
        qa_module,
        "prepare_qa",
        lambda db, stu, q, subject=None, textbook_id=None: hits,
    )

    def boom(db, stu, question, hits_arg):
        yield "开始"
        raise RuntimeError("llm down")

    monkeypatch.setattr(qa_module, "stream_qa", boom)
    headers = _headers(client, student)
    resp = client.post("/api/qa/stream", headers=headers, json={"question": "问题"})
    assert resp.status_code == 200
    assert "llm down" not in resp.text
    events = _events(resp.text)
    assert events[0][0] == "meta"
    assert events[-1][0] == "error"


def test_qa_requires_student(client, student, parent):
    body = {"question": "牛顿第二定律"}
    assert client.post("/api/qa/stream", json=body).status_code == 401
    assert client.post("/api/qa/stream", headers=_headers(client, parent), json=body).status_code == 403
    # 学生角色可以进入后续检索（此处用 monkeypatch 避免真实服务）。
    assert client.post("/api/qa/stream", headers=_headers(client, student), json=body).status_code == 200
