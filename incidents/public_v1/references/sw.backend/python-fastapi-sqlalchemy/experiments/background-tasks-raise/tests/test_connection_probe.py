"""예외를 던지면 BackgroundTasks 가 버려지는지 확인 (규칙 위반 요청에 기록이 생기지 않음)."""

from __future__ import annotations

import time

from app.audit import connection_probe
from fastapi.testclient import TestClient


def test_규칙_위반이면_작업이_버려진다(client: TestClient) -> None:
    connection_probe.OBSERVATIONS.clear()
    r = client.patch(
        "/deliveries/51/status", headers={"X-Actor": "probe"}, json={"status": "CREATED"}
    )
    assert r.status_code == 409
    time.sleep(0.5)
    assert connection_probe.OBSERVATIONS == []
    assert client.get("/deliveries/51/audits").json() == []
