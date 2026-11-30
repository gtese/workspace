"""pytest 公共夹具：测试前注入环境变量，用临时 SQLite + 本地存储 + Mock 模型。"""
from __future__ import annotations

import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="xunzhu-test-")
os.environ.update(
    {
        "APP_ENV": "test",
        "DEBUG": "false",
        "AI_MOCK": "1",
        "DEV_AUTH": "1",
        "APP_SECRET_KEY": "test-secret-key-not-for-production",
        "DATABASE_URL": f"sqlite:///{_TMP}/test.db",
        "STORAGE_LOCAL_DIR": f"{_TMP}/files",
        "REDIS_URL": "",
        "DAILY_BUDGET_CNY": "50",
        "PER_USER_DAILY_EXPLAIN": "50",
        "RATE_LIMIT_PER_MINUTE": "1000",
        "DEV_ADMIN_OPEN_ID": "",
    }
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

# 确保所有模型完成注册
import app.models  # noqa: E402,F401
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import User  # noqa: E402


@pytest.fixture(autouse=True)
def clean_db():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def client():
    from app.main import app  # 延迟导入：路由层未就绪时不影响服务层单测

    with TestClient(app) as c:
        yield c


@pytest.fixture
def make_user(db):
    def _make(open_id="u-1", name="测试用户", role="student", grade="高一", edition="人教版", **kw):
        user = User(feishu_open_id=open_id, name=name, role=role, grade=grade, edition=edition, **kw)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    return _make


@pytest.fixture
def auth(client):
    def _auth(open_id: str) -> dict[str, str]:
        resp = client.post("/api/auth/dev", json={"open_id": open_id})
        assert resp.status_code == 200, resp.text
        return {"Authorization": f"Bearer {resp.json()['access_token']}"}

    return _auth


@pytest.fixture
def student(make_user):
    return make_user(open_id="dev-student", name="小明", role="student", grade="高一")


@pytest.fixture
def parent(make_user):
    return make_user(open_id="dev-parent", name="小明家长", role="parent", grade=None)


@pytest.fixture
def admin(make_user):
    return make_user(open_id="dev-admin", name="管理员", role="admin", grade=None)
