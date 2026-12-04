"""실험용: 그 시점에 풀에서 빌려 간 커넥션 수를 남긴다 (요청 1건만 보낼 때 = 그 요청이 쥔 수)."""

from __future__ import annotations

from app.db import engine

OBSERVATIONS: list[str] = []


def observe(where: str) -> None:
    line = f"[probe] {where}: pool_checked_out={engine.pool.checkedout()}"
    OBSERVATIONS.append(line)
    print(line)
