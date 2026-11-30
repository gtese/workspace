"""作业图片识别：VLM 切题 + OCR，低置信度必须回显给用户确认。"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile

from PIL import Image, ImageOps
from sqlalchemy.orm import Session

from app.ai import prompts
from app.ai.client import get_ai
from app.config import settings
from app.errors import AppError, bad_request
from app.models import Exercise
from app.services.ai_usage import record_ai_usage

logger = logging.getLogger(__name__)

_MAX_SIDE = 1568
_JPEG_QUALITY = 85


def _precompress(image_path: str) -> bytes:
    """长边压到 ≤1568 的 JPEG，返回字节；临时文件立即删除。"""
    if not os.path.exists(image_path):
        raise bad_request("作业图片不存在", "bad_file")
    try:
        with Image.open(image_path) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            width, height = img.size
            long_side = max(width, height)
            if long_side > _MAX_SIDE:
                scale = _MAX_SIDE / float(long_side)
                img = img.resize((max(1, int(width * scale)), max(1, int(height * scale))), Image.LANCZOS)
            if img.mode != "RGB":
                img = img.convert("RGB")
            fd, tmp_path = tempfile.mkstemp(prefix="ocr-", suffix=".jpg")
            os.close(fd)
            try:
                img.save(tmp_path, format="JPEG", quality=_JPEG_QUALITY, optimize=True)
                with open(tmp_path, "rb") as fh:
                    return fh.read()
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
    except AppError:
        raise
    except Exception as exc:
        raise bad_request("图片格式无法识别", "bad_file") from exc


def _extract_json(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型未返回 JSON 对象")
    return json.loads(text[start : end + 1])


def _norm_bbox(value) -> list[float] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return None
    try:
        bbox = [float(v) for v in value]
    except (TypeError, ValueError):
        return None
    # 相对坐标 0~1，越界则裁剪；完全越界视为无效
    if any(not math.isfinite(value) for value in bbox):
        return None
    if max(bbox) <= 1.5:
        bbox = [max(0.0, min(1.0, v)) for v in bbox]
    else:
        # 模型偶尔返回像素坐标，归一化需要页面尺寸，这里直接丢弃
        return None
    if bbox[2] <= bbox[0] or bbox[3] <= bbox[1]:
        return None
    return [round(v, 4) for v in bbox]


def _clean_questions(raw_questions, start_no: int = 1) -> list[dict]:
    out: list[dict] = []
    seen_offsets = 0
    for item in raw_questions or []:
        if not isinstance(item, dict):
            continue
        stem = item.get("stem")
        if not isinstance(stem, str) or not stem.strip():
            continue
        try:
            no = int(item.get("no"))
        except (TypeError, ValueError):
            no = start_no + seen_offsets
        seen_offsets += 1
        student_answer = item.get("student_answer")
        if student_answer is not None and not isinstance(student_answer, str):
            student_answer = str(student_answer)
        confidence = item.get("confidence")
        try:
            confidence = float(confidence) if confidence is not None else None
        except (TypeError, ValueError):
            confidence = None
        if confidence is not None:
            confidence = max(0.0, min(1.0, confidence))
            confidence = round(confidence, 3)
        out.append(
            {
                "no": no,
                "stem": stem.strip(),
                "student_answer": student_answer.strip() if isinstance(student_answer, str) else None,
                "bbox": _norm_bbox(item.get("bbox")),
                "confidence": confidence,
            }
        )
    return out


def recognize_exercise(db: Session, exercise: Exercise, image_paths: list[str]) -> dict:
    """返回 {"ocr_text": str, "questions": [{no, stem, student_answer, bbox, confidence}]}。"""
    if not image_paths:
        raise bad_request("缺少作业图片", "bad_file")
    ai = get_ai()
    all_questions: list[dict] = []
    texts: list[str] = []
    for path in image_paths:
        image_bytes = _precompress(str(path))
        try:
            result = ai.vision(image_bytes, prompts.OCR_SYSTEM, model=settings.vlm_model)
        except Exception as exc:  # 模型/网络异常统一转为可展示错误
            logger.exception("ocr vision failed: %s", path)
            raise AppError(502, "图片识别服务暂时不可用，请稍后重试", "ocr_failed") from exc
        # 路由层会在写入 ocr_text/questions 后 commit，用量与之同事务
        record_ai_usage(db, exercise.user_id, "ocr", result)
        try:
            body = _extract_json(result.text)
        except (ValueError, json.JSONDecodeError) as exc:
            logger.warning("ocr returned non-json: %r", (result.text or "")[:200])
            raise AppError(502, "图片识别结果格式异常，请重试", "ocr_failed") from exc
        if not isinstance(body, dict):
            raise AppError(502, "图片识别结果格式异常，请重试", "ocr_failed")
        questions = _clean_questions(body.get("questions"))
        all_questions.extend(questions)
        ocr_text = body.get("ocr_text")
        if isinstance(ocr_text, str) and ocr_text.strip():
            texts.append(ocr_text.strip())
        elif questions:
            texts.append("\n".join(q["stem"] for q in questions))

    # 多图合并时重排题号，避免 no 冲突；单图保留模型原始题号
    if len(image_paths) > 1:
        for seq, question in enumerate(all_questions, start=1):
            question["no"] = seq

    return {"ocr_text": "\n\n".join(texts).strip(), "questions": all_questions}
