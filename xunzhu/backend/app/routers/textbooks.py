"""教材分片上传、解析任务与教材查询。"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import desc
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import get_db
from app.deps import client_ip, get_current_user, require_roles
from app.errors import AppError, bad_request, not_found
from app.models import Job, ParentStudent, Textbook, TextbookPage, User
from app.routers._common import textbook_detail
from app.schemas import TextbookDetail, TextbookOut, UploadCompleteIn, UploadInitIn, UploadInitOut
from app.services import audit
from app.storage import get_storage
from app.workers.runner import enqueue_parse

router = APIRouter(prefix="/api/textbooks", tags=["textbooks"])
logger = logging.getLogger(__name__)

PART_SIZE = 8 * 1024 * 1024
_SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _upload_meta_key(upload_id: str) -> str:
    return f"uploads/{upload_id}/meta.json"


def _part_key(upload_id: str, part: int) -> str:
    return f"uploads/{upload_id}/part-{part:05d}"


def _load_meta(upload_id: str) -> dict:
    storage = get_storage()
    key = _upload_meta_key(upload_id)
    if not storage.exists(key):
        raise not_found("上传任务不存在或已失效", "upload_not_found")
    try:
        meta = json.loads(storage.read_bytes(key).decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise not_found("上传任务已损坏", "upload_not_found") from exc
    if not isinstance(meta, dict) or not meta.get("sha256") or not meta.get("parts"):
        raise not_found("上传任务已损坏", "upload_not_found")
    return meta


def _expected_part_size(meta: dict, part: int) -> int:
    parts = int(meta["parts"])
    total = int(meta["size"])
    if part < parts:
        return PART_SIZE
    return total - PART_SIZE * (parts - 1)


def _get_textbook(db: Session, textbook_id: int) -> Textbook:
    textbook = db.get(Textbook, textbook_id)
    if textbook is None:
        raise not_found("教材不存在")
    return textbook


def _can_view_textbook(db: Session, current: User, textbook: Textbook) -> bool:
    if current.role == "admin":
        return True
    if not textbook.is_active:
        return False
    if current.role == "student":
        if not current.grade or textbook.grade != current.grade:
            return False
        return not current.edition or textbook.edition == current.edition
    if current.role == "parent":
        children = (
            db.query(User)
            .join(ParentStudent, ParentStudent.student_id == User.id)
            .filter(ParentStudent.parent_id == current.id)
            .all()
        )
        grades = {child.grade for child in children if child.grade}
        editions = {child.edition for child in children if child.edition}
        if textbook.grade not in grades:
            return False
        return not editions or textbook.edition in editions
    return False


def _latest_parse_job_id(db: Session, textbook_id: int) -> str | None:
    job = (
        db.query(Job)
        .filter(Job.kind == "parse", Job.ref_id == textbook_id)
        .order_by(Job.created_at.desc())
        .first()
    )
    return job.id if job else None


def _complete_payload(db: Session, textbook: Textbook, job_id: str | None) -> dict:
    return {
        "job_id": job_id,
        "textbook": textbook_detail(db, textbook).model_dump(mode="json"),
    }


def _start_parse(db: Session, textbook: Textbook) -> str:
    """投递解析任务；本地同步模式或队列不可用时也落一条 Job，保证 /jobs 可查。"""
    try:
        result = enqueue_parse(textbook.id)
    except Exception as exc:  # 服务层未实现、队列不可用等，都记录为失败任务
        logger.exception("教材解析任务投递失败 textbook=%s", textbook.id)
        job = Job(
            id=secrets.token_hex(16),
            kind="parse",
            ref_id=textbook.id,
            status="failed",
            progress=0,
            total=0,
            error=str(exc)[:500],
        )
        db.add(job)
        db.commit()
        return job.id

    if result == "inline":
        db.refresh(textbook)
        job = Job(
            id=secrets.token_hex(16),
            kind="parse",
            ref_id=textbook.id,
            status="done",
            progress=1,
            total=max(textbook.page_count or 0, 1),
            result={"mode": "inline"},
        )
    else:
        job = Job(
            id=str(result),
            kind="parse",
            ref_id=textbook.id,
            status="queued",
            progress=0,
            total=textbook.page_count or 0,
        )
    db.add(job)
    db.commit()
    return job.id


@router.post("/upload/init", response_model=UploadInitOut)
def upload_init(
    payload: UploadInitIn,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> UploadInitOut:
    if payload.size > settings.max_upload_mb * 1024 * 1024:
        raise AppError(400, f"文件不能超过 {settings.max_upload_mb}MB", "file_too_large")
    if not _SHA_RE.match(payload.sha256):
        raise bad_request("sha256 格式不合法", "bad_file")
    sha256 = payload.sha256.lower()
    upload_id = secrets.token_hex(16)
    meta = {
        "upload_id": upload_id,
        "filename": payload.filename,
        "size": payload.size,
        "sha256": sha256,
        "subject": payload.subject,
        "grade": payload.grade,
        "edition": payload.edition,
        "volume": payload.volume,
        "title": payload.title,
        "part_size": PART_SIZE,
        "parts": math.ceil(payload.size / PART_SIZE),
        "created_by": current.id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    get_storage().save_bytes(
        _upload_meta_key(upload_id), json.dumps(meta, ensure_ascii=False).encode("utf-8")
    )
    audit.record(
        db,
        current.id,
        "textbook.upload.init",
        target=upload_id,
        detail={"filename": payload.filename, "size": payload.size, "sha256": sha256},
        ip=client_ip(request),
    )
    db.commit()
    return UploadInitOut(upload_id=upload_id, part_size=PART_SIZE, parts=int(meta["parts"]))


@router.put("/upload/{upload_id}/{part}")
async def upload_part(
    upload_id: str,
    part: int,
    request: Request,
    current: User = Depends(require_roles("admin")),
) -> dict:
    meta = _load_meta(upload_id)
    parts = int(meta["parts"])
    if part < 1 or part > parts:
        raise bad_request("分片序号非法", "invalid_part")
    expected = _expected_part_size(meta, part)
    content_length = request.headers.get("content-length")
    if content_length and content_length.isdigit() and int(content_length) > expected:
        raise AppError(400, "分片大小不符合约定", "file_too_large")
    body = await request.body()
    if len(body) != expected:
        raise bad_request("分片大小不符合约定", "bad_file")
    get_storage().save_bytes(_part_key(upload_id, part), body)
    return {"part": part, "size": len(body)}


@router.post("/upload/{upload_id}/complete")
def upload_complete(
    upload_id: str,
    payload: UploadCompleteIn,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    meta = _load_meta(upload_id)
    sha256 = str(meta["sha256"]).lower()
    parts = int(meta["parts"])
    if payload.parts != parts:
        raise bad_request("分片数量不一致", "bad_file")
    if payload.sha256 and payload.sha256.lower() != sha256:
        raise bad_request("sha256 与上传初始化不一致", "bad_file")

    # 幂等：同 sha 已存在则直接返回已有教材与最近一次解析任务。
    existing = db.query(Textbook).filter(Textbook.file_sha256 == sha256).one_or_none()
    if existing is not None:
        return _complete_payload(db, existing, _latest_parse_job_id(db, existing.id))

    storage = get_storage()
    total = 0
    for part in range(1, parts + 1):
        key = _part_key(upload_id, part)
        if not storage.exists(key):
            raise bad_request("缺少上传分片，请重新上传", "bad_file")
        size = storage.size(key)
        if size != _expected_part_size(meta, part):
            raise bad_request("分片大小不一致", "bad_file")
        total += size
    if total != int(meta["size"]):
        raise bad_request("文件总大小不一致", "bad_file")

    with storage.open(_part_key(upload_id, 1)) as fh:
        head = fh.read(1024)
    if b"%PDF-" not in head:
        raise AppError(415, "不是有效的 PDF 文件", "bad_file")

    file_key = f"textbooks/{sha256[:2]}/{sha256}.pdf"
    output = storage.path(file_key)
    output.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with output.open("wb") as out:
        for part in range(1, parts + 1):
            with storage.open(_part_key(upload_id, part)) as fh:
                while True:
                    chunk = fh.read(1024 * 1024)
                    if not chunk:
                        break
                    digest.update(chunk)
                    out.write(chunk)
    if digest.hexdigest() != sha256:
        storage.delete(file_key)
        raise bad_request("sha256 校验失败", "bad_file")

    # 合并成功后清理分片，保留 meta 以支持重复 complete 的幂等分支。
    for part in range(1, parts + 1):
        storage.delete(_part_key(upload_id, part))

    textbook = Textbook(
        subject=str(meta["subject"]),
        grade=str(meta["grade"]),
        edition=str(meta.get("edition") or "人教版"),
        volume=meta.get("volume"),
        title=str(meta["title"]),
        file_key=file_key,
        file_sha256=sha256,
        file_size=int(meta["size"]),
        status="pending",
        created_by=current.id,
    )
    db.add(textbook)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        existing = db.query(Textbook).filter(Textbook.file_sha256 == sha256).one()
        return _complete_payload(db, existing, _latest_parse_job_id(db, existing.id))
    audit.record(
        db,
        current.id,
        "textbook.upload.complete",
        target=str(textbook.id),
        detail={"sha256": sha256, "size": textbook.file_size, "parts": parts},
        ip=client_ip(request),
    )
    db.commit()
    job_id = _start_parse(db, textbook)
    db.refresh(textbook)
    return _complete_payload(db, textbook, job_id)


@router.get("", response_model=list[TextbookOut])
def list_textbooks(
    subject: str | None = Query(default=None, max_length=16),
    grade: str | None = Query(default=None, max_length=32),
    edition: str | None = Query(default=None, max_length=32),
    include_inactive: bool = False,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Textbook]:
    query = db.query(Textbook)
    if not (current.role == "admin" and include_inactive):
        query = query.filter(Textbook.is_active.is_(True))
    if subject:
        query = query.filter(Textbook.subject == subject)
    if current.role == "admin":
        if grade:
            query = query.filter(Textbook.grade == grade)
        if edition:
            query = query.filter(Textbook.edition == edition)
    elif current.role == "student":
        if not current.grade:
            return []
        query = query.filter(Textbook.grade == current.grade)
        if current.edition:
            query = query.filter(Textbook.edition == current.edition)
    elif current.role == "parent":
        children = (
            db.query(User)
            .join(ParentStudent, ParentStudent.student_id == User.id)
            .filter(ParentStudent.parent_id == current.id)
            .all()
        )
        grades = {child.grade for child in children if child.grade}
        editions = {child.edition for child in children if child.edition}
        if not grades:
            return []
        query = query.filter(Textbook.grade.in_(grades))
        if editions:
            query = query.filter(Textbook.edition.in_(editions))
    else:
        return []
    return query.order_by(desc(Textbook.created_at), desc(Textbook.id)).offset(offset).limit(limit).all()


@router.get("/{textbook_id}", response_model=TextbookDetail)
def get_textbook(
    textbook_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TextbookDetail:
    textbook = _get_textbook(db, textbook_id)
    if not _can_view_textbook(db, current, textbook):
        raise not_found("教材不存在")
    return textbook_detail(db, textbook)


@router.post("/{textbook_id}/parse")
def rerun_parse(
    textbook_id: int,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    textbook = _get_textbook(db, textbook_id)
    if not textbook.is_active:
        raise not_found("教材不存在")
    textbook.status = "pending"
    audit.record(
        db,
        current.id,
        "textbook.parse",
        target=str(textbook.id),
        detail={"mode": "rerun"},
        ip=client_ip(request),
    )
    db.commit()
    job_id = _start_parse(db, textbook)
    return {"job_id": job_id, "textbook_id": textbook.id}


@router.post("/{textbook_id}/pages/{page_no}/retry")
def retry_page(
    textbook_id: int,
    page_no: int,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    textbook = _get_textbook(db, textbook_id)
    page = (
        db.query(TextbookPage)
        .filter(TextbookPage.textbook_id == textbook.id, TextbookPage.page_no == page_no)
        .one_or_none()
    )
    if page is None:
        raise not_found("页面不存在")
    page.status = "pending"
    page.error = None
    textbook.status = "pending"
    audit.record(
        db,
        current.id,
        "textbook.page.retry",
        target=f"{textbook.id}:{page_no}",
        detail={"page_no": page_no},
        ip=client_ip(request),
    )
    db.commit()
    job_id = _start_parse(db, textbook)
    return {"job_id": job_id, "textbook_id": textbook.id, "page_no": page_no}


@router.delete("/{textbook_id}", status_code=204)
def delete_textbook(
    textbook_id: int,
    request: Request,
    current: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> Response:
    textbook = _get_textbook(db, textbook_id)
    textbook.is_active = False
    textbook.status = "deleted"
    audit.record(
        db,
        current.id,
        "textbook.delete",
        target=str(textbook.id),
        detail={"title": textbook.title},
        ip=client_ip(request),
    )
    db.commit()
    return Response(status_code=204)
