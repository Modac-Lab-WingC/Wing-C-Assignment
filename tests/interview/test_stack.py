"""인터뷰 코딩 스택 고르기 (#374 D1) — 시작할 때 공고 언어로 추천, 사례를 고르기 전에 바꾸기, 고른 스택으로 사례 판정·과제·승인.

FastAPI 템플릿을 적은 공개 재료는 아직 없다 — 그런 재료가 있을 때의 동작은 가상 재료로 본다. 가상 데이터만, LLM 없음.
"""

from __future__ import annotations

from typing import Any

import httpx

from task_spec.schemas import PostingTool
from task_spec.spec.stack import UNUSABLE
from tests.interview.conftest import Session
from tests.interview.test_sources import (  # noqa: F401 — env 픽스처
    PUBLIC_DEFAULT,
    Env,
    approve,
    choose,
    env,
    task_review,
)
from tests.interview.test_task import SELECTED
from tests.spec.test_stack import FASTAPI, FASTAPI_CASE, JAVA, _catalog, _fastapi_material

PYTHON = PostingTool(tool_id="tech:python", label="Python", kind="language", sections=["duties"])
BOTH_CASE = "pub:sw.backend:both-stacks-virtual"


async def _stack(s: Session) -> dict[str, Any]:
    r = await s.client.get(f"/interviews/{s.interview_id}/stack")
    assert r.status_code == 200, r.text
    return r.json()


async def _pick(s: Session, template_id: str) -> httpx.Response:
    return await s.post("stack", template_id=template_id)


async def test_without_a_fastapi_material_java_is_recommended_and_fastapi_is_unusable(
    env: Env,  # noqa: F811
) -> None:
    s = env.session
    started = await s.start()
    assert started["template_id"] == JAVA  # 시작할 때 추천으로 정해 둔다
    body = await _stack(s)
    assert body["template_id"] == JAVA and body["recommended_id"] == JAVA
    assert body["recommendation_reason"] == "공고 언어 없음 — 기본 Java (Spring Boot)"
    assert body["company_counted"] is True
    options = {o["template_id"]: o for o in body["options"]}
    assert list(options) == [JAVA, FASTAPI]
    assert options[JAVA]["usable"] and options[JAVA]["recommended"] and options[JAVA]["default"]
    assert options[JAVA]["materials"] > 0
    assert options[FASTAPI] == {
        "template_id": FASTAPI,
        "label": "Python (FastAPI)",
        "recommended": False,
        "default": False,
        "materials": 0,
        "usable": False,
        "unusable_reason": UNUSABLE,
    }
    refused = await _pick(s, FASTAPI)
    assert refused.status_code == 422 and "고를 수 없습니다" in refused.text
    unknown = await _pick(s, "frontend/react-vite-ts")
    assert unknown.status_code == 422
    # 사례 목록도 예전처럼 Java 로 판정한다
    sources = (await s.client.get(f"/interviews/{s.interview_id}/incident/sources")).json()
    assert sources["template_id"] == JAVA
    assert {p["incident_id"]: p["usable"] for p in sources["public"]}[PUBLIC_DEFAULT]


async def test_a_python_posting_starts_on_fastapi_and_builds_its_task_with_it(env: Env) -> None:  # noqa: F811
    s = env.session
    s.service.public_incidents = _catalog(_fastapi_material())
    s.postings.tools = [PYTHON]
    started = await s.start()
    assert started["template_id"] == FASTAPI
    body = await _stack(s)
    assert body["recommended_id"] == FASTAPI and body["recommendation_reason"] == "공고 언어 Python"
    # 사례 목록은 고른 스택으로 판정 — Java 재료는 고를 수 없다
    sources = (await s.client.get(f"/interviews/{s.interview_id}/incident/sources")).json()
    usable = {p["incident_id"]: p["usable"] for p in sources["public"]}
    assert sources["template_id"] == FASTAPI
    assert usable[FASTAPI_CASE] and not usable[PUBLIC_DEFAULT]
    refused = await choose(s, "public_fixed", PUBLIC_DEFAULT)
    assert refused.status_code == 422 and "고를 수 없습니다" in refused.text
    # 끝까지 — 과제·저장본·승인 모두 FastAPI
    body = await task_review(s, "public_fixed", FASTAPI_CASE)
    spec = body["spec"]
    assert spec["template_id"] == FASTAPI and spec["common_task"]["template_id"] == FASTAPI
    tasks = s.service.tasks
    assert tasks is not None and tasks.calls[-1]["template"] == FASTAPI  # type: ignore[attr-defined]
    preview = (await s.client.get(f"/interviews/{s.interview_id}/competencies")).json()
    assert preview["template_id"] == FASTAPI
    decided = await approve(s)
    assert decided.status_code == 200, decided.text
    stored = await env.common.get(spec["common_task"]["task_id"])
    assert stored is not None and stored.status == "approved"
    assert stored.task.template_id == FASTAPI


async def test_the_stack_is_chosen_before_the_case(env: Env) -> None:  # noqa: F811
    s = env.session
    s.service.public_incidents = _catalog(_fastapi_material())
    await s.start()
    picked = await _pick(s, FASTAPI)
    assert picked.status_code == 200, picked.text
    assert picked.json()["template_id"] == FASTAPI
    revision = s.revision
    again = await _pick(s, FASTAPI)  # 같은 스택을 다시 — 그대로
    assert again.status_code == 200 and s.revision == revision
    assert (await _pick(s, JAVA)).status_code == 200
    # Java 재료를 고른 뒤 FastAPI 로 바꾸면 422 — 사례를 먼저 바꾼다
    chosen = await choose(s, "public_fixed", PUBLIC_DEFAULT)
    assert chosen.status_code == 200, chosen.text
    refused = await _pick(s, FASTAPI)
    assert refused.status_code == 422 and "사례를 먼저 바꿔 주세요" in refused.text
    assert (await s.client.get(f"/interviews/{s.interview_id}")).json()["template_id"] == JAVA


async def test_changing_the_stack_after_generation_drops_the_task(env: Env) -> None:  # noqa: F811
    s = env.session
    s.service.public_incidents = _catalog(
        _fastapi_material(
            BOTH_CASE, templates=(JAVA, FASTAPI)
        )  # 두 스택 모두 시험할 수 있는 가상 재료
    )
    body = await task_review(s, "public_fixed", BOTH_CASE)
    assert body["spec"]["template_id"] == JAVA and body["stage"] == "task_review"
    switched = await _pick(s, FASTAPI)
    assert switched.status_code == 200, switched.text
    view = switched.json()
    assert view["spec"] is None and view["stage"] == "competencies"
    assert (
        view["template_id"] == FASTAPI and view["competency_ids"] == SELECTED
    )  # 확인·역량은 그대로
    generated = await s.generate(competency_ids=SELECTED)
    assert generated.status_code == 200, generated.text
    spec = generated.json()["spec"]
    assert spec["template_id"] == FASTAPI and spec["common_task"]["template_id"] == FASTAPI


async def test_a_document_task_interview_has_no_stack(env: Env) -> None:  # noqa: F811
    s = env.session
    s.postings.sub = "sw.embedded"  # 코딩 템플릿이 없는 직군 (가상 공고)
    started = await s.start()
    assert started["task_kind"] == "incident" and started["template_id"] is None
    body = await _stack(s)
    assert body["options"] == [] and body["template_id"] is None and body["recommended_id"] is None
    refused = await _pick(s, JAVA)
    assert refused.status_code == 422 and "스택을 고르지 않습니다" in refused.text


async def test_approval_refuses_a_task_built_with_another_stack(env: Env) -> None:  # noqa: F811
    """빌더는 과제의 template_id 로 시작 코드를 만든다 — 재료를 맞춘 스택(spec.template_id)과 다르면 승인하지 않는다."""
    from dataclasses import replace

    s = env.session
    body = await task_review(s, "public_fixed", PUBLIC_DEFAULT)
    assert body["spec"]["template_id"] == JAVA
    row = s.store.rows[s.interview_id]
    spec = row.state.spec
    assert spec is not None
    tampered = spec.model_copy(
        update={"common_task": spec.common_task.model_copy(update={"template_id": FASTAPI})}
    )
    state = row.state.model_copy(update={"spec": tampered})
    s.store.rows[s.interview_id] = replace(row, state=state)
    refused = await approve(s)
    assert refused.status_code == 422, refused.text
    assert "기능형 과제·템플릿·기능형 재료가 맞지 않습니다" in refused.json()["error"]["message"]


async def test_a_failing_company_store_does_not_block_the_start_or_the_stack(
    env: Env,  # noqa: F811
    caplog: Any,
) -> None:
    """회사 공유 사례 저장소가 예외를 던져도 인터뷰는 시작하고, 추천·재료 수는 공개 재료만으로 계산한다 (로그는 예외 종류만)."""
    s = env.session
    s.service.public_incidents = _catalog(_fastapi_material())
    s.postings.tools = [PYTHON]

    async def down(company: str, sub: str) -> Any:
        raise ConnectionError("가상 저장소 장애 co:sw.backend:secret")

    env.incidents.shared = down  # type: ignore[method-assign]
    started = await s.start()
    assert started["template_id"] == FASTAPI  # 공개 재료(가상 FastAPI 재료) 기준 추천
    body = await _stack(s)
    assert body["company_counted"] is False and body["recommended_id"] == FASTAPI
    assert {o["template_id"]: o["materials"] for o in body["options"]}[FASTAPI] == 1
    logged = [r.getMessage() for r in caplog.records if "interview_stack_company" in r.getMessage()]
    assert logged and all(
        m == "interview_stack_company_unavailable type=ConnectionError" for m in logged
    )


async def test_the_approval_notes_a_stack_change_against_the_approved_task(
    env: Env,  # noqa: F811
) -> None:
    """그 공고에 승인된 기능형 과제(Java)와 다른 스택(FastAPI)으로 만든 인터뷰 과제 — 승인 대기 내용에 알림 (막지 않음)."""
    from datetime import UTC, datetime

    from task_spec.spec.store import CommonKey
    from tests.interview.conftest import POSTING_ID
    from tests.interview.test_task import PROFILE, fake_task

    approved = fake_task(PROFILE, "t", scenario="가상", source_incident=PUBLIC_DEFAULT)
    saved = await env.common.save_draft(
        CommonKey(POSTING_ID, "onto-test", "skeleton+feature"),
        approved.model_copy(update={"template_id": JAVA}),
        [],
    )
    await env.common.approve(saved.id, "가상 승인자", datetime(2026, 12, 4, tzinfo=UTC))
    s = env.session
    s.service.public_incidents = _catalog(_fastapi_material())
    s.postings.tools = [PYTHON]
    await task_review(s, "public_fixed", FASTAPI_CASE)
    waiting = await s.client.get(f"/interviews/{s.interview_id}/approval")
    assert waiting.status_code == 200, waiting.text
    assert waiting.json()["notices"] == [
        "이 공고의 승인된 과제와 코딩 스택이 다름 (기존 Java (Spring Boot) → 이번 Python (FastAPI)) — 승인하면 교체"
    ]
    assert waiting.json()["problems"] == []
