"""채점 테스트 공통: 공개 HTTP 계약으로만 확인한다. 배송 건 id 는 101 이후(채점용 시드)만 쓴다."""

from __future__ import annotations

import os
import time
from datetime import UTC, datetime
from typing import Any

import httpx

REQUEST_TIMEOUT_S = 30.0
# 비동기(이벤트·아웃박스·BackgroundTasks) 설계도 공정하게 보려고 감사 기록이 나타날 때까지 기다리는 최대 시간.
AUDIT_WAIT_S = 5.0


def log(line: str) -> None:
    print(line, flush=True)
    path = os.environ.get("GRADER_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")


class GraderHttp:
    def __init__(self, base_url: str) -> None:
        self.client = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(REQUEST_TIMEOUT_S, connect=5.0),
            limits=httpx.Limits(max_connections=128, max_keepalive_connections=64),
        )

    def close(self) -> None:
        self.client.close()

    def patch_status(self, delivery_id: int, status: str, actor: str) -> httpx.Response:
        return self.client.patch(
            f"/deliveries/{delivery_id}/status",
            headers={"Content-Type": "application/json", "X-Actor": actor},
            content=f'{{"status":"{status}"}}',
        )

    def audits(self, delivery_id: int) -> list[dict[str, Any]]:
        r = self.client.get(f"/deliveries/{delivery_id}/audits")
        assert r.status_code == 200, f"GET /deliveries/{delivery_id}/audits → {r.status_code}"
        data = r.json()
        assert isinstance(data, list), (
            f"GET /deliveries/{delivery_id}/audits 는 배열이어야 한다: {data!r}"
        )
        return data

    def await_audits(self, delivery_id: int, at_least: int) -> list[dict[str, Any]]:
        """감사 기록이 최소 at_least 건 보일 때까지(최대 AUDIT_WAIT_S) 기다렸다가 돌려준다."""
        deadline = time.monotonic() + AUDIT_WAIT_S
        items = self.audits(delivery_id)
        while len(items) < at_least and time.monotonic() < deadline:
            time.sleep(0.05)
            items = self.audits(delivery_id)
        return items


def parse_time(value: Any) -> datetime | None:
    """createdAt 을 비교용으로 읽는다. 시간대가 없으면 UTC 로 본다. 알 수 없는 형식이면 None."""
    if value is None:
        return None
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return t if t.tzinfo is not None else t.replace(tzinfo=UTC)
