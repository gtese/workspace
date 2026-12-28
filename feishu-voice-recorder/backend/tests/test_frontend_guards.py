"""前端关键防护静态检查：后台中断提示、分段编号只在有数据时推进、系统录音上传入口。"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORDER = (ROOT / "web" / "recorder.html").read_text(encoding="utf-8")
DETAIL = (ROOT / "web" / "detail.html").read_text(encoding="utf-8")


def test_segment_index_only_advances_on_real_audio() -> None:
    assert "async function flushSegment()" in RECORDER
    assert RECORDER.count("enqueue(state.idx++") == 1  # 只允许 flushSegment 内推进分段号
    assert "if (!blob || blob.size < 1000) return false;" in RECORDER


def test_background_interruption_warning() -> None:
    assert "state.hiddenAt = Date.now()" in RECORDER
    assert "handleVisibilityReturn" in RECORDER
    assert "id=\"interruptWarn\"" in RECORDER
    assert "系统可能已暂停录音，音频可能缺失且无法补录" in RECORDER
    assert "页面切到后台或锁屏：iOS 可能暂停网页录音" in RECORDER


def test_system_recorder_upload_fallback() -> None:
    assert "id=\"audioFile\"" in RECORDER
    assert "id=\"btnUploadAudio\"" in RECORDER
    assert "async function uploadAudioFile()" in RECORDER
    assert "秒表" not in RECORDER  # 占位防误改（无副作用）


def test_capture_warning_displayed_in_detail_and_result() -> None:
    assert "capture_warning" in RECORDER
    assert "capture_warning" in DETAIL
    assert "录音不完整" in DETAIL


def test_feishu_keep_screen_on_used() -> None:
    assert "tt.setKeepScreenOn" in RECORDER
    assert "feishuSetKeepScreenOn(true)" in RECORDER
    assert "feishuSetKeepScreenOn(false)" in RECORDER
    assert "await releaseKeepAwake();" in RECORDER
    assert "keepScreenOn: !!on" in RECORDER
