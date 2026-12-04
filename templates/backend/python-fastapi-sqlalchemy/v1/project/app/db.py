"""DB 엔진·세션 — 잠긴 파일 (채점 하네스가 `app.db.engine` 을 쓴다). 다른 모듈은 여기서 가져다 쓴다.

- 엔드포인트는 동기 `def` 로 쓰고 Session 은 `db: Session = Depends(get_db)` 로 받는다 (요청이 끝나면 닫힌다).
- 요청 밖에서 따로 쓸 때는 `with SessionLocal() as s:` · `with SessionLocal.begin() as s:`.
- 테이블은 `db/schema.sql`, 처음 데이터는 `db/seed.sql` — 앱이 시작할 때 `init_db()` 가 적용한다 (`Base.metadata.create_all` 은 쓰지 않는다).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings

engine = create_engine(
    settings.database_url,
    pool_size=settings.db_pool_size,
    max_overflow=settings.db_max_overflow,
    pool_timeout=settings.db_pool_timeout_s,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


SQL_DIR = Path(__file__).resolve().parent.parent / "db"
SQL_FILES = ("schema.sql", "seed.sql")
_COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)


def init_db() -> None:
    """public 스키마를 비우고 db/schema.sql → db/seed.sql 을 적용한다 — 시작할 때마다 처음 상태 (재시작하면 초기화).

    파일은 드라이버에 그대로 넘긴다 (문장 여럿 · 값 안의 `%` 그대로). 주석뿐인 파일은 건너뛴다.
    """
    with engine.begin() as conn:
        raw = conn.connection.driver_connection
        assert raw is not None
        raw.execute("DROP SCHEMA IF EXISTS public CASCADE")
        raw.execute("CREATE SCHEMA public")
        for name in SQL_FILES:
            sql = (SQL_DIR / name).read_text(encoding="utf-8")
            if _COMMENTS.sub("", sql).strip(" \t\r\n;"):
                raw.execute(sql)
