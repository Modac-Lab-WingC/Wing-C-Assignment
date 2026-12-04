"""채점 하네스 바탕 (잠긴 하네스 — 과제와 무관): 조절값 · 실패 사유 표시 · 진단 줄 · 시간 한도 · 케이스 경계.

케이스는 이 모듈을 직접 쓰지 않고 `harness.grader` 에서 가져온다.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PARAMS_FILE = (
    HERE.parent / "grader-params.json"
)  # grading/grader-params.json — 빌드 파이프라인이 HiddenPlan.harness 로 쓴다


class HarnessError(RuntimeError):
    """하네스가 제 일을 하지 못함 (주입을 걸지 못함·조절값이 깨짐 등) — 단언 실패가 아니라 HARNESS_ERR 로 남는다."""


# ── 조절값 ──────────────────────────────────────────────────────────────


@cache
def _file() -> dict[str, Any]:
    try:
        data = json.loads(PARAMS_FILE.read_text("utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise HarnessError(f"채점 조절값 파일을 읽지 못함: {PARAMS_FILE} ({e})") from e
    if not isinstance(data, dict):
        raise HarnessError(f"채점 조절값 파일이 객체가 아님: {PARAMS_FILE}")
    return data


class _Params:
    """숨은 테스트 계획의 조절값 (`grading/grader-params.json`, 키 = manifest harness_params 이름).
    환경 변수 `GRADER_<이름 대문자>` 가 있으면 그것이 이긴다 (재현 실험용 — 예: GRADER_QUERY_DELAY_MS=0)."""

    def raw(self, name: str) -> Any:
        """값 원문 — 환경 변수 → 파일 순. 없으면 None."""
        env = os.environ.get(f"GRADER_{name.upper()}", "").strip()
        if env:
            return env
        v = _file().get(name)
        return None if v is None or (isinstance(v, str) and not v.strip()) else v

    def has(self, name: str) -> bool:
        return self.raw(name) is not None

    def int(self, name: str, fallback: int) -> int:
        v = self.raw(name)
        if v is None:
            return fallback
        try:
            return int(str(v).strip().replace("_", ""))
        except ValueError:
            raise HarnessError(f"채점 조절값 {name} 이 정수가 아님: {v!r}") from None

    def float(self, name: str, fallback: float) -> float:
        v = self.raw(name)
        if v is None:
            return fallback
        try:
            return float(str(v).strip().replace("_", ""))
        except ValueError:
            raise HarnessError(f"채점 조절값 {name} 이 수가 아님: {v!r}") from None

    def str(self, name: str, fallback: str) -> str:
        v = self.raw(name)
        return fallback if v is None else str(v)

    def int_list(self, name: str) -> list[int]:
        """정수 목록 (manifest kind=int_list — JSON 배열 또는 쉼표로 구분한 글). 없으면 빈 목록."""
        v = self.raw(name)
        if v is None:
            return []
        items = v if isinstance(v, list) else str(v).split(",")
        try:
            return [int(str(x).strip().replace("_", "")) for x in items if str(x).strip()]
        except ValueError:
            raise HarnessError(f"채점 조절값 {name} 이 정수 목록이 아님: {v!r}") from None

    def list(self, name: str, fallback: list[Any]) -> list[Any]:
        v = self.raw(name)
        return v if isinstance(v, list) else fallback


params = _Params()

# 운영 조건 조절값 → 앱 설정(app/config.py Settings 필드 — 환경 변수는 대문자). manifest harness_params[].config_keys 와 같아야 한다
# (tests/starter/test_fastapi_template.py 가 대조한다). 하네스가 앱을 import 하기 전에 환경 변수로 넣는다 — 지원자 .env·기본값보다 우선.
OPERATING: dict[str, str] = {
    "pool_size": "db_pool_size",
    "connection_timeout_ms": "db_pool_timeout_s",
    "server_threads": "request_threads",
}


def operating_env() -> dict[str, str]:
    """계획에 있는 운영 조건 → 앱 설정 환경 변수. pool_size 는 최대 연결 수(Hikari maximum-pool-size 와 같은 뜻)라 넘침(overflow)을 0 으로."""
    env: dict[str, str] = {}
    if params.has("pool_size"):
        env["DB_POOL_SIZE"] = str(params.int("pool_size", 0))
        env["DB_MAX_OVERFLOW"] = "0"
    if params.has("connection_timeout_ms"):
        env["DB_POOL_TIMEOUT_S"] = str(params.int("connection_timeout_ms", 0) / 1000)
    if params.has("server_threads"):
        env["REQUEST_THREADS"] = str(params.int("server_threads", 0))
    return env


# ── 시간 한도 (초) ──────────────────────────────────────────────────────


def _request_timeout() -> float:
    """요청 하나 한도. 정하지 않으면 30초와 (연결 대기 한도 × 2 + 5초) 중 긴 쪽 — 연결을 못 얻은 요청이 앱의 오류 응답으로
    끝나는 것을 보려면 클라이언트가 그보다 오래 기다려야 한다 (Java 템플릿과 같은 계산)."""
    if params.has("request_timeout_s"):
        return float(params.int("request_timeout_s", 30))
    return max(30.0, params.int("connection_timeout_ms", 0) * 2 / 1000 + 5)


REQUEST_TIMEOUT: float = _request_timeout()
# HTTP 클라이언트 한도 — 측정 한도(REQUEST_TIMEOUT)는 Burst 가 잰다. 클라이언트까지 짧으면 재지 않는 요청(데우기·조회)도 흔들린다
CLIENT_TIMEOUT: float = max(30.0, REQUEST_TIMEOUT)
# 비동기 설계(이벤트·BackgroundTasks)를 공정하게 보려고 결과가 나타날 때까지 기다리는 최대 시간
AWAIT_TIMEOUT: float = params.int("await_timeout_ms", 5000) / 1000


# ── 실패 사유·진단 ──────────────────────────────────────────────────────


def tag(code: str) -> str:
    return f"[reason:{code}]"


def reason(code: str, description: str) -> str:
    """단언 메시지 — `assert 값 == 기대, reason("record_missing", f"기록 1건 {i}")`. 코드는 manifest failure_reasons 안의 것만."""
    return f"{tag(code)} {description}"


def diag(message: str, *args: object) -> None:
    """진단 한 줄을 표준 출력으로 (판정에는 쓰지 않는다). args 가 있으면 `message % args`. 앞에 `[grader]` 를 붙인다 (이미 있으면 그대로)."""
    text = message % args if args else message
    print(text if text.startswith("[grader]") else "[grader] " + text, flush=True)


# ── 케이스 경계 ─────────────────────────────────────────────────────────
# pytest 는 테스트마다 PYTEST_CURRENT_TEST 를 바꾼다. 하네스 호출(요청·주입·지연 설정)이 새 테스트에서 처음 불리면 앞 테스트가 남긴
# 주입을 지우고 서버가 빌 때까지 기다린다 — 케이스가 앞 케이스의 남은 요청(교착 등)에 막히지 않게 (Java GraderSettle 과 같은 자리).

_last_case: list[str] = []
_on_new_case: list[Callable[[], None]] = []
_case_lock = threading.RLock()


def on_new_case(fn: Callable[[], None]) -> None:
    _on_new_case.append(fn)


def case_boundary() -> None:
    """지금 테스트가 앞 하네스 호출의 테스트와 다르면 등록된 정리를 돈다 (pytest 밖이면 아무것도 안 함). 스레드 여럿이 불러도 한 번."""
    current = os.environ.get("PYTEST_CURRENT_TEST")
    if not current:
        return
    key = current.rsplit(" (", 1)[0]
    with _case_lock:
        if _last_case and _last_case[0] == key:
            return
        first = not _last_case
        _last_case[:] = [key]
        if not first:
            for fn in _on_new_case:
                fn()
