"""결정 6 — 데이터 직군 인터뷰의 ⑧ 마무리가 재료 인터페이스를 만들어 공통 과제 행(common_task.interface)에 둔다. 가짜 LLM·가상 데이터.

생성기(TaskMaker)는 가짜이고, 기능형 재료 정리·인터페이스 초안은 가짜 LLM 으로 실제 프롬프트 조립을 거친다."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from task_spec.api.app import create_app
from task_spec.interview.interface import (
    FLAG_INTERFACE,
    FLAG_INTERFACE_FAILED,
    FLAG_INTERFACE_SPEC,
    INTERFACE_PROMPT,
)
from task_spec.llm.backend import Completion
from task_spec.schemas import MaterialInterface, PublicIncident
from task_spec.spec.company_incidents import content_sha256
from task_spec.spec.store import InMemoryCommonStore
from task_spec.starter.interface import FLAG_NO_INTERFACE
from tests.api.conftest import make_settings
from tests.interview.conftest import Session, make_service
from tests.interview.test_interface import GOOD, PUBLIC
from tests.interview.test_sources import AT, Env, choose, env  # noqa: F401 — env 픽스처
from tests.interview.test_task import (  # noqa: F401 — task_session 픽스처
    SELECTED,
    FakeTaskMaker,
    confirmed,
    generated,
    task_session,
)


def data_seed_output() -> str:
    """데이터 템플릿 사유를 고른 인터뷰 재료 (가상 — 공개 데이터 재료 칸을 빌림)."""
    assert PUBLIC.feature is not None
    update = {"harness": [], "reviewed": True, "reasons": ["rerun_not_idempotent"]}
    return PUBLIC.feature.model_copy(update=update).model_dump_json()


@pytest.fixture
async def data_session(tmp_path: Path, detectors) -> Any:
    maker = FakeTaskMaker()
    common = InMemoryCommonStore()
    service, backend, store, postings, clock = make_service(
        tmp_path, detectors, tasks=maker, common_store=common
    )
    postings.sub = "data.eng"
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield Session(client, backend, service, store, postings, tmp_path, clock), maker, common


async def _generate(session: Session, *outputs: str) -> dict[str, Any]:
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(*(Completion(o) for o in [data_seed_output(), *outputs]))
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "task_review", body.get("generation")
    return body


def _row(common: InMemoryCommonStore, spec: dict[str, Any]) -> dict[str, Any]:
    return next(r for r in common.rows if r["id"] == spec["common_task"]["task_id"])


async def test_data_interview_saves_the_material_interface_with_the_common_task(
    data_session,
) -> None:
    session, _, common = data_session
    body = await _generate(session, json.dumps(GOOD, ensure_ascii=False))
    spec = body["spec"]
    assert spec["template_id"] == "data/python-duckdb"
    coding = PublicIncident.model_validate(spec["coding_incident"])
    iface = _row(common, spec)["interface"]
    assert isinstance(iface, MaterialInterface) and iface.incident_id == coding.incident_id
    assert [f.path for f in iface.files] == [g["path"] for g in GOOD["files"]]
    assert await common.interface(spec["common_task"]["task_id"]) == iface
    # ⑧·빌드 승인 확인용 요약이 '인터페이스 없음' 대신
    for flags in (spec["review_flags"], spec["common_task"]["review_flags"]):
        assert any(f.startswith(FLAG_INTERFACE) for f in flags) and FLAG_NO_INTERFACE not in flags
    assert any(p["prompt"] == f"{INTERFACE_PROMPT}@1" for p in spec["generation_provenance"])
    # 인터페이스 프롬프트에는 가명화한 재료·명세만 (원문 회사명 없음)
    prompt = session.backend.prompts[-1]
    assert "{raw}/{date}/" in prompt and "가상테크" not in prompt


async def test_without_an_interface_the_old_flag_stays(data_session) -> None:
    """두 번 다 검사에 걸리면 저장하지 않고 '인터페이스 없음' 에 실패 표시를 더한다 (막지 않는다)."""
    session, _, common = data_session
    bad = copy.deepcopy(GOOD)
    bad["files"][0]["path"] = "{raw}/*.jsonl"
    body = await _generate(session, *[json.dumps(bad, ensure_ascii=False)] * 2)
    spec = body["spec"]
    assert _row(common, spec)["interface"] is None
    assert (
        FLAG_NO_INTERFACE in spec["review_flags"] and FLAG_INTERFACE_FAILED in spec["review_flags"]
    )


async def test_revising_the_task_keeps_the_interface(data_session) -> None:
    session, _, common = data_session
    spec = (await _generate(session, json.dumps(GOOD, ensure_ascii=False)))["spec"]
    task = {**spec["common_task"], "scenario": "가상 매장의 하루 매출 요약이 어긋난다는 문의"}
    response = await session.post("revise", target="common", note="상황 수정", task=task)
    assert response.status_code == 200, response.text
    edited = response.json()["spec"]["common_task"]
    assert edited["task_id"] != spec["common_task"]["task_id"]
    assert _row(common, {"common_task": edited})["interface"] == _row(common, spec)["interface"]


async def test_backend_interviews_do_not_call_the_interface_prompt(
    task_session,  # noqa: F811
) -> None:
    """데이터가 아닌 직군은 인터페이스를 만들지 않는다 (프롬프트 CURRENT 가 있어도)."""
    session, _, common = task_session
    spec = (await generated(session))["spec"]
    assert not any("{raw}/{date}/" in p for p in session.backend.prompts)
    assert not any(p["prompt"].startswith(INTERFACE_PROMPT) for p in spec["generation_provenance"])
    assert _row(common, spec)["interface"] is None


async def test_revising_the_task_recomputes_the_spec_flags(data_session) -> None:
    """반박 검토 M2: 인터페이스는 글 고치기로 바뀌지 않지만, 고친 공개 요구가 인터페이스에 없는 형식·칸 이름을 쓰면 표시한다 (고치면 사라짐)."""
    session, _, _ = data_session
    spec = (await _generate(session, json.dumps(GOOD, ensure_ascii=False)))["spec"]
    task = {
        **spec["common_task"],
        "requirements": [{"req_id": "r1", "text": "매장별 sale_count 를 csv 로 기록한다"}],
    }
    response = await session.post("revise", target="common", note="요구 추가", task=task)
    assert response.status_code == 200, response.text
    body = response.json()["spec"]
    for flags in (body["review_flags"], body["common_task"]["review_flags"]):
        assert any(f.startswith(FLAG_INTERFACE_SPEC) and "CSV·sale_count" in f for f in flags)
    task = {
        **body["common_task"],
        "requirements": [{"req_id": "r1", "text": "매장별 total_amount 를 parquet 로 기록한다"}],
    }
    response = await session.post("revise", target="common", note="요구 고침", task=task)
    assert response.status_code == 200, response.text
    body = response.json()["spec"]
    assert not any(f.startswith(FLAG_INTERFACE_SPEC) for f in body["review_flags"])
    assert any(f.startswith(FLAG_INTERFACE) for f in body["review_flags"])


# ── 공유 승인된 회사 사례를 다시 쓴 공고 (반박 검토 H1) ─────────────────────────────

FOREIGN = "[PRODUCT_3]"  # 재료를 등록한 인터뷰의 토큰 — 이 인터뷰 대응표에는 없다


async def _shared_data_case(e: Env, suffix: str, **update: Any) -> PublicIncident:
    assert PUBLIC.feature is not None
    feature = PUBLIC.feature.model_copy(
        # harness=[] — 회사 재료는 인터뷰 LLM 재료 꼴 (필수 조절값 없음을 적는다, feature_unfit_reason)
        update={
            "business_need": f"{FOREIGN} 매장의 하루 매출을 요약하는 배치를 만든다",
            "harness": [],
        }
    )
    inc = PUBLIC.model_copy(
        update={
            "incident_id": f"co:data.eng:{suffix}",
            "title": f"가상 회사 사례 {suffix}",
            "feature": feature,
            **update,
        }
    )
    await e.incidents.submit("가상테크", inc, source={"kind": "manual"}, created_by="가상 등록자")
    await e.incidents.decide(
        inc.incident_id, content_sha256(inc), "shared", "가상 승인자", AT, None
    )
    return inc


async def _company_generate(
    e: Env, inc: PublicIncident, *outputs: str
) -> tuple[dict[str, Any], list[str]]:
    s = e.session
    s.postings.sub = "data.eng"
    await s.start()
    chosen = await choose(s, "company", inc.incident_id)
    assert chosen.status_code == 200, chosen.text
    confirmed = await s.post("incident/confirm", incident=chosen.json()["incident_draft"])
    assert confirmed.status_code == 200, confirmed.text
    assert (await s.post("competencies", competency_ids=SELECTED)).status_code == 200
    calls = len(s.backend.prompts)
    s.backend.push(*(Completion(o) for o in outputs))
    body = (await s.generate(competency_ids=SELECTED)).json()
    assert body["stage"] == "task_review", body.get("generation")
    return body["spec"], list(s.backend.prompts[calls:])


async def test_a_shared_company_material_is_sent_with_its_own_tokens(env: Env) -> None:  # noqa: F811
    """재료 분석·함정 틀과 같은 길 — 등록 인터뷰의 토큰은 그 재료에 있던 토큰이라 통과한다 (예전: 이 인터뷰 대응표만 봐 늘 실패)."""
    inc = await _shared_data_case(env, "sales-a")
    spec, sent = await _company_generate(env, inc, json.dumps(GOOD, ensure_ascii=False))
    assert len(sent) == 1 and FOREIGN in sent[0] and "{raw}/{date}/" in sent[0]
    row = _row(env.common, spec)
    assert row["interface"] is not None and row["interface"].incident_id == inc.incident_id
    assert FLAG_INTERFACE_FAILED not in spec["review_flags"]


async def test_a_shared_material_with_a_link_is_not_sent(env: Env) -> None:  # noqa: F811
    """등록 규칙(LLM 입력 칸의 연락처·링크)으로 다시 본다 — 걸리면 보내지 않고 실패 표시만 (과제는 만든다)."""
    inc = await _shared_data_case(
        env, "sales-b", root_cause="원인 설명은 https://example.com/postmortem 참고"
    )
    spec, sent = await _company_generate(env, inc)
    assert sent == [] and FLAG_INTERFACE_FAILED in spec["review_flags"]
    assert _row(env.common, spec)["interface"] is None


async def test_an_unexpected_interface_error_does_not_fail_the_task(data_session) -> None:
    """반박 검토 2차 1: 선택 단계 — 래퍼가 다시 시도하지 않는 오류(4xx 등)도 마무리를 실패시키지 않고 실패 표시만 남긴다."""
    session, _, common = data_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(data_seed_output()), RuntimeError("BadRequestError"))
    body = (await session.generate(competency_ids=SELECTED)).json()
    assert body["stage"] == "task_review", body.get("generation")
    assert FLAG_INTERFACE_FAILED in body["spec"]["review_flags"]
    assert _row(common, body["spec"])["interface"] is None
