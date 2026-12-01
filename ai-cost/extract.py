#!/usr/bin/env python3
"""从 DSH 会话记录中提取 token 用量（只取 usage 字段，不读对话内容）。

需要 Python 3.14+（标准库 compression.zstd）。系统 python3 即可：
    python3 extract.py                     # 输出 data/usage.json
    python3 extract.py --sessions ~/.dsh/sessions
"""
import argparse
import glob
import json
import os
import sys

try:
    from compression import zstd  # Python 3.14+
except ImportError:  # 兜底：需要 pip install zstandard
    try:
        import zstandard as zstd  # type: ignore
    except ImportError:
        sys.exit("需要 Python 3.14+（compression.zstd）或 pip install zstandard")
    _read = lambda p: zstd.ZstdDecompressor().decompress(open(p, "rb").read())
else:
    _read = lambda p: zstd.decompress(open(p, "rb").read())


def extract(root):
    files = glob.glob(os.path.join(root, "**", "session.v4.jsonl.zstd"), recursive=True)
    rows, seen, sessions = [], set(), 0
    for path in files:
        sid = os.path.basename(os.path.dirname(path))
        try:
            text = _read(path).decode("utf-8", "replace")
        except Exception as exc:
            print(f"跳过 {sid}: {exc}", file=sys.stderr)
            continue
        sessions += 1
        model = preset = None
        depth = 0
        for line in text.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("type")
            data = ev.get("data") or {}
            if kind == "session":
                preset = ev.get("agentPreset")
                depth = ev.get("delegationDepth") or 0
            elif kind == "request/context":
                model = data.get("model")
            elif kind == "assistant/message":
                usage = data.get("usage") or {}
                if not usage:
                    continue
                key = (sid, ev.get("time"), tuple(sorted(usage.items())))
                if key in seen:      # 同一会话可能被多处引用，去重
                    continue
                seen.add(key)
                rows.append({
                    "session": sid,
                    "preset": preset,
                    "depth": depth,
                    "model": model,
                    "time": ev.get("time"),
                    "turn": data.get("turn"),
                    "step": data.get("step"),
                    "input": usage.get("inputTokens", 0),
                    "output": usage.get("outputTokens", 0),
                    "cache_read": usage.get("cacheReadTokens", 0),
                    "cache_write": usage.get("cacheWriteTokens", 0),
                })
    rows.sort(key=lambda r: r["time"] or 0)
    return sessions, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sessions", default=os.path.expanduser("~/.dsh/sessions"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "usage.json"))
    args = ap.parse_args()
    sessions, rows = extract(args.sessions)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    tot = {k: sum(r[k] for r in rows) for k in ("input", "output", "cache_read")}
    print(f"会话 {sessions} 个，计费步骤 {len(rows)} 条")
    print(f"输入(未命中) {tot['input']/1e6:.1f}M  输出 {tot['output']/1e6:.1f}M  缓存读 {tot['cache_read']/1e6:.0f}M")
    print(f"写出 {args.out}")


if __name__ == "__main__":
    main()
