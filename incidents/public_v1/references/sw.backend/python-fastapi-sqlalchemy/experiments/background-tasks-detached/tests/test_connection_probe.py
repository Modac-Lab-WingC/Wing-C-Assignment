"""요청 1건만 보내고, 백그라운드 감사 기록 세션 안에서 풀이 빌려 준 커넥션 수를 본다."""

from __future__ import annotations

from app.audit import connection_probe
from fastapi.testclient import TestClient


def test_성공_때_백그라운드_기록은_커넥션_1개(client: TestClient) -> None:
    connection_probe.OBSERVATIONS.clear()
    r = client.patch(
        "/deliveries/50/status", headers={"X-Actor": "probe"}, json={"status": "SHIPPED"}
    )
    assert r.status_code == 200
    assert r.json() == {"id": 50, "trackingNo": "HG00000050", "status": "SHIPPED"}
    print(*connection_probe.OBSERVATIONS, sep="\n")
    assert connection_probe.OBSERVATIONS == ["[probe] inside new audit session: pool_checked_out=1"]
