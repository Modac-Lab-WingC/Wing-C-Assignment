from __future__ import annotations

from fastapi.testclient import TestClient


def test_출고완료로_변경(client: TestClient) -> None:
    r = client.patch(
        "/deliveries/1/status", headers={"X-Actor": "ops-kim"}, json={"status": "SHIPPED"}
    )
    assert r.status_code == 200


def test_규칙_위반은_409(client: TestClient) -> None:
    r = client.patch(
        "/deliveries/1/status", headers={"X-Actor": "ops-kim"}, json={"status": "CREATED"}
    )
    assert r.status_code == 409
