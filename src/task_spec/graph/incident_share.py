"""회사 결정적 사건 공유 승인 그래프 [확정: 2026-11-19 사용자] — 빌드 승인 그래프(graph/build_approval.py)를 본뜬다.

    incident_share(interrupt) ─ approved → finalize_share → END
                              └ rejected → reject_share   → END

- thread 는 (사례, 내용 지문)마다 하나 — `thread_id(rec)`. 사례 내용은 등록 뒤 바뀌지 않지만, 지문을 붙여 다른 내용에 결정이
  적용되지 않게 한다. resume 하면 노드가 처음부터 다시 돌며 저장소의 지금 상태를 보고, 이미 결정·보관됐으면 stale 로 끝낸다.
- 승인은 interrupt 로만 (불변식 9). 잘못된 결정 값(반려 사유 없음 등)이면 사유를 붙여 다시 interrupt 한다.
- interrupt() 앞에는 부작용을 두지 않는다 (저장소 읽기·탐지만).
- 대기 내용에 사례 본문을 싣지 않는다 — 체크포인트에 회사 사례 사본을 두지 않는다 (화면은 GET /incidents/{id} 로 본다).
  대신 가명화와 같은 로컬 탐지기로 사람 이름·회사·제품 등으로 보이는 표현을 칸별로 센 것만 싣는다 (값은 싣지 않음).
"""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from pydantic import ValidationError

from task_spec.interview.task import reuse_fit
from task_spec.schemas import IncidentShareDecision, IncidentShareState, PublicIncident
from task_spec.spec.company_incidents import (
    CompanyIncident,
    CompanyIncidentRepo,
    Detect,
    reask_hint,
    scan_incident,
)
from task_spec.spec.material_rules import (
    FLAG_INCIDENT_CHECK,
    FLAG_MATERIAL_CHECK,
    content_flags,
    structure_flags,
)
from task_spec.starter.templates import select_template, sub_templates

Route = Literal["finalize_share", "reject_share", "__end__"]
_END: Literal["__end__"] = "__end__"  # langgraph END (str 로만 알려져 있어 타입을 좁힌다)


def thread_id(rec: CompanyIncident) -> str:
    return f"incident-{rec.incident_id.replace(':', '-')}-{rec.content_sha256[:12]}"


def _summarize(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, e['loc'])) or 'decision'}: {e['msg']}" for e in exc.errors()
    )[:300]


FLAG_SHARE_UNFIT = (
    FLAG_MATERIAL_CHECK
    + "기능형 재료를 코딩 환경에 맞출 수 없음 — {reason}. 공유해도 기능형 과제에는 고르지 않음"
    " (사례형 과제에는 씀)"
)
FLAG_SHARE_FITTED = (
    FLAG_MATERIAL_CHECK
    + "다시 쓸 때 코드가 사본에 고칠 곳 {n}건 (등록 재료는 그대로, 과제 검토 표시에 내용)"
)
# 재등록본의 공유 승인 — 옛 사례 보관은 자동이 아니다 (#367). 옛 사례를 쓰던 공고의 과제를 바꿀지는 사람이 정하므로 표시만 한다.
# 머리말은 '사례 점검:' — Wing 공유 승인 화면은 칸 점검 머리말(사례 점검·재료 점검)이 없는 표시를 개인정보 탐지 개수로 센다
# (admin-fe incident-share-panel)
FLAG_SHARE_REPLACES = FLAG_INCIDENT_CHECK + (
    "재등록본 — 옛 사례 {old} 를 대체함. 공유 승인 뒤 옛 사례를 보관(POST /incidents/{old}/retire)해야 함 — "
    "자동으로 보관하지 않음 (보관 전에는 옛 사례도 계속 고를 수 있고, 옛 사례로 만든 과제는 그대로)"
)


def replaces_flags(source: dict[str, Any]) -> list[str]:
    """재등록본(source.from)이면 옛 사례 보관 안내 — 아니면 없음."""
    old = source.get("from")
    return [FLAG_SHARE_REPLACES.format(old=old)] if old else []


def share_checks(incident: PublicIncident, source_kind: str | None = None) -> list[str]:
    """공유 대기 칸 점검 — 개수만 (quote=False). 기능형 재료는 그 직군 템플릿이 시험할 수 있을 때만 재료 칸·구조 점검(#352 M13)을
    본다 — 쓰지 않는 재료 칸에는 표시를 내지 않는다 (#352 M5). 구조는 원 재료로 본다 (함정 틀은 다시 쓸 때 공고마다 정한다).
    다시 쓸 때의 템플릿 맞춤(fit_seed_to_template) 판정도 싣는다 — 고칠 수 없으면 사유와 재료 다시 묻기, 고칠 수 있으면 개수만 (고친
    내용은 재료 낱말이라 대기 내용에 싣지 않는다). 막지 않는다 — 기능형으로 못 쓰는 사례도 사례형 과제에는 쓴다.
    템플릿은 재료가 적은 것(`templates`) 중 그 직군 스택의 첫째 (#374 D1 — FastAPI 인터뷰로 모은 재료는 FastAPI 로 본다), 없으면 직군 기본."""
    listed = [t for t in sub_templates(incident.sub) if t in incident.templates]
    template = select_template(incident.sub, template_id=listed[0] if listed else None)
    if (
        template is None
        or incident.feature is None
        or template.manifest.template_id not in incident.templates
    ):
        return content_flags(incident, quote=False, material=False)
    flags = [
        *content_flags(incident, quote=False),
        *structure_flags(incident.feature, template.manifest, quote=False),
    ]
    fit = reuse_fit(incident, template.manifest)
    if isinstance(fit, str):
        hint = reask_hint(incident.incident_id, source_kind)
        flags.append(FLAG_SHARE_UNFIT.format(reason=fit) + (f" · {hint}" if hint else ""))
    elif fit[1]:
        flags.append(FLAG_SHARE_FITTED.format(n=len(fit[1])))
    return flags


def incident_share_graph(
    store: CompanyIncidentRepo,
    checkpointer: BaseCheckpointSaver,
    *,
    detect: Detect | None = None,  # None = 가명화와 같은 로컬 탐지기 (테스트는 가짜)
) -> CompiledStateGraph:
    async def incident_share(state: IncidentShareState) -> Command[Route]:
        rec = await store.get(state.incident_id)
        if rec is None or rec.status != "pending" or rec.content_sha256 != state.content_sha256:
            return Command(
                update={"result": "stale"}, goto=_END
            )  # 이미 결정·보관됨 — 이 thread 는 낡았다
        found = await asyncio.to_thread(scan_incident, rec.incident, detect)
        payload: dict[str, Any] = {
            "incident_id": rec.incident_id,
            "company_id": rec.company_id,
            "sub": rec.sub,
            "source": str(rec.source.get("kind", "manual")),
            "content_sha256": rec.content_sha256,
            # 개인정보 개수 + 칸 내용 점검 (#351) — 공유하면 같은 회사 다른 공고가 이 사례·재료로 과제를 만든다. 막지 않는다.
            # 점검 문장도 개수·칸 이름만 (quote=False) — 대기 내용은 체크포인트에 남고 손 등록 사례는 가명화 전이다
            "flags": [
                *(f.text() for f in found),
                *share_checks(rec.incident, rec.source.get("kind")),
                *replaces_flags(rec.source),
            ],
            "error": state.error,
        }
        while True:
            raw = interrupt(payload)
            try:
                decision = IncidentShareDecision.model_validate(raw)
            except ValidationError as exc:
                payload = {**payload, "error": _summarize(exc)}
                continue
            break
        goto: Route = "finalize_share" if decision.status == "approved" else "reject_share"
        return Command(update={"decision": decision, "error": None}, goto=goto)

    async def finalize_share(state: IncidentShareState) -> dict[str, Any]:
        d = state.decision
        assert d is not None
        ok = await store.decide(
            state.incident_id, state.content_sha256, "shared", d.reviewer, d.at, d.comment
        )
        return {"result": "shared" if ok else "stale"}

    async def reject_share(state: IncidentShareState) -> dict[str, Any]:
        d = state.decision
        assert d is not None
        ok = await store.decide(
            state.incident_id, state.content_sha256, "rejected", d.reviewer, d.at, d.comment
        )
        return {"result": "rejected" if ok else "stale"}

    g = StateGraph(IncidentShareState)
    g.add_node("incident_share", incident_share)
    g.add_node("finalize_share", finalize_share)
    g.add_node("reject_share", reject_share)
    g.add_edge(START, "incident_share")
    g.add_edge("finalize_share", END)
    g.add_edge("reject_share", END)
    return g.compile(checkpointer=checkpointer)
