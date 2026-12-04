"""로컬·테스트용 DB 초기화. public 스키마를 비우고 db/schema.sql → db/seed.sql 을 적용한다 (재시작하면 초기화)."""

from __future__ import annotations

from pathlib import Path

from app.db import engine

SQL_DIR = Path(__file__).resolve().parent.parent / "db"


def init_db() -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP SCHEMA IF EXISTS public CASCADE")
        conn.exec_driver_sql("CREATE SCHEMA public")
        for name in ("schema.sql", "seed.sql"):
            conn.exec_driver_sql((SQL_DIR / name).read_text(encoding="utf-8"))
