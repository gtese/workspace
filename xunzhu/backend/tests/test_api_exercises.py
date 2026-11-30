"""作业上传/OCR/确认/讲解 SSE、讲解详情、TTS 与文件签名测试。"""
from __future__ import annotations

import io
import json

import pytest
from PIL import Image

import app.routers.attempts as attempts_module
import app.routers.exercises as exercises_module
from app.models import Attempt, ParentStudent
from app.security import sign_file, signed_file_url
from app.storage import get_storage


def _png(size=(60, 40), color=(200, 10, 10)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="PNG")
    return buffer.getvalue()


def _expired_url(key: str, user_id: int) -> str:
    exp, sig = sign_file(key, user_id, ttl_seconds=-5).split(".", 1)
    return f"/api/files/{key}?uid={user_id}&exp={exp}&sig={sig}"


def _headers(client, user) -> dict[str, str]:
    token = client.post("/api/auth/dev", json={"open_id": user.feishu_open_id}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _create(client, headers, image: bytes | None = None) -> dict:
    resp = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("homework.png", image or _png(), "image/png"))],
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.splitlines()
        assert lines[0].startswith("event: ")
        event = lines[0][len("event: ") :]
        data = json.loads(lines[1][len("data: ") :])
        events.append((event, data))
    return events


@pytest.fixture
def ocr_stub(monkeypatch):
    calls: list[list[str]] = []

    def fake_recognize(db, exercise, image_paths):
        calls.append(list(image_paths))
        return {
            "ocr_text": "1. 已知 m=2kg",
            "questions": [
                {"no": 1, "stem": "已知 m=2kg", "student_answer": "3", "bbox": None, "confidence": 0.9}
            ],
        }

    monkeypatch.setattr(exercises_module, "recognize_exercise", fake_recognize)
    return calls


@pytest.fixture
def tutor_stub(monkeypatch):
    def fake_analyze(db, exercise):
        db.add(
            Attempt(
                exercise_id=exercise.id,
                user_id=exercise.user_id,
                q_no=1,
                stem="已知 m=2kg",
                student_ans="3",
                correct_ans="3",
                is_correct=True,
                analysis_md="讲解内容",
                status="done",
            )
        )
        db.commit()
        yield {"event": "stage", "data": {"stage": "ocr", "message": "识别题目"}}
        yield {"event": "stage", "data": {"stage": "retrieval", "message": "检索教材"}}
        yield {"event": "stage", "data": {"stage": "generating", "message": "生成讲解"}}
        yield {"event": "done", "data": {"attempts": []}}

    monkeypatch.setattr(exercises_module, "analyze_exercise", fake_analyze)


def test_upload_reencodes_and_is_idempotent(client, student):
    headers = _headers(client, student)
    image = _png()
    first = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("a.png", image, "image/png"))],
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["status"] == "uploaded"
    assert len(body["image_keys"]) == 1
    assert body["image_keys"][0].endswith(".jpg")

    second = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("b.png", image, "image/png"))],
    )
    assert second.status_code == 200
    assert second.json()["id"] == body["id"]


def test_upload_limits_images_count_size_and_format(client, student):
    headers = _headers(client, student)
    image = _png()
    too_many = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", (f"a{i}.png", image, "image/png")) for i in range(10)],
    )
    assert too_many.status_code == 400
    assert too_many.json()["code"] == "bad_file"

    oversized = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("a.png", b"0" * (8 * 1024 * 1024 + 1), "image/png"))],
    )
    assert oversized.status_code == 400
    assert oversized.json()["code"] == "file_too_large"

    unsupported = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("a.txt", b"hello", "text/plain"))],
    )
    assert unsupported.status_code == 415

    buffer = io.BytesIO()
    Image.new("1", (7000, 6000), 1).save(buffer, format="PNG")
    bomb = buffer.getvalue()
    too_many_pixels = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("big.png", bomb, "image/png"))],
    )
    assert too_many_pixels.status_code == 400


def test_only_student_can_upload(client, parent, admin):
    for user in (parent, admin):
        headers = _headers(client, user)
        resp = client.post(
            "/api/exercises",
            headers=headers,
            files=[("files", ("a.png", _png(), "image/png"))],
        )
        assert resp.status_code == 403


def test_ocr_confirm_state_machine(client, student, ocr_stub):
    headers = _headers(client, student)
    exercise = _create(client, headers)

    ocr = client.post(f"/api/exercises/{exercise['id']}/ocr", headers=headers)
    assert ocr.status_code == 200, ocr.text
    assert ocr.json()["ocr_text"] == "1. 已知 m=2kg"
    assert len(ocr.json()["questions"]) == 1
    assert len(ocr_stub) == 1

    confirm = client.post(
        f"/api/exercises/{exercise['id']}/confirm",
        headers=headers,
        json={"questions": [{"no": 1, "stem": "已知 m=2kg", "student_answer": "3"}]},
    )
    assert confirm.status_code == 200, confirm.text
    assert confirm.json()["status"] == "confirmed"
    assert confirm.json()["ocr_confirmed"] is True

    # 已确认不能再 OCR，也不能重复确认。
    assert client.post(f"/api/exercises/{exercise['id']}/ocr", headers=headers).status_code == 409
    assert (
        client.post(
            f"/api/exercises/{exercise['id']}/confirm",
            headers=headers,
            json={"questions": [{"no": 1, "stem": "x"}]},
        ).status_code
        == 409
    )


def test_analyze_requires_confirmed_and_streams_done(client, student, tutor_stub):
    headers = _headers(client, student)
    exercise = _create(client, headers)
    blocked = client.post(f"/api/exercises/{exercise['id']}/analyze", headers=headers)
    assert blocked.status_code == 409

    client.post(
        f"/api/exercises/{exercise['id']}/confirm",
        headers=headers,
        json={"questions": [{"no": 1, "stem": "已知 m=2kg", "student_answer": "3"}]},
    )
    resp = client.post(f"/api/exercises/{exercise['id']}/analyze", headers=headers)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse(resp.text)
    assert [event for event, _ in events] == ["stage", "stage", "stage", "done"]
    done = events[-1][1]
    assert len(done["attempts"]) == 1
    assert done["attempts"][0]["q_no"] == 1
    assert done["attempts"][0]["analysis_md"] == "讲解内容"

    detail = client.get(f"/api/exercises/{exercise['id']}", headers=headers).json()
    assert detail["status"] == "done"
    assert len(detail["attempts"]) == 1


def test_analyze_stream_error_marks_failed(client, student, monkeypatch):
    headers = _headers(client, student)
    exercise = _create(client, headers)
    client.post(
        f"/api/exercises/{exercise['id']}/confirm",
        headers=headers,
        json={"questions": [{"no": 1, "stem": "题"}]},
    )

    def boom(db, exercise):
        yield {"event": "stage", "data": {"stage": "ocr"}}
        raise RuntimeError("model exploded")

    monkeypatch.setattr(exercises_module, "analyze_exercise", boom)
    resp = client.post(f"/api/exercises/{exercise['id']}/analyze", headers=headers)
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert events[0][0] == "stage"
    assert events[-1][0] == "error"
    assert "model exploded" not in resp.text
    detail = client.get(f"/api/exercises/{exercise['id']}", headers=headers).json()
    assert detail["status"] == "failed"


def test_exercise_visibility_and_signed_image_access(client, student, parent, admin, db, make_user):
    db.add(ParentStudent(parent_id=parent.id, student_id=student.id, is_primary=True))
    db.commit()
    headers = _headers(client, student)
    exercise = _create(client, headers)
    detail = client.get(f"/api/exercises/{exercise['id']}", headers=headers).json()
    url = detail["image_urls"][0]

    # 前端 <img> 无法带 Authorization：签名 URL 自带 uid，免登录即可取图。
    assert client.get(url).status_code == 200
    owner = client.get(url, headers=headers)
    assert owner.status_code == 200
    assert owner.headers["x-content-type-options"] == "nosniff"
    assert owner.headers["content-disposition"].startswith("inline")

    download = client.get(url + "&download=1", headers=headers)
    assert download.status_code == 200
    assert download.headers["content-disposition"].startswith("attachment")

    parent_headers = _headers(client, parent)
    parent_url = signed_file_url(detail["image_keys"][0], parent.id)
    assert client.get(parent_url).status_code == 200
    assert client.get(parent_url, headers=parent_headers).status_code == 200

    admin_headers = _headers(client, admin)
    admin_url = signed_file_url(detail["image_keys"][0], admin.id)
    assert client.get(admin_url).status_code == 200
    assert client.get(admin_url, headers=admin_headers).status_code == 200

    other = make_user(open_id="dev-other", name="另一个学生", grade="高一")
    other_headers = _headers(client, other)
    other_url = signed_file_url(detail["image_keys"][0], other.id)
    assert client.get(other_url).status_code == 404
    assert client.get(other_url, headers=other_headers).status_code == 404
    assert client.get(f"/api/exercises/{exercise['id']}", headers=other_headers).status_code == 404

    assert client.get(f"/api/exercises/{exercise['id']}", headers=parent_headers).status_code == 200
    assert client.get(f"/api/exercises/{exercise['id']}", headers=admin_headers).status_code == 200

    assert client.get(url + "x", headers=headers).status_code == 403
    tampered_uid = url.replace(f"uid={student.id}", f"uid={parent.id}")
    assert client.get(tampered_uid).status_code == 403
    expired = _expired_url(detail["image_keys"][0], student.id)
    assert client.get(expired).status_code == 403
    assert client.get(expired, headers=headers).status_code == 403


def test_attempt_visibility_and_tts(client, student, parent, admin, db, make_user, monkeypatch):
    db.add(ParentStudent(parent_id=parent.id, student_id=student.id, is_primary=True))
    headers = _headers(client, student)
    exercise = _create(client, headers)
    attempt = Attempt(
        exercise_id=exercise["id"],
        user_id=student.id,
        q_no=1,
        stem="题",
        analysis_md="讲解 $F=ma$",
        status="done",
    )
    db.add(attempt)
    db.commit()
    db.refresh(attempt)

    got = client.get(f"/api/attempts/{attempt.id}", headers=headers)
    assert got.status_code == 200
    assert got.json()["audio_url"] is None

    parent_headers = _headers(client, parent)
    admin_headers = _headers(client, admin)
    assert client.get(f"/api/attempts/{attempt.id}", headers=parent_headers).status_code == 200
    assert client.get(f"/api/attempts/{attempt.id}", headers=admin_headers).status_code == 200

    other = make_user(open_id="dev-other2", name="别人", grade="高一")
    other_headers = _headers(client, other)
    assert client.get(f"/api/attempts/{attempt.id}", headers=other_headers).status_code == 404
    assert client.post(f"/api/attempts/{attempt.id}/tts", headers=other_headers).status_code == 404

    monkeypatch.setattr(attempts_module, "spoken_text", lambda markdown: "F 等于 m 乘以 a")
    monkeypatch.setattr(attempts_module, "synthesize_tts", lambda db, attempt, uid: None)
    tts = client.post(f"/api/attempts/{attempt.id}/tts", headers=headers)
    assert tts.status_code == 200, tts.text
    assert tts.json() == {"audio_url": None, "text": "F 等于 m 乘以 a"}
    assert client.post(f"/api/attempts/{attempt.id}/tts", headers=parent_headers).status_code == 200
    assert client.post(f"/api/attempts/{attempt.id}/tts", headers=admin_headers).status_code == 200


def test_tts_audio_signed_url_is_scoped_to_attempt_owner(client, student, parent, db, make_user, monkeypatch):
    headers = _headers(client, student)
    exercise = _create(client, headers)
    attempt = Attempt(exercise_id=exercise["id"], user_id=student.id, q_no=1, status="done")
    db.add(attempt)
    db.commit()
    db.refresh(attempt)
    key = f"tts/{student.id}/{attempt.id}.mp3"
    get_storage().save_bytes(key, b"ID3fakeaudio")

    monkeypatch.setattr(attempts_module, "spoken_text", lambda markdown: "朗读")
    monkeypatch.setattr(attempts_module, "synthesize_tts", lambda db, attempt, uid: key)
    resp = client.post(f"/api/attempts/{attempt.id}/tts", headers=headers)
    assert resp.status_code == 200
    audio_url = resp.json()["audio_url"]
    assert audio_url and audio_url.startswith("/api/files/")
    assert client.get(audio_url, headers=headers).status_code == 200
    assert client.get(audio_url).status_code == 200

    detail = client.get(f"/api/attempts/{attempt.id}", headers=headers).json()
    assert detail["audio_key"] == key
    assert detail["audio_url"]

    other = make_user(open_id="dev-other3", name="别人", grade="高一")
    other_headers = _headers(client, other)
    foreign_url = signed_file_url(key, other.id)
    assert client.get(foreign_url).status_code == 404
    assert client.get(foreign_url, headers=other_headers).status_code == 404


def test_exercise_list_pagination_cap(client, student):
    headers = _headers(client, student)
    assert client.get("/api/exercises", headers=headers, params={"limit": 101}).status_code == 422
    assert client.get("/api/exercises", headers=headers, params={"offset": -1}).status_code == 422
    assert client.get("/api/exercises", headers=headers).json() == []


def test_upload_downscales_long_side_and_strips_exif(client, student):
    headers = _headers(client, student)
    big = _png(size=(3000, 1000))
    resp = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("big.png", big, "image/png"))],
    )
    assert resp.status_code == 201, resp.text
    key = resp.json()["image_keys"][0]
    with get_storage().open(key) as fh:
        stored = Image.open(io.BytesIO(fh.read()))
        assert max(stored.size) == 2000
        assert not stored.getexif()


def test_upload_accepts_heic(client, student):
    pillow_heif = pytest.importorskip("pillow_heif")
    pillow_heif.register_heif_opener()
    buffer = io.BytesIO()
    Image.new("RGB", (80, 60), (0, 120, 0)).save(buffer, format="HEIF")
    headers = _headers(client, student)
    resp = client.post(
        "/api/exercises",
        headers=headers,
        files=[("files", ("photo.heic", buffer.getvalue(), "image/heic"))],
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["image_keys"][0].endswith(".jpg")
