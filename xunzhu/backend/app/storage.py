"""文件存储抽象：默认本地卷（MinIO 社区镜像已下架）。

- key 由服务端生成，严格白名单，杜绝路径穿越。
- 文件一律经鉴权 API 出口，nginx 不直接暴露存储目录。
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import BinaryIO

from app.config import settings
from app.errors import bad_request

_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,300}$")


def validate_key(key: str) -> str:
    key = key.strip().lstrip("/")
    if not key or ".." in key or key.startswith("/") or not _KEY_RE.match(key):
        raise bad_request("非法的文件标识", "invalid_key")
    return key


class LocalStorage:
    backend = "local"

    def __init__(self, root: Path | None = None):
        self.root = (root or settings.storage_dir).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            self.root.chmod(0o700)
        except OSError:  # pragma: no cover
            pass

    def path(self, key: str) -> Path:
        key = validate_key(key)
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root) + os.sep):
            raise bad_request("非法的文件标识", "invalid_key")
        return p

    def save_stream(self, key: str, stream: BinaryIO, max_bytes: int | None = None) -> int:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        with p.open("wb") as fh:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if max_bytes and size > max_bytes:
                    fh.close()
                    p.unlink(missing_ok=True)
                    raise bad_request("文件超过大小限制", "file_too_large")
                fh.write(chunk)
        return size

    def save_bytes(self, key: str, data: bytes) -> int:
        p = self.path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return len(data)

    def open(self, key: str) -> BinaryIO:
        p = self.path(key)
        if not p.exists():
            raise FileNotFoundError(key)
        return p.open("rb")

    def read_bytes(self, key: str) -> bytes:
        with self.open(key) as fh:
            return fh.read()

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    def size(self, key: str) -> int:
        return self.path(key).stat().st_size

    def delete(self, key: str) -> None:
        p = self.path(key)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        p = self.path(prefix)
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink(missing_ok=True)


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None:
        if settings.storage_backend != "local":
            raise RuntimeError(f"不支持的存储后端: {settings.storage_backend}（当前仅实现 local）")
        _storage = LocalStorage()
    return _storage
