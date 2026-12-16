import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import app  # noqa: E402
from app.security import share_signature, share_url, share_url_until, verify_share  # noqa: E402

from tests.test_audio import make_wav  # noqa: E402

HEADERS = {"X-Employee-Open-Id": "u_share"}


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _done_recording(client: TestClient, tmp_path: Path) -> str:
    rid = client.post("/api/v1/recordings", json={"title": "分享测试", "scene": "meeting"}, headers=HEADERS).json()["id"]
    wav = make_wav(tmp_path / "a.wav", 1.0)
    with wav.open("rb") as fh:
        client.post(
            f"/api/v1/recordings/{rid}/segments?idx=0",
            files={"file": ("a.wav", fh, "audio/wav")},
            headers=HEADERS,
        )
    client.post(f"/api/v1/recordings/{rid}/finish", headers=HEADERS)
    return rid


def _external_link(client: TestClient, rid: str, **kwargs) -> dict:
    body = {"mode": "external", "days": 7, **kwargs}
    r = client.post(f"/api/v1/recordings/{rid}/share", json=body, headers=HEADERS)
    assert r.status_code == 200, r.text
    return r.json()


def test_share_url_roundtrip() -> None:
    url = share_url("rec_abc")
    q = parse_qs(urlparse(url).query)
    assert url.startswith("http") and "/s/rec_abc" in url
    assert verify_share("rec_abc", q["exp"][0], q["sig"][0]) is True


def test_share_tampered_and_expired() -> None:
    exp = 1
    assert verify_share("rec_abc", exp, "bad") is False
    assert verify_share("rec_abc", exp, share_signature("rec_abc", exp)) is False  # 已过期


def test_default_share_is_org_login_only(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    body = client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS).json()
    assert body["mode"] == "org"
    assert f"/d/{rid}" in body["url"] and "sig=" not in body["url"]
    # 旧的匿名签名链接不再默认可用
    q = parse_qs(urlparse(share_url(rid)).query)
    r = client.get(f"/api/v1/shared/{rid}?exp={q['exp'][0]}&sig={q['sig'][0]}")
    assert r.status_code == 403
    # 组织内其他登录用户只读可见
    r = client.get(f"/api/v1/org/recordings/{rid}", headers={"X-Employee-Open-Id": "other"})
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "分享测试"
    # 访问审计记录 org 查看
    rows = client.get(f"/api/v1/recordings/{rid}/share/accesses", headers=HEADERS).json()
    assert rows and rows[0]["mode"] == "org" and rows[0]["open_id"] == "other"


def test_shared_external_link_and_policy(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    body = _external_link(client, rid, days=7, allow_download=False)
    assert body["mode"] == "external" and body["expires_at"]
    q = parse_qs(urlparse(body["url"]).query)
    r = client.get(f"/api/v1/shared/{rid}?exp={q['exp'][0]}&sig={q['sig'][0]}")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["title"] == "分享测试"
    assert data["summary"] and data["summary"]["summary"]
    # allow_download=false 时不返回音频直链
    assert data["audio_url"] is None
    assert data["share_policy"]["allow_download"] is False

    # 篡改签名 / 过期
    assert client.get(f"/api/v1/shared/{rid}?exp={q['exp'][0]}&sig=deadbeef").status_code == 403
    assert client.get(f"/api/v1/shared/{rid}?exp=1&sig=deadbeef").status_code == 403
    exp_far = 9999999999
    assert client.get(
        f"/api/v1/shared/rec_not_exist?exp={exp_far}&sig=" + share_signature("rec_not_exist", exp_far)
    ).status_code == 404


def test_external_days_validation_and_confidential(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    r = client.post(
        f"/api/v1/recordings/{rid}/share",
        json={"mode": "external", "days": 31},
        headers=HEADERS,
    )
    assert r.status_code == 400
    r = client.put(
        f"/api/v1/recordings/{rid}/policy",
        json={"sensitivity": "confidential"},
        headers=HEADERS,
    )
    assert r.status_code == 200 and r.json()["share_mode"] == "private"
    r = client.post(
        f"/api/v1/recordings/{rid}/share",
        json={"mode": "external", "days": 1},
        headers=HEADERS,
    )
    assert r.status_code == 400
    body = client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS).json()
    assert body["url"] == ""


def test_share_link_expired_rejected(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    body = _external_link(client, rid, days=1)
    from app.db import SessionLocal
    from app.models import Recording

    db = SessionLocal()
    try:
        rec = db.get(Recording, rid)
        rec.share_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=1)
        db.commit()
    finally:
        db.close()
    q = parse_qs(urlparse(body["url"]).query)
    r = client.get(f"/api/v1/shared/{rid}?exp={q['exp'][0]}&sig={q['sig'][0]}")
    assert r.status_code == 403


def test_org_endpoint_requires_login_in_real_mode(client: TestClient, tmp_path: Path, monkeypatch) -> None:
    rid = _done_recording(client, tmp_path)
    client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS)
    from app.api import deps
    from app.config import get_settings

    real = get_settings().model_copy(update={"feishu_mode": "real"})
    monkeypatch.setattr(deps, "get_settings", lambda: real)
    assert client.get(f"/api/v1/org/recordings/{rid}").status_code == 401


def test_send_endpoint_mock(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    r = client.post(f"/api/v1/recordings/{rid}/send", json={}, headers=HEADERS)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "sent"
    assert body["target"] == "u_share"


def test_send_requires_done(client: TestClient) -> None:
    rid = client.post("/api/v1/recordings", json={"title": "未完成", "scene": "memo"}, headers=HEADERS).json()["id"]
    r = client.post(f"/api/v1/recordings/{rid}/send", json={}, headers=HEADERS)
    assert r.status_code == 409


def test_get_share_link_owner_only(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    r = client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS)
    assert r.status_code == 200
    assert f"/d/{rid}" in r.json()["url"]

    r = client.get(f"/api/v1/recordings/{rid}/share", headers={"X-Employee-Open-Id": "other"})
    assert r.status_code == 404


def test_share_revoke_and_audit(client: TestClient, tmp_path: Path) -> None:
    from app.db import SessionLocal
    from app.models import ShareAccess

    rid = _done_recording(client, tmp_path)
    body = _external_link(client, rid)
    q = parse_qs(urlparse(body["url"]).query)
    url = f"/api/v1/shared/{rid}?exp={q['exp'][0]}&sig={q['sig'][0]}"
    assert client.get(url).status_code == 200

    r = client.post(f"/api/v1/recordings/{rid}/share/revoke", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["revoked"] is True
    assert client.get(url).status_code == 403

    r = client.delete(f"/api/v1/recordings/{rid}/share/revoke", headers=HEADERS)
    assert r.status_code == 200
    assert r.json()["revoked"] is False
    assert client.get(url).status_code == 200

    db = SessionLocal()
    try:
        rows = db.query(ShareAccess).filter(ShareAccess.recording_id == rid).all()
        assert len(rows) >= 2
        assert all(x.mode == "external" for x in rows)
    finally:
        db.close()


def test_share_get_reports_revoked(client: TestClient, tmp_path: Path) -> None:
    rid = _done_recording(client, tmp_path)
    _external_link(client, rid)
    body = client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS).json()
    assert body["revoked"] is False
    client.post(f"/api/v1/recordings/{rid}/share/revoke", headers=HEADERS)
    body = client.get(f"/api/v1/recordings/{rid}/share", headers=HEADERS).json()
    assert body["revoked"] is True
    # 旧外部链接签发后仍可用于测试签名逻辑
    exp = int(datetime.now(UTC).timestamp()) + 3600
    assert f"/s/{rid}" in share_url_until(rid, exp)
