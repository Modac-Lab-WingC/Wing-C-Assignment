from __future__ import annotations

from fastapi.testclient import TestClient


def change(client: TestClient, delivery_id: int, status: str):  # noqa: ANN201
    return client.patch(
        f"/deliveries/{delivery_id}/status", headers={"X-Actor": "ops-kim"}, json={"status": status}
    )


def test_성공한_변경은_감사_기록_1건_SUCCESS(client: TestClient) -> None:
    assert change(client, 10, "SHIPPED").status_code == 200
    audits = client.get("/deliveries/10/audits").json()
    assert len(audits) == 1
    assert audits[0]["result"] == "SUCCESS"
    assert audits[0]["fromStatus"] == "READY"
    assert audits[0]["actor"] == "ops-kim"


def test_규칙_위반은_409_이고_감사_기록_1건_FAILURE(client: TestClient) -> None:
    assert change(client, 11, "CREATED").status_code == 409
    audits = client.get("/deliveries/11/audits").json()
    assert len(audits) == 1
    assert audits[0]["result"] == "FAILURE"
    assert audits[0]["toStatus"] == "CREATED"


def test_최신순_조회(client: TestClient) -> None:
    assert change(client, 12, "SHIPPED").status_code == 200
    assert change(client, 12, "DELIVERED").status_code == 200
    assert change(client, 12, "CANCELED").status_code == 409
    audits = client.get("/deliveries/12/audits").json()
    assert [a["toStatus"] for a in audits] == ["CANCELED", "DELIVERED", "SHIPPED"]
