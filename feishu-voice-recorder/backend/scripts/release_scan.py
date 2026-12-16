"""公开发布前扫描：密钥/凭据/生产信息/私密交付物。

只输出命中的文件与规则，不打印命中的值本身。发现任何问题退出码 1。
用法（仓库/项目根目录）：
  python backend/scripts/release_scan.py
  python backend/scripts/release_scan.py --json
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".tar",
    ".wav", ".m4a", ".mp3", ".xlsx", ".docx", ".pptx", ".db", ".pyc", ".so",
}

RULES: list[tuple[str, re.Pattern[str]]] = [
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("aliyun_access_key", re.compile(r"\bLTAI[0-9A-Za-z]{12,}\b")),
    ("api_key_sk", re.compile(r"\bsk-[A-Za-z0-9]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("feishu_app_id", re.compile(r"\bcli_[a-z0-9]{12,}\b")),
    (
        "credential_assignment",
        re.compile(
            r"(?i)\b(app_secret|api_key|password|secret_key|smtp_password)\b"
            r"\s*[:=]\s*[\"']([A-Za-z0-9_\-]{20,})[\"']"
        ),
    ),
    ("real_domain", re.compile(r"\bvoice\.traceic\.com\b|\btraceic\.com\b")),
    ("internal_host", re.compile(r"\b[a-z0-9.-]+\.tri\.local\b", re.I)),
    ("open_id", re.compile(r"\bou_[0-9a-f]{20,}\b")),
    ("personal_name_or_path", re.compile(r"/home/linyiyao\b|\blinyiyao\b")),
    ("feishu_folder_token", re.compile(r"\bNghVfktnslZYsidA2tgcsxwcnbg\b|\bWpaBfsXraleMVqdS7vgcCrcKnlc\b")),
]

# 这些文件/目录不允许进入公开仓库（即使内容扫描未命中）
FORBIDDEN_TRACKED = [
    re.compile(r"(^|/)\.env$"),
    re.compile(r"(^|/)data/"),
    re.compile(r"(^|/)deploy/certs/.+"),
    re.compile(r"\.pem$"),
    re.compile(r"\.key$"),
    re.compile(r"\.db$"),
    re.compile(r"(^|/)\.mm/"),
    re.compile(r"(^|/)test-data/"),
]


def _tracked_files(root: Path) -> list[Path]:
    try:
        out = subprocess.check_output(
            ["git", "-C", str(root), "ls-files"], text=True, stderr=subprocess.DEVNULL
        )
        paths = [root / line for line in out.splitlines() if line.strip()]
        # 未跟踪但会随发布带走的文件也一起扫
        out2 = subprocess.check_output(
            ["git", "-C", str(root), "ls-files", "--others", "--exclude-standard"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        paths += [root / line for line in out2.splitlines() if line.strip()]
        return [p for p in paths if p.is_file()]
    except Exception:
        return [
            p for p in root.rglob("*")
            if p.is_file() and ".git" not in p.parts and ".venv" not in p.parts
        ]


def scan(root: Path) -> list[dict]:
    findings: list[dict] = []
    for path in _tracked_files(root):
        rel = str(path.relative_to(root))
        if not rel.endswith(".gitkeep"):
            for pat in FORBIDDEN_TRACKED:
                if pat.search(rel):
                    findings.append({"file": rel, "rule": "forbidden_file", "line": 0})
                    break
        if rel == "backend/scripts/release_scan.py":
            continue
        if path.suffix.lower() in BINARY_SUFFIXES:
            continue
        try:
            if path.stat().st_size > 2_000_000:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for name, pat in RULES:
                if pat.search(line):
                    findings.append({"file": rel, "rule": name, "line": lineno})
    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description="公开仓库发布前密钥/生产信息扫描")
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()
    findings = scan(args.root)
    if args.as_json:
        print(json.dumps({"ok": not findings, "findings": findings}, ensure_ascii=False, indent=2))
    else:
        if not findings:
            print("扫描通过：未发现密钥、真实生产信息或禁止发布的文件")
        else:
            print(f"发现 {len(findings)} 处需要处理（只列位置，不输出命中的值）：")
            for f in findings:
                print(f" - {f['file']}:{f['line']} [{f['rule']}]")
    return 0 if not findings else 1


if __name__ == "__main__":
    sys.exit(main())
