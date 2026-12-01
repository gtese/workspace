"""教材分片上传、complete 幂等、解析重跑与软删测试。"""
from __future__ import annotations

import hashlib

import pytest

import app.routers.textbooks as textbooks_module
from app.models import AuditLog, Textbook, TextbookPage

PDF = b"%PDF-1.7\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _admin_headers(client, admin) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": admin.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _student_headers(client, student) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": student.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def parse_calls(monkeypatch):
    calls: list[int] = []

    def fake_enqueue(textbook_id: int) -> str:
        calls.append(textbook_id)
        return "inline"

    monkeypatch.setattr(textbooks_module, "enqueue_parse", fake_enqueue)
    return calls


def _init(client, headers, data: bytes, **overrides) -> dict:
    payload = {
        "filename": "book.pdf",
        "size": len(data),
        "sha256": _sha(data),
        "subject": "math",
        "grade": "高一",
        "edition": "人教版",
        "volume": "上册",
        "title": "数学必修一",
    }
    payload.update(overrides)
    resp = client.post("/api/textbooks/upload/init", headers=headers, json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()


def _upload(client, headers, data: bytes) -> tuple[str, dict]:
    init = _init(client, headers, data)
    put = client.put(
        f"/api/textbooks/upload/{init['upload_id']}/1",
        headers=headers,
        content=data,
    )
    assert put.status_code == 200, put.text
    resp = client.post(
        f"/api/textbooks/upload/{init['upload_id']}/complete",
        headers=headers,
        json={"parts": init["parts"], "sha256": _sha(data)},
    )
    return init["upload_id"], resp


def test_upload_init_part_complete_flow(client, admin, student, db, parse_calls):
    headers = _admin_headers(client, admin)
    init = _init(client, headers, PDF)
    assert init["parts"] == 1
    assert init["part_size"] == 8 * 1024 * 1024

    put = client.put(
        f"/api/textbooks/upload/{init['upload_id']}/1", headers=headers, content=PDF
    )
    assert put.status_code == 200
    assert put.json() == {"part": 1, "size": len(PDF)}

    done = client.post(
        f"/api/textbooks/upload/{init['upload_id']}/complete",
        headers=headers,
        json={"parts": 1, "sha256": _sha(PDF)},
    )
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["job_id"]
    textbook = body["textbook"]
    assert textbook["status"] == "pending"
    assert textbook["file_size"] == len(PDF)
    assert parse_calls == [textbook["id"]]

    job = client.get(f"/api/jobs/{body['job_id']}", headers=headers)
    assert job.status_code == 200
    assert job.json()["kind"] == "parse"

    detail = client.get(f"/api/textbooks/{textbook['id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["pages_total"] == 0
    assert detail.json()["chunks"] == 0
    assert db.query(Textbook).filter(Textbook.id == textbook["id"]).one().file_size == len(PDF)

    # 学生同年级可以在列表中看到，但不能执行管理操作。
    student_headers = _student_headers(client, student)
    listed = client.get("/api/textbooks", headers=student_headers).json()
    assert [item["id"] for item in listed] == [textbook["id"]]
    assert client.post("/api/textbooks/upload/init", headers=student_headers, json={}).status_code == 403
    assert client.delete(f"/api/textbooks/{textbook['id']}", headers=student_headers).status_code == 403


def test_upload_init_rejects_bad_size_and_sha(client, admin):
    headers = _admin_headers(client, admin)
    bad_sha = client.post(
        "/api/textbooks/upload/init",
        headers=headers,
        json={
            "filename": "a.pdf",
            "size": 10,
            "sha256": "z" * 64,
            "subject": "math",
            "grade": "高一",
            "title": "x",
        },
    )
    assert bad_sha.status_code == 400
    assert bad_sha.json()["code"] == "bad_file"

    too_large = client.post(
        "/api/textbooks/upload/init",
        headers=headers,
        json={
            "filename": "a.pdf",
            "size": 1024 * 1024 * 1024 + 1,
            "sha256": _sha(PDF),
            "subject": "math",
            "grade": "高一",
            "title": "x",
        },
    )
    assert too_large.status_code == 400
    assert too_large.json()["code"] == "file_too_large"


def test_upload_part_validates_index_and_size(client, admin):
    headers = _admin_headers(client, admin)
    init = _init(client, headers, PDF)
    upload_id = init["upload_id"]
    assert client.put(f"/api/textbooks/upload/{upload_id}/0", headers=headers, content=PDF).status_code == 400
    assert client.put(f"/api/textbooks/upload/{upload_id}/2", headers=headers, content=PDF).status_code == 400
    assert (
        client.put(f"/api/textbooks/upload/{upload_id}/1", headers=headers, content=PDF + b"x")
    ).status_code == 400
    completed = client.post(
        f"/api/textbooks/upload/{upload_id}/complete", headers=headers, json={"parts": 1}
    )
    assert completed.status_code == 400


def test_upload_complete_rejects_non_pdf(client, admin, parse_calls):
    headers = _admin_headers(client, admin)
    not_pdf = b"not a pdf at all"
    upload_id, resp = _upload(client, headers, not_pdf)
    assert resp.status_code == 415
    assert resp.json()["code"] == "bad_file"
    assert parse_calls == []


def test_upload_complete_rejects_sha_mismatch(client, admin, db, parse_calls):
    headers = _admin_headers(client, admin)
    init = _init(client, headers, PDF)
    upload_id = init["upload_id"]
    tampered = PDF.replace(b"%PDF-1.7", b"%PDF-1.8")
    assert len(tampered) == len(PDF)
    put = client.put(f"/api/textbooks/upload/{upload_id}/1", headers=headers, content=tampered)
    assert put.status_code == 200
    resp = client.post(f"/api/textbooks/upload/{upload_id}/complete", headers=headers, json={"parts": 1})
    assert resp.status_code == 400
    assert resp.json()["code"] == "bad_file"
    assert db.query(Textbook).count() == 0
    assert parse_calls == []


def test_upload_complete_rejects_parts_count_and_body_sha(client, admin, parse_calls):
    headers = _admin_headers(client, admin)
    init = _init(client, headers, PDF)
    upload_id = init["upload_id"]
    client.put(f"/api/textbooks/upload/{upload_id}/1", headers=headers, content=PDF)
    wrong_parts = client.post(
        f"/api/textbooks/upload/{upload_id}/complete", headers=headers, json={"parts": 2}
    )
    assert wrong_parts.status_code == 400
    assert (
        client.post(
            f"/api/textbooks/upload/{upload_id}/complete",
            headers=headers,
            json={"parts": 1, "sha256": "a" * 64},
        ).status_code
        == 400
    )


def test_upload_complete_is_idempotent_by_sha(client, admin, db, parse_calls):
    headers = _admin_headers(client, admin)
    upload_id, first = _upload(client, headers, PDF)
    assert first.status_code == 200
    textbook_id = first.json()["textbook"]["id"]

    again = client.post(
        f"/api/textbooks/upload/{upload_id}/complete",
        headers=headers,
        json={"parts": 1, "sha256": _sha(PDF)},
    )
    assert again.status_code == 200
    assert again.json()["textbook"]["id"] == textbook_id
    assert again.json()["job_id"] == first.json()["job_id"]
    assert db.query(Textbook).filter(Textbook.file_sha256 == _sha(PDF)).count() == 1

    # 换一个 upload_id 上传同一份文件，同样应命中幂等分支。
    upload_id2, third = _upload(client, headers, PDF)
    assert third.status_code == 200
    assert third.json()["textbook"]["id"] == textbook_id
    assert upload_id2 != upload_id


def test_parse_rerun_page_retry_and_soft_delete(client, admin, student, db, parse_calls):
    headers = _admin_headers(client, admin)
    _upload_id, done = _upload(client, headers, PDF)
    textbook_id = done.json()["textbook"]["id"]

    page = TextbookPage(textbook_id=textbook_id, page_no=1, status="failed", error="boom")
    db.add(page)
    db.commit()

    rerun = client.post(f"/api/textbooks/{textbook_id}/parse", headers=headers)
    assert rerun.status_code == 200
    assert rerun.json()["job_id"]

    retry = client.post(f"/api/textbooks/{textbook_id}/pages/1/retry", headers=headers)
    assert retry.status_code == 200
    db.expire_all()
    assert db.get(TextbookPage, page.id).status == "pending"

    assert client.post(f"/api/textbooks/{textbook_id}/pages/99/retry", headers=headers).status_code == 404
    assert len(parse_calls) == 3

    deleted = client.delete(f"/api/textbooks/{textbook_id}", headers=headers)
    assert deleted.status_code == 204
    db.expire_all()
    stored = db.get(Textbook, textbook_id)
    assert stored.is_active is False
    assert stored.status == "deleted"
    assert (
        db.query(AuditLog)
        .filter(AuditLog.action == "textbook.delete", AuditLog.target == str(textbook_id))
        .count()
        == 1
    )

    student_headers = _student_headers(client, student)
    assert client.get(f"/api/textbooks/{textbook_id}", headers=student_headers).status_code == 404
    visible = client.get("/api/textbooks", headers=student_headers).json()
    assert all(item["id"] != textbook_id for item in visible)
    admin_list = client.get("/api/textbooks", headers=headers, params={"include_inactive": True}).json()
    assert any(item["id"] == textbook_id for item in admin_list)


def test_textbook_list_pagination_cap(client, admin):
    headers = _admin_headers(client, admin)
    assert client.get("/api/textbooks", headers=headers, params={"limit": 101}).status_code == 422
    assert client.get("/api/textbooks", headers=headers, params={"offset": -1}).status_code == 422


def test_upload_init_accepts_1gb(client, admin):
    headers = _admin_headers(client, admin)
    size = 1000 * 1024 * 1024
    resp = client.post(
        "/api/textbooks/upload/init",
        headers=headers,
        json={
            "filename": "big.pdf",
            "size": size,
            "sha256": "b" * 64,
            "subject": "数学",
            "grade": "8年级",
            "title": "1GB 教材",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["part_size"] == 8 * 1024 * 1024
    assert body["parts"] == -(-size // (8 * 1024 * 1024))
