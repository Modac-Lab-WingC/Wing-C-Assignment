"""애플리케이션 설정. 환경 변수(또는 .env)로 덮어쓸 수 있다."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "delivery-service"

    # 데이터베이스
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/delivery"
    db_pool_size: int = 8
    db_max_overflow: int = 0
    db_pool_timeout_s: float = 5.0

    # 요청 처리 스레드 (동기 엔드포인트를 실행하는 스레드 풀 크기)
    request_threads: int = 32

    # 시작할 때 db/schema.sql · db/seed.sql 적용 (always | never)
    sql_init_mode: str = "always"


settings = Settings()
