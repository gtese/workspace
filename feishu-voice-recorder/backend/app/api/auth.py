import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from .. import sessions
from ..config import get_settings
from ..db import SessionLocal
from ..feishu.auth import FeishuAuth
from ..models import Employee
from ..schemas import FeishuLoginIn, FeishuLoginOut
from ..user_tokens import put as put_user_token
from .deps import current_open_id, mock_exposed

router = APIRouter(prefix="/api/v1", tags=["auth"])


def _upsert_employee(open_id: str, name: str = "", email: str = "") -> None:
    db = SessionLocal()
    try:
        emp = db.get(Employee, open_id)
        if emp is None:
            emp = Employee(open_id=open_id)
            db.add(emp)
        if name:
            emp.name = name
        if email:
            emp.email = email
        db.commit()
    finally:
        db.close()


@router.get("/feishu/app-id")
def feishu_app_id() -> dict:
    """前端免登需要 App ID；未配置真实应用时返回空，前端走 open_id 模拟。"""
    s = get_settings()
    if s.feishu_mode == "real" and s.feishu_app_id:
        return {"app_id": s.feishu_app_id, "mode": "real"}
    return {"app_id": "", "mode": s.feishu_mode}


@router.post("/auth/feishu-login", response_model=FeishuLoginOut)
def feishu_login(
    body: FeishuLoginIn, request: Request, response: Response
) -> FeishuLoginOut:
    s = get_settings()
    if mock_exposed(s):
        raise HTTPException(status_code=503, detail="服务配置不安全：mock 模式禁止在非本地地址使用")
    if s.feishu_mode != "real":
        _upsert_employee("demo", "演示员工")
        db = SessionLocal()
        try:
            raw = sessions.create_session(
                db, "demo", s.session_ttl_seconds,
                ip=(request.client.host if request.client else ""),
                ua=request.headers.get("user-agent", ""),
            )
        finally:
            db.close()
        sessions.set_cookie(response, raw, s.session_ttl_seconds, secure=False)
        return FeishuLoginOut(open_id="demo", name="演示员工", mock=True)
    if not (s.feishu_app_id and s.feishu_app_secret):
        raise HTTPException(status_code=503, detail="飞书应用未配置")
    try:
        info = FeishuAuth().login_with_code(body.code)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=401, detail=f"飞书登录失败: {exc}") from exc
    _upsert_employee(info["open_id"], info.get("name", ""), info.get("email", ""))
    put_user_token(info["open_id"], info.get("user_access_token", ""))
    from ..feishu.folder_sync import sync_folder_from_user

    threading.Thread(
        target=sync_folder_from_user, args=(info["open_id"],), daemon=True
    ).start()
    db = SessionLocal()
    try:
        raw = sessions.create_session(
            db, info["open_id"], s.session_ttl_seconds,
            ip=(request.client.host if request.client else ""),
            ua=request.headers.get("user-agent", ""),
        )
    finally:
        db.close()
    sessions.set_cookie(
        response, raw, s.session_ttl_seconds, secure=s.public_base_url.startswith("https://")
    )
    return FeishuLoginOut(
        open_id=info["open_id"],
        name=info.get("name", ""),
        mock=False,
    )


@router.post("/auth/logout")
def logout(
    request: Request,
    response: Response,
    open_id: str = Depends(current_open_id),
) -> dict:
    """退出登录：吊销该用户全部会话并清除 Cookie。"""
    db = SessionLocal()
    try:
        sessions.revoke_all_sessions(db, open_id)
    finally:
        db.close()
    sessions.clear_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(open_id: str = Depends(current_open_id)) -> dict:
    db = SessionLocal()
    try:
        emp = db.get(Employee, open_id)
        s = get_settings()
        admins = {x.strip() for x in s.admin_open_ids.split(",") if x.strip()}
        return {
            "open_id": open_id,
            "name": emp.name if emp else "",
            "email": emp.email if emp else "",
            "is_admin": open_id in admins,
        }
    finally:
        db.close()
