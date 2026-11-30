"""作业上传、OCR、确认、AI 讲解（SSE）与详情。"""
from __future__ import annotations

import hashlib
import io
import logging

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import StreamingResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import SessionLocal, get_db
from app.deps import client_ip, ensure_access_to_student, get_current_user, require_roles
from app.errors import AppError, bad_request, conflict, not_found
from app.models import Attempt, Exercise, ParentStudent, User
from app.routers._common import exercise_detail, sse
from app.schemas import AttemptOut, ConfirmQuestionsIn, ExerciseDetail, ExerciseOut
from app.services import audit, usage
from app.services.ocr import recognize_exercise
from app.services.tutor import analyze_exercise
from app.storage import get_storage

try:  # HEIC 解码依赖可选包，缺失时给出明确的 415。
    from pillow_heif import register_heif_opener  # type: ignore

    register_heif_opener()
except Exception:  # pragma: no cover - 取决于部署环境
    pass

router = APIRouter(prefix="/api/exercises", tags=["exercises"])
logger = logging.getLogger(__name__)

_ALLOWED_FORMATS = {"JPEG", "MPO", "PNG", "WEBP", "HEIF", "HEIC"}

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _process_image(raw: bytes) -> bytes:
    """校验格式/像素并重编码为 JPEG（去 EXIF、纠正方向、限制长边）。"""
    if not raw:
        raise AppError(415, "空图片文件", "bad_file")
    try:
        with Image.open(io.BytesIO(raw)) as image:
            fmt = (image.format or "").upper()
            if fmt not in _ALLOWED_FORMATS:
                raise AppError(415, "仅支持 jpg/png/webp/heic 图片", "bad_file")
            if image.width * image.height > settings.image_max_pixels:
                raise AppError(400, "图片像素过大", "bad_file")
            image = ImageOps.exif_transpose(image)
            if image.mode != "RGB":
                image = image.convert("RGB")
            if max(image.size) > settings.image_max_side:
                image.thumbnail((settings.image_max_side, settings.image_max_side), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=85, optimize=True)
            return output.getvalue()
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise AppError(400, "图片像素过大", "bad_file") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise AppError(415, "无法识别的图片文件", "bad_file") from exc


def _own_exercise(db: Session, current: User, exercise_id: int) -> Exercise:
    exercise = db.get(Exercise, exercise_id)
    if exercise is None or exercise.user_id != current.id:
        raise not_found("作业不存在")
    return exercise


def _visible_exercise(db: Session, current: User, exercise_id: int) -> Exercise:
    exercise = db.get(Exercise, exercise_id)
    if exercise is None:
        raise not_found("作业不存在")
    ensure_access_to_student(db, current, exercise.user_id)
    return exercise


@router.post("", response_model=ExerciseOut, status_code=201)
async def create_exercise(
    request: Request,
    response: Response,
    files: list[UploadFile] = File(...),
    current: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> Exercise:
    if not files:
        raise bad_request("请至少上传一张图片", "bad_file")
    if len(files) > settings.max_images_per_exercise:
        raise bad_request(f"最多上传 {settings.max_images_per_exercise} 张图片", "bad_file")

    max_bytes = settings.max_image_mb * 1024 * 1024
    processed: list[tuple[bytes, str]] = []
    for upload in files:
        raw = await upload.read(max_bytes + 1)
        if len(raw) > max_bytes:
            raise AppError(400, f"单张图片不能超过 {settings.max_image_mb}MB", "file_too_large")
        jpeg = _process_image(raw)
        processed.append((jpeg, hashlib.sha256(jpeg).hexdigest()))

    aggregate = hashlib.sha256(
        "".join(sorted(digest for _jpeg, digest in processed)).encode("ascii")
    ).hexdigest()
    existing = (
        db.query(Exercise)
        .filter(Exercise.user_id == current.id, Exercise.image_sha256 == aggregate)
        .one_or_none()
    )
    if existing is not None:
        response.status_code = 200
        return existing

    storage = get_storage()
    image_keys: list[str] = []
    for jpeg, digest in processed:
        key = f"exercises/{current.id}/{digest}.jpg"
        if not storage.exists(key):
            storage.save_bytes(key, jpeg)
        image_keys.append(key)

    exercise = Exercise(
        user_id=current.id,
        source_type="homework",
        image_keys=image_keys,
        image_sha256=aggregate,
        status="uploaded",
    )
    db.add(exercise)
    db.flush()
    audit.record(
        db,
        current.id,
        "exercise.create",
        target=str(exercise.id),
        detail={"images": len(image_keys)},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(exercise)
    return exercise


@router.get("", response_model=list[ExerciseOut])
def list_exercises(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Exercise]:
    query = db.query(Exercise)
    if current.role == "student":
        query = query.filter(Exercise.user_id == current.id)
    elif current.role == "parent":
        child_ids = [
            row.student_id
            for row in db.query(ParentStudent.student_id)
            .filter(ParentStudent.parent_id == current.id)
            .all()
        ]
        if not child_ids:
            return []
        query = query.filter(Exercise.user_id.in_(child_ids))
    return query.order_by(Exercise.created_at.desc(), Exercise.id.desc()).offset(offset).limit(limit).all()


@router.get("/{exercise_id}", response_model=ExerciseDetail)
def get_exercise(
    exercise_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ExerciseDetail:
    exercise = _visible_exercise(db, current, exercise_id)
    return exercise_detail(db, exercise, current.id)


@router.post("/{exercise_id}/ocr")
def ocr_exercise(
    exercise_id: int,
    request: Request,
    current: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> dict:
    exercise = _own_exercise(db, current, exercise_id)
    if exercise.status not in {"uploaded", "ocr_ready"}:
        raise conflict("当前状态不能重新识别", "invalid_state")
    usage.assert_budget(db)
    usage.check_rate_limit(db, current.id, "ocr")
    storage = get_storage()
    image_paths = [str(storage.path(key)) for key in (exercise.image_keys or [])]
    result = recognize_exercise(db, exercise, image_paths)
    exercise.ocr_text = result.get("ocr_text")
    exercise.questions = result.get("questions") or []
    exercise.status = "ocr_ready"
    exercise.ocr_confirmed = False
    audit.record(
        db,
        current.id,
        "exercise.ocr",
        target=str(exercise.id),
        detail={"questions": len(exercise.questions or [])},
        ip=client_ip(request),
    )
    db.commit()
    return {"ocr_text": exercise.ocr_text, "questions": exercise.questions}


@router.post("/{exercise_id}/confirm", response_model=ExerciseOut)
def confirm_exercise(
    exercise_id: int,
    payload: ConfirmQuestionsIn,
    request: Request,
    current: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> Exercise:
    exercise = _own_exercise(db, current, exercise_id)
    if exercise.status not in {"uploaded", "ocr_ready"}:
        raise conflict("当前状态不能确认题目", "invalid_state")
    exercise.questions = [item.model_dump() for item in payload.questions]
    exercise.ocr_confirmed = True
    exercise.status = "confirmed"
    audit.record(
        db,
        current.id,
        "exercise.confirm",
        target=str(exercise.id),
        detail={"questions": len(exercise.questions or [])},
        ip=client_ip(request),
    )
    db.commit()
    db.refresh(exercise)
    return exercise


@router.post("/{exercise_id}/analyze")
def analyze(
    exercise_id: int,
    request: Request,
    current: User = Depends(require_roles("student")),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    exercise = _own_exercise(db, current, exercise_id)
    if exercise.status not in {"confirmed", "failed", "done"}:
        raise conflict("请先确认题目再生成讲解", "invalid_state")
    usage.assert_budget(db)
    usage.check_rate_limit(db, current.id, "tutor")
    usage.check_daily_quota(db, current.id, "tutor", settings.per_user_daily_explain)
    exercise.status = "analyzing"
    audit.record(
        db,
        current.id,
        "exercise.analyze",
        target=str(exercise.id),
        detail={"q_no": len(exercise.questions or [])},
        ip=client_ip(request),
    )
    db.commit()

    target_id = exercise.id

    def event_stream():
        stream_db = SessionLocal()
        try:
            current_exercise = stream_db.get(Exercise, target_id)
            if current_exercise is None:
                yield sse("error", {"message": "作业不存在"})
                return
            try:
                for item in analyze_exercise(stream_db, current_exercise):
                    if not isinstance(item, dict):
                        continue
                    event = item.get("event")
                    data = item.get("data") or {}
                    if event == "stage":
                        yield sse("stage", data)
                    elif event == "error":
                        current_exercise.status = "failed"
                        stream_db.commit()
                        yield sse("error", data)
                        return
                    elif event == "done":
                        break
                attempts = (
                    stream_db.query(Attempt)
                    .filter(Attempt.exercise_id == target_id, Attempt.superseded.is_(False))
                    .order_by(Attempt.q_no, Attempt.id)
                    .all()
                )
                current_exercise.status = "done"
                stream_db.commit()
                yield sse(
                    "done",
                    {
                        "attempts": [
                            AttemptOut.model_validate(attempt).model_dump(mode="json")
                            for attempt in attempts
                        ]
                    },
                )
            except Exception:
                logger.exception("作业讲解生成失败 exercise=%s", target_id)
                stream_db.rollback()
                failed = stream_db.get(Exercise, target_id)
                if failed is not None:
                    failed.status = "failed"
                    stream_db.commit()
                yield sse("error", {"message": "讲解生成失败，请稍后重试"})
        finally:
            # 客户端断流时协程会被关闭；把仍停留在 analyzing 的作业置为 failed，避免卡死。
            try:
                row = stream_db.get(Exercise, target_id)
                if row is not None and row.status == "analyzing":
                    row.status = "failed"
                    stream_db.commit()
            except Exception:  # pragma: no cover - 关闭阶段尽力而为
                stream_db.rollback()
            stream_db.close()

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers=_SSE_HEADERS)
