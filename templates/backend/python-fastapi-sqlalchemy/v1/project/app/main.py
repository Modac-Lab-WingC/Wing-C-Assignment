"""앱 진입점 — `uvicorn app.main:app`. 라우터는 여기서 `app.include_router(...)` 로 붙인다."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from fastapi import FastAPI

from app.config import settings
from app.db import init_db


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    # 동기 엔드포인트를 실행하는 스레드 풀 크기 (anyio 기본 limiter)
    anyio.to_thread.current_default_thread_limiter().total_tokens = settings.request_threads
    await anyio.to_thread.run_sync(init_db)  # db/schema.sql → db/seed.sql (시작할 때마다 처음 상태)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
