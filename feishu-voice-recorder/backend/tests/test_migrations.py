"""存量 SQLite 库升级：init_db 只做增量加列，旧代码/新代码都可兼容。"""

from sqlalchemy import create_engine, inspect, text


def test_init_db_adds_new_columns_to_existing_table(tmp_path, monkeypatch) -> None:
    from app import db as db_mod

    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE recordings ("
                "id VARCHAR(32) PRIMARY KEY, owner_open_id VARCHAR(64), title VARCHAR(200), "
                "scene VARCHAR(20), status VARCHAR(20), duration_sec INTEGER, "
                "transcript_json TEXT, summary_json TEXT, error TEXT, "
                "created_at DATETIME, updated_at DATETIME)"
            )
        )
    monkeypatch.setattr(db_mod, "engine", engine)
    db_mod.init_db()
    cols = {c["name"] for c in inspect(engine).get_columns("recordings")}
    for name in (
        "attempt_count", "max_attempts", "lease_owner", "lease_expires_at",
        "heartbeat_at", "cancel_requested", "share_mode", "share_expires_at",
        "share_allow_download", "sensitivity", "asr_seconds", "summary_seconds",
    ):
        assert name in cols, name
    tables = set(inspect(engine).get_table_names())
    for table in ("user_sessions", "session_revocations", "summary_revisions",
                  "glossary_terms", "usage_events", "admin_audits"):
        assert table in tables, table
