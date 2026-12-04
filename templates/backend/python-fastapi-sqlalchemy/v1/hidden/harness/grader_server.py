"""채점 서버 (잠긴 하네스 — 과제와 무관): 지원자 앱(`app.main:app`)을 같은 프로세스의 uvicorn 스레드로 빈 포트에 띄운다 (실제 HTTP).

`app_server()` 가 처음 불릴 때 한 번:
1. DB — DATABASE_URL 이 없으면 일회용 PostgreSQL 16 을 띄운다 (grader_postgres — 네트워크 없는 채점 컨테이너 안에서).
2. 운영 조건 — 계획의 풀 크기·연결 대기 한도·요청 스레드를 앱 설정 환경 변수로 넣는다 (grader_core.OPERATING).
3. DB 하네스 설치(지연·주입·연결 추적) → `app.main` import → `app.db.engine` 을 묶고 서버 시작 (앱 lifespan 이 스키마·시드를 적용).
프로세스가 끝나면 서버와 일회용 DB 를 멈춘다.
"""

from __future__ import annotations

import atexit
import os
import socket
import sys
import threading
import time
from collections import Counter
from typing import Any

import anyio
import uvicorn
from harness.grader_core import HarnessError, operating_env
from harness.grader_db import CURRENT_REQUEST, RequestConnections, db
from harness.grader_postgres import LocalPostgres


class GraderASGI:
    """서버 앞단 래퍼: 요청마다 연결 카운터(contextvar)를 심고, 응답 뒤까지(의존성 종료·BackgroundTasks) 포함한 진행 중 요청 수를 센다.
    응답을 이미 보낸 뒤 다시 던진 앱 예외(500 을 보낸 뒤의 재전파·백그라운드 작업 예외)는 세기만 하고 삼킨다."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.in_flight = 0
        self.requests = 0
        self.request_threads: int | None = None
        self.server_errors: Counter[str] = Counter()
        self.server_error_samples: dict[str, str] = {}
        self._lock = threading.Lock()

    def reset_stats(self) -> None:
        with self._lock:
            self.server_errors.clear()
            self.server_error_samples.clear()

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if (
            self.request_threads is None
        ):  # 앱 lifespan 이 정한 스레드 풀 크기 (이 이벤트 루프의 기본 limiter)
            self.request_threads = int(
                anyio.to_thread.current_default_thread_limiter().total_tokens
            )
        token = CURRENT_REQUEST.set(RequestConnections())
        with self._lock:
            self.in_flight += 1
            self.requests += 1
        started = False

        async def send_wrapper(message: dict[str, Any]) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as e:
            with self._lock:
                key = f"{type(e).__module__}.{type(e).__qualname__}"
                self.server_errors[key] += 1
                self.server_error_samples.setdefault(key, " ".join(str(e).split())[:200])
            if not started:
                raise
        finally:
            CURRENT_REQUEST.reset(token)
            with self._lock:
                self.in_flight -= 1


class GraderServer:
    """ASGI 앱 하나를 uvicorn 스레드로 빈 포트(127.0.0.1)에 띄운다."""

    def __init__(self, app: Any) -> None:
        self.asgi = GraderASGI(app)
        self.port = 0
        self._server: uvicorn.Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self, timeout_s: float = 120.0) -> None:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        config = uvicorn.Config(
            self.asgi,
            host="127.0.0.1",
            port=self.port,
            lifespan="on",
            log_level="warning",
            access_log=False,
            timeout_keep_alive=120,
            timeout_graceful_shutdown=5,
            backlog=2048,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._server.run, kwargs={"sockets": [sock]}, name="grader-uvicorn", daemon=True
        )
        self._thread.start()
        deadline = time.monotonic() + timeout_s
        while not self._server.started:
            if not self._thread.is_alive():
                raise RuntimeError("앱이 시작되지 않았다 (lifespan 오류 — 위 로그 참고)")
            if time.monotonic() > deadline:
                raise RuntimeError(f"앱이 {timeout_s:.0f}초 안에 시작되지 않았다")
            time.sleep(0.05)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=20)


_BOOT = threading.Lock()
_SERVER: list[GraderServer] = []


def running_server() -> GraderServer | None:
    """이미 띄운 채점 서버 (없으면 None — 띄우지 않는다)."""
    return _SERVER[0] if _SERVER else None


def app_server() -> GraderServer:
    """지원자 앱을 띄운 채점 서버 — 처음 부를 때 띄우고 같은 프로세스 안에서는 같은 것을 돌려준다."""
    if _SERVER:
        return _SERVER[0]
    with _BOOT:
        if _SERVER:
            return _SERVER[0]
        if "app.config" in sys.modules or "app.db" in sys.modules:
            raise HarnessError(
                "app 모듈이 하네스보다 먼저 import 됨 — 운영 조건을 넣을 수 없다 (숨은·공개 테스트는 app 을 import 하지 않는다)"
            )
        if not os.environ.get("DATABASE_URL"):
            pg = LocalPostgres()
            os.environ["DATABASE_URL"] = pg.start()
            atexit.register(pg.stop)
        os.environ.update(operating_env())
        db.install()
        import app.db
        import app.main

        db.bind(app.db.engine)
        server = GraderServer(app.main.app)
        server.start()
        atexit.register(server.stop)  # 뒤에 등록한 것이 먼저 — 서버를 멈춘 뒤 DB
        _SERVER.append(server)
        return server
