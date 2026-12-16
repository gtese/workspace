"""恢复演练/校验：检查最近备份里的数据库、音频与文档映射是否一致。

用法（backend 目录）：
  python scripts/restore_drill.py                 # 校验最近一份备份
  python scripts/restore_drill.py --json          # 机器可读输出
  python scripts/restore_drill.py --restore-to /tmp/restore-test   # 校验并解压

只读校验，不改动生产数据；解压目标自行指定。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings  # noqa: E402
from app.maintenance import backups_dir, restore_archive, verify_backup  # noqa: E402


def latest_archive(out_dir: Path) -> Path | None:
    files = sorted(out_dir.glob("fm-backup-*.tar.gz"), key=lambda p: p.stat().st_mtime)
    return files[-1] if files else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Trace Voice 备份恢复演练/一致性校验")
    ap.add_argument("--archive", type=Path, default=None, help="指定备份文件，默认取最新")
    ap.add_argument("--out", type=Path, default=None, help="备份目录，默认 data/backups")
    ap.add_argument("--restore-to", type=Path, default=None, help="校验通过后解压到该目录")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args()

    out_dir = args.out or backups_dir(get_settings())
    archive = args.archive or latest_archive(out_dir)
    if archive is None:
        print(f"未找到备份文件（目录: {out_dir}）")
        return 1
    if args.restore_to is not None:
        report = restore_archive(archive, args.restore_to)
        report["restored_to"] = str(args.restore_to)
    else:
        report = verify_backup(archive)
    if args.as_json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(f"备份: {report['archive']}")
        print(f"DB 完整性: {report['db_integrity'] or report['error']}")
        print(
            f"录音 {report['recordings']} 条 / 分段 {report['segments']} 个 / "
            f"文档 {report['documents']} 篇 / 目录映射 {report['drive_folders']} 个"
        )
        if report["missing_audio"]:
            print(f"缺失音频 {len(report['missing_audio'])} 个: {report['missing_audio'][:5]}")
        if report["orphan_docs"]:
            print(f"孤儿文档映射 {len(report['orphan_docs'])} 个: {report['orphan_docs'][:5]}")
        if report.get("restored_to"):
            print(f"已解压到: {report['restored_to']}")
        print("结论:", "通过" if report["ok"] else f"失败（{report['error'] or '一致性问题'}）")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
