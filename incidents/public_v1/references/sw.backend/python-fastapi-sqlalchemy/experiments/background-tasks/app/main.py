from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anyio
from app.audit.router import router as audit_router
from app.config import settings
from app.db_init import init_db
from app.delivery_status_router import router as delivery_status_router
from app.errors import DeliveryNotFoundError, InvalidTransitionError
from app.schemas import ErrorResponse
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    anyio.to_thread.current_default_thread_limiter().total_tokens = settings.request_threads
    if settings.sql_init_mode == "always":
        await anyio.to_thread.run_sync(init_db)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.include_router(delivery_status_router)
app.include_router(audit_router)


@app.exception_handler(InvalidTransitionError)
async def invalid_transition(_: Request, e: InvalidTransitionError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content=ErrorResponse(code="INVALID_TRANSITION", message=str(e)).model_dump(),
    )


@app.exception_handler(DeliveryNotFoundError)
async def delivery_not_found(_: Request, e: DeliveryNotFoundError) -> JSONResponse:
    return JSONResponse(
        status_code=404,
        content=ErrorResponse(code="DELIVERY_NOT_FOUND", message=str(e)).model_dump(),
    )
