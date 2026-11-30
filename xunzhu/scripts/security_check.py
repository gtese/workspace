#!/usr/bin/env python3
"""提交前敏感信息扫描（零依赖）。

用法：
    python scripts/security_check.py            # 扫描仓库
    python scripts/security_check.py --staged   # 只检查暂存区

命中即返回非 0，阻止推送。扫描项：
- 密钥/口令赋值、常见云厂商 Key 前缀、私钥块
- 不应入库的文件：.env、证书/私钥、教材与作业图片
- 大文件（>2MB，防止误把 PDF/图片带进仓库）
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "data", "dist", ".pytest_cache"}

SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "私钥块"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS AccessKey"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "API Key（sk- 前缀）"),
    (re.compile(r"\bghp_[A-Za-z0-9]{30,}\b"), "GitHub Token"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "Slack Token"),
    (re.compile(r"\bBearer\s+[A-Za-z0-9._-]{20,}\b"), "Bearer Token"),
    (
        re.compile(
            r"(?i)\b(password|passwd|secret|api[_-]?key|access[_-]?key|secret[_-]?key|app[_-]?secret)\b"
            r"\s*[:=]\s*['\"]?([A-Za-z0-9_./+=-]{8,})"
        ),
        "口令/密钥赋值",
    ),
]

ALLOW = (
    "__CHANGE_ME__",
    "<",
    "${",
    "dev-only",
    "test-secret",
    "e2e-secret",
    "example",
    "placeholder",
    "change-me",
)
FORBIDDEN_NAMES = {".env", ".git-credentials"}
FORBIDDEN_SUFFIX = {".pem", ".key", ".p12", ".pfx"}
FORBIDDEN_MEDIA = {".pdf", ".jpg", ".jpeg", ".png", ".webp", ".heic"}
TEXT_SUFFIX = {".py", ".md", ".yml", ".yaml", ".conf", ".sh", ".toml", ".txt", ".json", ".example", ".ts",
               ".js", ".vue", ".html", ".css", ".env.example"}
MAX_SIZE = 2 * 1024 * 1024


def is_placeholder(value: str) -> bool:
    low = value.lower()
    if "(" in value:
        return True
    # 代码表达式（如 password.value / password_hash）不是明文口令
    if "." in value and not value.startswith(("sk-", "AKIA", "ghp_", "xox")):
        return True
    if low.startswith(("secrets.", "os.", "settings.", "raw.", "base64.", "hmac.", "hashlib.", "uuid.")):
        return True
    return any(a in low for a in ALLOW)


def git_ignored(paths: list[Path]) -> set[Path]:
    if not paths:
        return set()
    out = subprocess.run(
        ["git", "check-ignore", "--stdin"],
        cwd=ROOT, input="\n".join(str(p.relative_to(ROOT)) for p in paths),
        capture_output=True, text=True, check=False,
    ).stdout
    return {ROOT / line for line in out.splitlines() if line}


def iter_files(staged: bool):
    if staged:
        out = subprocess.run(
            ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
            cwd=ROOT, capture_output=True, text=True, check=False,
        ).stdout
        for name in out.splitlines():
            p = ROOT / name
            if p.is_file():
                yield p
        return
    all_files = [
        p for p in ROOT.rglob("*")
        if p.is_file() and not any(part in SKIP_DIRS for part in p.parts)
    ]
    ignored = git_ignored(all_files)
    for p in all_files:
        if p in ignored:
            continue
        yield p


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()

    problems: list[str] = []
    for path in iter_files(args.staged):
        rel = path.relative_to(ROOT)
        name = path.name
        if name in FORBIDDEN_NAMES or path.suffix in FORBIDDEN_SUFFIX:
            problems.append(f"{rel}: 禁止入库的凭据/密钥文件")
            continue
        if path.suffix.lower() in FORBIDDEN_MEDIA:
            problems.append(f"{rel}: 教材/作业原图不允许入库")
            continue
        if path.stat().st_size > MAX_SIZE:
            problems.append(f"{rel}: 大文件 {path.stat().st_size // 1024}KB，确认是否应入库")
            continue
        if path.suffix not in TEXT_SUFFIX and name not in (".gitignore", "Makefile", "Dockerfile"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pattern, label in SECRET_PATTERNS:
                for match in pattern.finditer(line):
                    value = match.group(2) if match.lastindex and match.lastindex >= 2 else match.group(0)
                    if is_placeholder(value):
                        continue
                    # 允许测试夹具里的固定假值
                    if "test" in value.lower() or "demo" in value.lower():
                        continue
                    problems.append(f"{rel}:{lineno}: 疑似{label}")

    if problems:
        print("发现敏感信息风险：")
        for p in problems:
            print(f"  - {p}")
        print(f"\n共 {len(problems)} 处，请改为占位符或移出仓库。")
        return 1
    print("敏感信息扫描通过：未发现明文凭据、密钥或禁止入库文件。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
