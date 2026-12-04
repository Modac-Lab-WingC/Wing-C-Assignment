"""애플리케이션 설정. 환경 변수(또는 .env)로 덮어쓸 수 있다 — 이름은 필드 이름의 대문자 (예: DB_POOL_SIZE)."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "service"

    # 데이터베이스 (PostgreSQL 16). 테스트는 DATABASE_URL 을 직접 넣는다 — 없으면 tests/conftest.py 가 일회용 DB 를 띄운다
    database_url: str = "postgresql+psycopg://postgres@127.0.0.1:5432/app"

    # 연결 풀 — 최대 연결 수 = db_pool_size + db_max_overflow (기본값은 SQLAlchemy 기본값과 같다)
    db_pool_size: int = 5
    db_max_overflow: int = 10
    db_pool_timeout_s: float = 30.0  # 연결을 얻을 때까지 기다리는 한도 (초)

    # 요청 처리 스레드 — 동기 엔드포인트를 실행하는 스레드 풀 크기 (기본값은 anyio 기본값과 같다)
    request_threads: int = 40


settings = Settings()
