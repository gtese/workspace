"""录音覆盖率检查：会话跨度 vs 实际采集到的音频。

手机锁屏/切后台时，iOS WebKit 会暂停网页录音（AudioContext/JS timer）。
服务端用 finish 时间 - recording 创建时间 得到会话跨度，与实际采集时长对比，
大段缺失时给出明确告警，避免"2 小时会议只生成 10 分钟纪要"静默发生。
"""

from __future__ import annotations

MIN_GAP_SECONDS = 120
MIN_GAP_RATIO = 0.10


def fmt_duration(seconds: int) -> str:
    seconds = int(max(0, seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分"
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def capture_gap(rec) -> tuple[int, int, str]:  # noqa: ANN001
    """返回 (会话跨度秒, 缺失秒, 告警文案)。未知跨度时返回 0。"""
    span = int(rec.session_span_seconds or 0)
    captured = int(rec.duration_sec or 0)
    if span <= 0 or captured <= 0:
        return span, 0, ""
    gap = max(0, span - captured)
    if gap < MIN_GAP_SECONDS or gap < span * MIN_GAP_RATIO:
        return span, 0, ""
    warning = (
        f"录音不完整：会话跨度 {fmt_duration(span)}，实际采集 {fmt_duration(captured)}，"
        f"缺失约 {fmt_duration(gap)}。常见原因是手机锁屏或应用切到后台后，系统暂停了网页录音。"
        "缺失部分无法恢复；后续长会议请保持屏幕常亮，或使用系统录音后上传。"
    )
    return span, gap, warning
