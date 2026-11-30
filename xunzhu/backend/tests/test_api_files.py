"""文件出口签名与对象归属测试（教材文件）。"""
from __future__ import annotations

from app.models import Textbook
from app.security import sign_file, signed_file_url
from app.storage import get_storage


def _expired_url(key: str, user_id: int) -> str:
    exp, sig = sign_file(key, user_id, ttl_seconds=-5).split(".", 1)
    return f"/api/files/{key}?uid={user_id}&exp={exp}&sig={sig}"


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _seed_textbook(db, admin) -> Textbook:
    sha = "a" * 64
    key = f"textbooks/{sha[:2]}/{sha}.pdf"
    get_storage().save_bytes(key, b"%PDF-1.7\n%%EOF\n")
    textbook = Textbook(
        subject="math",
        grade="高一",
        edition="人教版",
        title="数学必修一",
        file_key=key,
        file_sha256=sha,
        file_size=13,
        status="ready",
        created_by=admin.id,
    )
    db.add(textbook)
    db.commit()
    db.refresh(textbook)
    return textbook


def test_textbook_files_are_admin_only(client, admin, student, db):
    textbook = _seed_textbook(db, admin)
    admin_headers = _headers(client, admin)
    student_headers = _headers(client, student)

    admin_url = signed_file_url(textbook.file_key, admin.id)
    resp = client.get(admin_url, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.headers["content-disposition"].startswith("inline")

    download = client.get(admin_url + "&download=1", headers=admin_headers)
    assert download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment")

    student_url = signed_file_url(textbook.file_key, student.id)
    assert client.get(student_url, headers=student_headers).status_code == 403

    # 用管理员签名但学生请求：签名校验失败。
    assert client.get(admin_url, headers=student_headers).status_code == 403


def test_file_signature_rejects_tampered_and_expired(client, admin, db):
    textbook = _seed_textbook(db, admin)
    headers = _headers(client, admin)
    url = signed_file_url(textbook.file_key, admin.id)
    assert client.get(url + "x", headers=headers).status_code == 403
    # 签名 URL 可给 <img> 直接使用：不带 Bearer 也应可用
    assert client.get(url, headers={}).status_code == 200

    expired = _expired_url(textbook.file_key, admin.id)
    assert client.get(expired, headers=headers).status_code == 403

    missing = client.get(
        f"/api/files/{textbook.file_key}",
        headers=headers,
    )
    assert missing.status_code == 422

    ghost = signed_file_url("textbooks/ff/ff" + "f" * 60 + ".pdf", admin.id)
    assert client.get(ghost, headers=headers).status_code == 404


def test_signed_url_public_and_uid_tamper(client, admin, db):
    textbook = _seed_textbook(db, admin)
    url = signed_file_url(textbook.file_key, admin.id)
    # 无会话、仅凭 5 分钟签名即可取图（前端 <img> 场景）
    assert client.get(url).status_code == 200
    tampered = url.replace(f"uid={admin.id}", f"uid={admin.id + 1}")
    assert client.get(tampered).status_code == 403
