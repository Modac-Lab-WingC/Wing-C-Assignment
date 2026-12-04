"""요청 1건만 보내고, 감사 기록용 새 세션 안에서 풀이 빌려 준 커넥션 수를 본다 (= 그 요청이 동시에 쥔 수)."""

from __future__ import annotations

from app.audit import connection_probe
from fastapi.testclient import TestClient

EXPECTED_INSIDE_NEW_SESSION = {"success": 2, "failure": 2}


def run(client: TestClient, delivery_id: int, target: str, expected_status: int) -> list[str]:
    connection_probe.OBSERVATIONS.clear()
    r = client.patch(
        f"/deliveries/{delivery_id}/status", headers={"X-Actor": "probe"}, json={"status": target}
    )
    assert r.status_code == expected_status
    print(*connection_probe.OBSERVATIONS, sep="\n")
    return list(connection_probe.OBSERVATIONS)


def test_성공(client: TestClient) -> None:
    obs = run(client, 50, "SHIPPED", 200)
    n = EXPECTED_INSIDE_NEW_SESSION["success"]
    assert any(
        "inside new audit session" in o and o.endswith(f"pool_checked_out={n}") for o in obs
    ), obs


def test_규칙_위반(client: TestClient) -> None:
    obs = run(client, 51, "CREATED", 409)
    n = EXPECTED_INSIDE_NEW_SESSION["failure"]
    assert any(
        "inside new audit session" in o and o.endswith(f"pool_checked_out={n}") for o in obs
    ), obs
