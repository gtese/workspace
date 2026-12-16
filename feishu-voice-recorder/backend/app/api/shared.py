from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Recording, ShareAccess, ShareRevocation
from ..security import verify_share
from .deps import current_open_id
from .serializers import to_out

router = APIRouter(prefix="/api/v1", tags=["shared"])


def _viewer_payload(rec: Recording, mode: str) -> dict:
    data = to_out(rec, include_detail=True).model_dump()
    data["share_policy"] = {
        "mode": mode,
        "allow_download": bool(rec.share_allow_download),
        "allow_copy": bool(rec.share_allow_copy),
        "sensitivity": rec.sensitivity or "normal",
    }
    if not rec.share_allow_download:
        data["audio_url"] = None
    if mode == "external":
        # 外部分享不带个人云文档链接（外部人员通常无权访问，也避免泄露文档 token）
        data["doc_url"] = None
    return data


def _log_access(db: Session, rec: Recording, request: Request, mode: str, open_id: str = "") -> None:
    db.add(
        ShareAccess(
            recording_id=rec.id,
            ip=(request.client.host if request.client else "")[:64],
            ua=request.headers.get("user-agent", "")[:300],
            mode=mode,
            open_id=open_id,
        )
    )
    db.commit()


@router.get("/shared/{recording_id}")
def shared_recording(
    recording_id: str, exp: str, sig: str, request: Request, db: Session = Depends(get_db)
) -> dict:
    """外部分享只读接口：必须同时满足有效签名 + 已开启 external + 未过期 + 未撤销。"""
    if not verify_share(recording_id, exp, sig):
        raise HTTPException(status_code=403, detail="分享链接无效或已过期")
    rec = db.get(Recording, recording_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="纪要不存在")
    if db.get(ShareRevocation, recording_id) is not None:
        raise HTTPException(status_code=403, detail="分享已撤销")
    if rec.share_mode != "external":
        raise HTTPException(status_code=403, detail="该录音未开启外部分享（旧链接已失效）")
    if rec.sensitivity == "confidential":
        raise HTTPException(status_code=403, detail="机密纪要仅本人可见")
    now = datetime.now(UTC).replace(tzinfo=None)
    if rec.share_expires_at is None or rec.share_expires_at < now:
        raise HTTPException(status_code=403, detail="外部分享已过期")
    _log_access(db, rec, request, "external")
    return _viewer_payload(rec, "external")


@router.get("/org/recordings/{recording_id}")
def org_recording(
    recording_id: str,
    request: Request,
    open_id: str = Depends(current_open_id),
    db: Session = Depends(get_db),
) -> dict:
    """组织内登录可见：任何已登录员工可只读查看设置为 org 的纪要（机密除外）。"""
    rec = db.get(Recording, recording_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="纪要不存在")
    if rec.share_mode != "org":
        raise HTTPException(status_code=403, detail="该纪要未设置为组织内可见")
    if db.get(ShareRevocation, recording_id) is not None:
        raise HTTPException(status_code=403, detail="分享已撤销")
    if rec.sensitivity == "confidential":
        raise HTTPException(status_code=403, detail="机密纪要仅本人可见")
    _log_access(db, rec, request, "org", open_id)
    return _viewer_payload(rec, "org")
