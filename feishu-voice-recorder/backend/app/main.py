import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .api import auth, media, recordings, shared
from .config import APP_VERSION, REPO_ROOT, get_settings
from .db import init_db
from .maintenance import cleanup_expired, cleanup_orphan_files, start_maintenance, stop_maintenance
from .monitoring import snapshot, start_watchdog, stop_watchdog
from .pipeline import requeue_interrupted
from .schemas import HealthOut
from .security import validate_runtime_config
from .worker import start_worker, stop_worker

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

WEB_DIR = REPO_ROOT / "web"


@asynccontextmanager
async def lifespan(app: FastAPI):  # noqa: ANN001, ARG001
    validate_runtime_config(get_settings())
    init_db()
    requeued = requeue_interrupted()
    cleaned = cleanup_expired()
    orphans = cleanup_orphan_files()
    s = get_settings()
    start_worker()
    start_maintenance()
    start_watchdog()
    logging.getLogger(__name__).info(
        "启动 %s | asr=%s llm=%s feishu=%s | 重排队 %d | 过期音频 %d | 孤儿目录 %d",
        s.app_name, s.asr_provider, s.llm_provider, s.feishu_mode, requeued, cleaned, orphans,
    )
    yield
    stop_worker()
    stop_maintenance()
    stop_watchdog()


app = FastAPI(title="Trace Voice", version=APP_VERSION, lifespan=lifespan)
app.include_router(auth.router)
app.include_router(recordings.router)
app.include_router(shared.router)
app.include_router(media.router)

if WEB_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")


@app.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    return HealthOut(status="ok", version=APP_VERSION, db_ok=snapshot().get("db_ok", False))


@app.post("/api/v1/ops/drive-cleanup")
def ops_drive_cleanup(
    payload: dict, x_ops_token: str = Header(default="")
) -> dict:
    s = get_settings()
    if not s.ops_token or x_ops_token != s.ops_token:
        raise HTTPException(status_code=404, detail="Not Found")
    from .feishu.drive_cleanup import cleanup

    open_id = str(payload.get("open_id", ""))
    execute = bool(payload.get("execute", False))
    if not open_id:
        raise HTTPException(status_code=400, detail="open_id required")
    return cleanup(open_id, execute)


def _require_ops(x_ops_token: str) -> None:
    import hmac

    s = get_settings()
    if not s.ops_token or not hmac.compare_digest(x_ops_token, s.ops_token):
        raise HTTPException(status_code=404, detail="Not Found")


@app.get("/api/v1/ops/health")
def ops_health(x_ops_token: str = Header(default="")) -> dict:
    _require_ops(x_ops_token)
    return snapshot()


@app.get("/api/v1/ops/metrics")
def ops_metrics(x_ops_token: str = Header(default="")) -> dict:
    """产品/成本指标看板数据（与 ops/health 同源，按需拆分给看板）。"""
    _require_ops(x_ops_token)
    return snapshot()


@app.post("/api/v1/ops/revoke-sessions")
def ops_revoke_sessions(payload: dict, x_ops_token: str = Header(default="")) -> dict:
    """单用户吊销：作废该用户全部 Cookie/无状态会话（离职、手机丢失等）。"""
    from . import sessions
    from .db import SessionLocal
    from .models import AdminAudit

    _require_ops(x_ops_token)
    open_id = str(payload.get("open_id", "")).strip()
    if not open_id:
        raise HTTPException(status_code=400, detail="open_id required")
    db = SessionLocal()
    try:
        count = sessions.revoke_all_sessions(db, open_id)
        db.add(
            AdminAudit(
                actor="ops-token",
                action="revoke_sessions",
                target=open_id,
                detail=f"revoked={count}",
            )
        )
        db.commit()
    finally:
        db.close()
    return {"revoked": count, "open_id": open_id}


NO_STORE = {"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0", "Pragma": "no-cache"}


def _page(name: str) -> FileResponse:
    return FileResponse(WEB_DIR / name, headers=NO_STORE)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return _page("recorder.html")


@app.get("/preview/card/{recording_id}", include_in_schema=False)
def card_preview(recording_id: str) -> FileResponse:  # noqa: ARG001
    return _page("card_preview.html")


@app.get("/mine", include_in_schema=False)
def mine_page() -> RedirectResponse:
    # 录音记录已合并到首页
    return RedirectResponse(url="/#records", status_code=307, headers=NO_STORE)


@app.get("/s/{recording_id}", include_in_schema=False)
def shared_page(recording_id: str) -> FileResponse:  # noqa: ARG001
    return _page("detail.html")


@app.get("/d/{recording_id}", include_in_schema=False)
def detail_page(recording_id: str) -> FileResponse:  # noqa: ARG001
    return _page("detail.html")
