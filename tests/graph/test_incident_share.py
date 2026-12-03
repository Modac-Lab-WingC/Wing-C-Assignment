"""회사 사례 공유 승인 그래프 [확정: 2026-11-19 사용자] — interrupt 로만 승인 (불변식 9). InMemorySaver, 가상 데이터만."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from task_spec.graph import make_checkpointer
from task_spec.graph.incident_share import incident_share_graph, thread_id
from task_spec.schemas import IncidentShareState
from task_spec.spec.company_incidents import CompanyIncident, InMemoryCompanyIncidents
from tests.spec.test_company_incidents import _company_incident

AT = datetime(2026, 11, 19, tzinfo=UTC).isoformat()


def _detect(text: str) -> list[str]:
    return ["PERSON"] if "가상 담당자" in text else []


@pytest.fixture
async def setup() -> AsyncIterator[tuple[CompiledStateGraph, InMemoryCompanyIncidents]]:
    store = InMemoryCompanyIncidents()
    async with make_checkpointer(kind="memory") as cp:
        yield incident_share_graph(store, cp, detect=_detect), store


async def _pending(store: InMemoryCompanyIncidents) -> CompanyIncident:
    inc = _company_incident("aaaa00000001").model_copy(update={"symptom": "가상 담당자가 본 증상"})
    return await store.submit("가상회사", inc, source={"kind": "manual"}, created_by="x")


async def _start(graph: CompiledStateGraph, rec: CompanyIncident) -> tuple[RunnableConfig, Any]:
    cfg: RunnableConfig = {"configurable": {"thread_id": thread_id(rec)}}
    state = IncidentShareState(incident_id=rec.incident_id, content_sha256=rec.content_sha256)
    await graph.ainvoke(state.model_dump(), cfg)
    snap = await graph.aget_state(cfg)
    return cfg, snap.tasks[0].interrupts[0].value


def _decision(status: str, comment: str | None = None) -> dict[str, Any]:
    return {"status": status, "reviewer": "승인자-가상", "at": AT, "comment": comment}


async def test_approve_shares_and_payload_has_no_incident_text(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    graph, store = setup
    rec = await _pending(store)
    cfg, payload = await _start(graph, rec)
    # 개인정보 개수 + 칸 점검 — 가상 재료는 공개 재료를 빌렸다: 바꿀 것에 재료 금지어가 든 표면(M1)을 표시한다. 걸린 낱말은 싣지
    # 않고 개수만. 재료는 템플릿에 그대로 맞아 맞춤 표시가 없다
    assert payload["flags"] == [
        "symptom: 사람 이름으로 보이는 표현 1곳",
        "사례 점검: 생성 입력에서 제외한 표면 — 1개. '원래 → 바꿀 것' 꼴만 사용, 원인 용어·조치는 표면에 기재하지 않음",
    ]
    assert "가상 담당자" not in json.dumps(
        payload, ensure_ascii=False
    )  # 체크포인트에 본문 사본 없음
    out = await graph.ainvoke(Command(resume=_decision("approved")), cfg)
    assert out["result"] == "shared"
    got = await store.get(rec.incident_id)
    assert got is not None and (got.status, got.decided_by) == ("shared", "승인자-가상")


async def test_reject_needs_reason_then_rejects(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    graph, store = setup
    rec = await _pending(store)
    cfg, _ = await _start(graph, rec)
    await graph.ainvoke(Command(resume=_decision("rejected")), cfg)  # 사유 없음 → 다시 기다림
    snap = await graph.aget_state(cfg)
    assert "comment" in snap.tasks[0].interrupts[0].value["error"]
    assert (await store.get(rec.incident_id)).status == "pending"  # type: ignore[union-attr]
    out = await graph.ainvoke(Command(resume=_decision("rejected", "직원 이름이 남아 있음")), cfg)
    assert out["result"] == "rejected"
    got = await store.get(rec.incident_id)
    assert got is not None and (got.status, got.decision_comment) == (
        "rejected",
        "직원 이름이 남아 있음",
    )


async def test_retired_while_waiting_is_stale(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    graph, store = setup
    rec = await _pending(store)
    cfg, _ = await _start(graph, rec)
    assert await store.retire(rec.incident_id, "r", datetime.now(UTC), "등록 취소")
    out = await graph.ainvoke(Command(resume=_decision("approved")), cfg)
    assert out["result"] == "stale"
    assert (await store.get(rec.incident_id)).status == "retired"  # type: ignore[union-attr]


async def test_pending_content_checks_carry_counts_not_case_text(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    """#351: 공유 대기 내용에 칸 내용 점검(README 규칙)을 싣는다 — 공유하면 같은 회사 다른 공고가 이 사례로 과제를 만든다.
    대기 내용은 체크포인트에 남으므로 걸린 낱말은 싣지 않고 개수·칸 이름만."""
    from task_spec.spec.material_rules import FLAG_INCIDENT_CHECK

    graph, store = setup
    base = _company_incident("aaaa00000002")
    leaky = base.model_copy(
        update={
            "hidden_terms": ["가상원인용어"],
            "symptom": f"{base.symptom} 가상원인용어",
            "accepted_fixes": ["태그 없이 적은 조치"],
        }
    )
    rec = await store.submit("가상회사", leaky, source={"kind": "interview"}, created_by="x")
    _, payload = await _start(graph, rec)
    checks = [f for f in payload["flags"] if f.startswith(FLAG_INCIDENT_CHECK)]
    assert any("증상에 원인 용어(hidden_terms) 포함 — 1개" in f for f in checks), checks
    assert not any("태그 없음" in f for f in checks)  # 사례 프롬프트 새 판 전까지 끔 (반박 검토 8)
    text = json.dumps(payload, ensure_ascii=False)
    assert "가상원인용어" not in text and "태그 없이 적은 조치" not in text


async def test_pending_shows_whether_the_material_fits_the_template(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    """공유 승인 화면에 다시 쓸 때의 템플릿 맞춤 판정 — 고칠 수 없으면 사유와 재료 다시 묻기(인터뷰 재료면 새 인터뷰도), 고칠 수 있으면
    개수만 (고친 낱말은 대기 내용에 싣지 않는다). 막지 않는다 — 사례형 과제에는 쓴다."""
    from task_spec.graph.incident_share import FLAG_SHARE_FITTED
    from task_spec.spec.material_rules import FLAG_MATERIAL_CHECK

    graph, store = setup
    base = _company_incident("aaaa00000003")
    assert base.feature is not None
    empty = base.model_copy(update={"feature": base.feature.model_copy(update={"reasons": []})})
    rec = await store.submit("가상회사", empty, source={"kind": "interview"}, created_by="x")
    _, payload = await _start(graph, rec)
    [unfit] = [f for f in payload["flags"] if "코딩 환경에 맞출 수 없음" in f]
    assert unfit.startswith(FLAG_MATERIAL_CHECK) and "새 인터뷰" in unfit
    assert f"/incidents/{rec.incident_id}/resubmit" in unfit
    spelled = base.model_copy(
        update={
            "incident_id": "co:sw.backend:aaaa00000004",
            "feature": base.feature.model_copy(update={"reasons": ["POOL-ACQUIRE-TIMEOUT"]}),
        }
    )
    rec2 = await store.submit("가상회사", spelled, source={"kind": "manual"}, created_by="x")
    _, payload2 = await _start(graph, rec2)
    assert FLAG_SHARE_FITTED.format(n=1) in payload2["flags"]
    assert "POOL-ACQUIRE-TIMEOUT" not in json.dumps(payload2, ensure_ascii=False)


async def test_pending_resubmission_says_the_old_case_is_not_retired_automatically(
    setup: tuple[CompiledStateGraph, InMemoryCompanyIncidents],
) -> None:
    """재등록본의 공유 승인 화면 — 옛 사례 보관은 자동이 아니라 표시로 알린다 (#367). 재등록본이 아니면 없다. 재료 다시 묻기 안내에도
    보관 단계가 있다 (안 하면 옛 것과 대체본이 둘 다 공유돼 옛 것이 다시 골릴 수 있다)."""
    from task_spec.graph.incident_share import FLAG_SHARE_REPLACES
    from task_spec.spec.company_incidents import reask_hint
    from task_spec.spec.material_rules import FLAG_INCIDENT_CHECK

    graph, store = setup
    old = await _pending(store)
    _, plain = await _start(graph, old)
    assert not [f for f in plain["flags"] if "재등록본" in f]
    again = _company_incident("aaaa00000005")
    rec = await store.submit(
        "가상회사",
        again,
        source={"kind": "resubmit", "from": old.incident_id, "reason": "가상 사유"},
        created_by="x",
    )
    _, payload = await _start(graph, rec)
    [flag] = [f for f in payload["flags"] if "재등록본" in f]
    assert flag == FLAG_SHARE_REPLACES.format(old=old.incident_id)
    # 칸 점검 머리말 — Wing 은 머리말 없는 공유 표시를 개인정보 탐지 개수로 센다
    assert flag.startswith(FLAG_INCIDENT_CHECK + "재등록본")
    assert f"/incidents/{old.incident_id}/retire" in flag and "가상 사유" not in flag
    for kind in ("interview", "manual", None):
        hint = reask_hint(old.incident_id, kind)
        assert hint is not None and f"/incidents/{old.incident_id}/retire" in hint
