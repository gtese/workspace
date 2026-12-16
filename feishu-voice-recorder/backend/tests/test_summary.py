"""纪要可编辑/版本历史/局部重新生成/术语表/引用锚点。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402

from tests.test_audio import make_wav  # noqa: E402

HEADERS = {"X-Employee-Open-Id": "u_summary"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _done(client: TestClient, tmp_path: Path, owner: str = "u_summary") -> str:
    headers = {"X-Employee-Open-Id": owner}
    rid = client.post("/api/v1/recordings", json={"title": "纪要编辑", "scene": "meeting"}, headers=headers).json()["id"]
    wav = make_wav(tmp_path / "s.wav", 1.0)
    with wav.open("rb") as fh:
        client.post(
            f"/api/v1/recordings/{rid}/segments?idx=0",
            files={"file": ("s.wav", fh, "audio/wav")},
            headers=headers,
        )
    assert client.post(f"/api/v1/recordings/{rid}/finish", headers=headers).status_code == 200
    return rid


def test_mock_summary_has_citations_and_version(client: TestClient, tmp_path: Path) -> None:
    rid = _done(client, tmp_path)
    body = client.get(f"/api/v1/recordings/{rid}", headers=HEADERS).json()
    assert body["summary_version"] >= 1
    s = body["summary"]
    assert "〔seg " in s["key_points"][0]
    assert body["segment_indexes"] == [0]


def test_edit_summary_saves_new_version(client: TestClient, tmp_path: Path) -> None:
    rid = _done(client, tmp_path)
    r = client.put(
        f"/api/v1/recordings/{rid}/summary",
        json={
            "summary": {
                "summary": "人工修改后的摘要",
                "key_points": ["要点A 〔seg 0〕"],
                "decisions": [],
                "todos": [{"owner": "张三", "item": "跟进", "due": "周五"}],
                "risks": [],
            }
        },
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["summary"] == "人工修改后的摘要"
    assert body["summary_version"] >= 2
    assert body["summary_edited"] is True
    revs = client.get(f"/api/v1/recordings/{rid}/summary/revisions", headers=HEADERS).json()
    assert revs[0]["source"] == "user"
    assert revs[0]["summary"]["summary"] == "人工修改后的摘要"
    assert revs[-1]["source"] == "ai"


def test_partial_regenerate(client: TestClient, tmp_path: Path) -> None:
    rid = _done(client, tmp_path)
    before = client.get(f"/api/v1/recordings/{rid}", headers=HEADERS).json()
    r = client.post(
        f"/api/v1/recordings/{rid}/summary/regenerate",
        json={"section": "risks", "instruction": "更简洁"},
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["summary_version"] == before["summary_version"] + 1
    assert after["summary"]["risks"]
    revs = client.get(f"/api/v1/recordings/{rid}/summary/revisions", headers=HEADERS).json()
    assert revs[0]["source"] == "partial:risks"


def test_glossary_crud_and_ownership(client: TestClient) -> None:
    r = client.put("/api/v1/glossary", json={"term": "TRI", "note": "产线"}, headers=HEADERS)
    assert r.status_code == 200
    rows = client.get("/api/v1/glossary", headers=HEADERS).json()
    assert {"term": "TRI", "note": "产线"} in rows
    other = client.get("/api/v1/glossary", headers={"X-Employee-Open-Id": "u_glossary_other"}).json()
    assert all(x["term"] != "TRI" for x in other)
    assert client.delete("/api/v1/glossary/TRI", headers=HEADERS).status_code == 200
    assert "TRI" not in [x["term"] for x in client.get("/api/v1/glossary", headers=HEADERS).json()]
