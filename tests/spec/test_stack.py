"""코딩 스택 고르기 (#374 D1) — 공고 언어 추천·재료 수·공고 경로의 스택 고정·저장 키. 가상 데이터만, LLM 없음.

FastAPI 템플릿을 적은 공개 재료는 아직 없다 (재료 연결은 4단계) — 그런 재료가 있을 때의 동작은 가상 재료로 본다.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from task_spec.interview.task import with_server_flags
from task_spec.nodes.spec import make_draft_spec, make_finalize
from task_spec.schemas import (
    ApprovalDecision,
    PostingProfile,
    PostingTool,
    PublicIncident,
    RunState,
    TaskItem,
    TechEnv,
)
from task_spec.spec.build import build_common, material_for
from task_spec.spec.company_incidents import (
    NO_FEATURE_REASON,
    InMemoryCompanyIncidents,
    feature_unfit_reason,
    pick_company_incident,
)
from task_spec.spec.incidents import (
    IncidentCatalog,
    feature_candidates,
    feature_incident,
    load_incidents,
)
from task_spec.spec.stack import (
    BASIS_APPROVED,
    BASIS_DRAFT,
    ENV_CHOSEN,
    ENV_DEFAULT,
    FLAG_STACK_INVALID,
    FLAG_STACK_NO_MATERIAL,
    UNUSABLE,
    company_material_counts,
    public_material_counts,
    recommend_stack,
    stack_ref,
    stack_tech_env,
)
from task_spec.spec.store import CommonKey, InMemoryCommonStore
from task_spec.starter.templates import (
    TEMPLATE_FOR_SUB,
    chosen_template_id,
    load_template,
    select_template,
)
from tests.spec.test_common import _ev
from tests.spec.test_task_kind_flow import BACKEND, ONTO

PUBLIC = Path(__file__).resolve().parents[2] / "incidents" / "public_v1"
SUB = "sw.backend"
JAVA = "backend/java-spring-boot3-jpa"
FASTAPI = "backend/python-fastapi-sqlalchemy"
FASTAPI_CASE = "pub:sw.backend:fastapi-virtual-audit"


def _tool(tool_id: str, label: str, section: str, kind: str = "language") -> PostingTool:
    return PostingTool(tool_id=tool_id, label=label, kind=kind, sections=[section])  # type: ignore[list-item]


JAVA_REQ = _tool("tech:java", "Java", "required")
PYTHON_DUTIES = _tool("tech:python", "Python", "duties")


def _profile(*tools: PostingTool, sub: str = SUB) -> PostingProfile:
    return PostingProfile(
        posting_id="p-stack",
        ontology_version=ONTO,
        sub=sub,
        industry_id="ind.x",
        competencies=BACKEND,
        tools=list(tools),
    )


def _fastapi_material(
    incident_id: str = FASTAPI_CASE, templates: tuple[str, ...] = (FASTAPI,)
) -> PublicIncident:
    """가상 FastAPI 재료 — 백엔드 기본 사례 내용을 빌리고 id·제목·templates 만 바꾼다."""
    base = PublicIncident.model_validate_json((PUBLIC / "sw.backend.json").read_text("utf-8"))
    return base.model_copy(
        update={
            "incident_id": incident_id,
            "title": "가상 FastAPI 재료",
            "templates": list(templates),
        }
    )


def _catalog(*extra: PublicIncident, interview_only: tuple[str, ...] = ()) -> IncidentCatalog:
    """레포 공개 재료 + 가상 추가 재료 (백엔드 추가 사례로)."""
    base = load_incidents(PUBLIC)
    alternates = dict(base.alternates)
    alternates[SUB] = [*alternates.get(SUB, []), *extra]
    out = IncidentCatalog(
        alternates, base.interfaces, base.interview_only | frozenset(interview_only)
    )
    out.update(base)
    return out


# ── 추천 규칙 ──────────────────────────────────────────────────────────────────


def test_a_java_posting_is_recommended_java() -> None:
    choice = recommend_stack(_profile(JAVA_REQ), {JAVA: 4, FASTAPI: 1})
    assert choice.template_id == JAVA and choice.reason == "공고 언어 Java"
    assert choice.choosable and [o.template_id for o in choice.options] == [JAVA, FASTAPI]
    # Kotlin 도 Java(Spring)
    kotlin = recommend_stack(_profile(_tool("tech:kotlin", "Kotlin", "required")), {JAVA: 4})
    assert kotlin.template_id == JAVA and kotlin.reason == "공고 언어 Kotlin"


def test_a_python_first_posting_gets_fastapi_only_with_a_usable_material() -> None:
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)  # 담당업무의 Python 이 자격요건의 Java 보다 앞
    with_material = recommend_stack(profile, {JAVA: 4, FASTAPI: 1})
    assert with_material.template_id == FASTAPI and with_material.reason == "공고 언어 Python"
    # FastAPI 재료가 없으면 다음 언어로 — 근거에 건너뛴 까닭을 남긴다
    without = recommend_stack(profile, {JAVA: 4, FASTAPI: 0})
    assert without.template_id == JAVA
    assert without.reason == "공고 언어 Java (Python — 쓸 수 있는 재료 없음)"
    fastapi = without.option(FASTAPI)
    assert fastapi is not None and not fastapi.usable and fastapi.unusable_reason == UNUSABLE
    # Python 만 있는 공고 — 기본 Java 와 근거
    only = recommend_stack(_profile(PYTHON_DUTIES), {JAVA: 4})
    assert only.template_id == JAVA
    assert only.reason == "공고 언어 Python — 쓸 수 있는 재료 없음, 기본 Java (Spring Boot)"


def test_no_template_language_or_no_language_falls_back_to_the_default() -> None:
    csharp = recommend_stack(_profile(_tool("tech:csharp", "C#", "required")), {JAVA: 4})
    assert csharp.template_id == JAVA
    assert csharp.reason == "공고 언어 C# — 템플릿 없음, 기본 Java (Spring Boot)"
    none = recommend_stack(_profile(), {JAVA: 4})
    assert none.template_id == JAVA and none.reason == "공고 언어 없음 — 기본 Java (Spring Boot)"
    # 기본 템플릿은 재료 수와 상관없이 쓸 수 있다 (예전과 같음)
    empty = recommend_stack(_profile(_tool("tech:csharp", "C#", "required")), {})
    java = empty.option(JAVA)
    assert empty.template_id == JAVA and java is not None and java.usable


def test_javascript_counts_as_typescript_only_first_or_with_node() -> None:
    csharp = _tool("tech:csharp", "C#", "duties")
    js = _tool("tech:javascript", "JavaScript", "required")
    java = _tool("tech:java", "Java", "preferred")
    # 첫 언어가 아니고 Node 계열 도구도 없으면 JavaScript 는 보지 않는다 (프런트 쪽 언어)
    plain = recommend_stack(_profile(csharp, js, java), {JAVA: 4})
    assert plain.template_id == JAVA and plain.reason == "공고 언어 Java (C# — 템플릿 없음)"
    # Node.js 가 있으면 TypeScript 로 본다 — TypeScript 템플릿(Next.js)은 아직 없어 건너뛴다
    node = _tool("tech:node-js", "Node.js", "required", kind="framework")
    with_node = recommend_stack(_profile(csharp, js, java, node), {JAVA: 4})
    assert with_node.reason == "공고 언어 Java (C#·JavaScript — 템플릿 없음)"
    first = recommend_stack(_profile(_tool("tech:javascript", "JavaScript", "duties")), {JAVA: 4})
    assert first.reason == "공고 언어 JavaScript — 템플릿 없음, 기본 Java (Spring Boot)"


def test_single_template_subs_have_no_choice() -> None:
    front = recommend_stack(_profile(sub="sw.frontend"), {})
    assert front.template_id == "frontend/react-vite-ts" and not front.choosable
    data = recommend_stack(_profile(PYTHON_DUTIES, sub="data.eng"), {})
    assert data.template_id == "data/python-duckdb" and not data.choosable
    none = recommend_stack(_profile(sub="infra.dba"), {})
    assert none.template_id is None and none.options == ()


# ── 재료 수·재료 고르기 ─────────────────────────────────────────────────────────


def test_material_counts_follow_the_auto_assignment_pool() -> None:
    catalog = _catalog(_fastapi_material())
    java_pool = feature_candidates(catalog, SUB)
    assert java_pool and all(JAVA in i.templates for i in java_pool)
    assert public_material_counts(catalog, SUB) == {JAVA: len(java_pool), FASTAPI: 1}
    # 레포 공개 재료에는 FastAPI 재료가 아직 없다 — 추천되지 않는다
    assert public_material_counts(load_incidents(PUBLIC), SUB)[FASTAPI] == 0
    # 인터뷰 전용 재료는 자동 배정 수에서 빠지고 인터뷰 수에는 든다
    held = _catalog(_fastapi_material(), interview_only=(FASTAPI_CASE,))
    assert public_material_counts(held, SUB)[FASTAPI] == 0
    assert public_material_counts(held, SUB, interview=True)[FASTAPI] == 1


def test_feature_incident_uses_the_chosen_template() -> None:
    catalog = _catalog(_fastapi_material())
    chosen = feature_incident(catalog, SUB, "p-stack", FASTAPI)
    assert chosen is not None and chosen.incident_id == FASTAPI_CASE
    # 템플릿을 주지 않으면 예전과 같다 (직군 기본 — 가상 FastAPI 재료는 후보가 아님)
    for pid in ("p-1", "p-2", "p-3", "p-stack"):
        before = feature_incident(load_incidents(PUBLIC), SUB, pid)
        after = feature_incident(catalog, SUB, pid)
        assert before is not None and after is not None
        assert after.incident_id == before.incident_id
    incident, _ = material_for(catalog, SUB, "p-stack", "feature", FASTAPI)
    assert incident is not None and incident.incident_id == FASTAPI_CASE


async def test_company_case_fit_is_judged_per_template() -> None:
    from tests.spec.test_company_incidents import _shared

    store = InMemoryCompanyIncidents()
    rec = await _shared(store, "aaaa00000374")  # templates = Java 만
    assert feature_unfit_reason(rec.incident, SUB) is None
    assert feature_unfit_reason(rec.incident, SUB, JAVA) is None
    assert feature_unfit_reason(rec.incident, SUB, FASTAPI) == NO_FEATURE_REASON
    assert company_material_counts([rec], SUB) == {JAVA: 1, FASTAPI: 0}
    # 공고 경로의 회사 사례 고르기도 그 스택으로 — FastAPI 공고는 Java 회사 재료를 고르지 않는다
    kw: dict[str, Any] = {"kind": "feature", "sub": SUB, "posting_id": "p-stack", "prev": []}
    java = await pick_company_incident([rec], common=InMemoryCommonStore(), **kw)
    assert java.incident is not None and java.incident.incident_id == rec.incident_id
    fastapi = await pick_company_incident(
        [rec], common=InMemoryCommonStore(), template_id=FASTAPI, **kw
    )
    assert fastapi.incident is None


def test_a_template_of_another_sub_is_rejected() -> None:
    assert chosen_template_id(SUB) == JAVA and chosen_template_id(SUB, FASTAPI) == FASTAPI
    assert chosen_template_id("infra.dba") is None
    with pytest.raises(ValueError):
        chosen_template_id(SUB, "frontend/react-vite-ts")
    chosen = select_template(SUB, template_id=FASTAPI)
    assert chosen is not None and chosen.manifest.template_id == FASTAPI
    default = select_template(SUB)
    assert default is not None and default.manifest.template_id == TEMPLATE_FOR_SUB[SUB]


# ── 명세 칸 ────────────────────────────────────────────────────────────────────


def test_stack_ref_and_tech_env() -> None:
    assert stack_ref(SUB, None) == "" and stack_ref(SUB, JAVA) == ""  # 직군 기본은 예전 키 그대로
    assert stack_ref(SUB, FASTAPI) == f"+stack:{FASTAPI}"
    posting = TechEnv(languages=["Java", "SQL"], basis="공고 언어")
    fastapi = stack_tech_env(posting, load_template(FASTAPI), SUB)
    assert fastapi.languages == ["Python"] and fastapi.basis == ENV_CHOSEN
    assert fastapi.frameworks and fastapi.frameworks[0].startswith("FastAPI")
    java = stack_tech_env(posting, load_template(JAVA), SUB)  # 인터뷰 과제 — 예전과 같은 글
    assert java.languages == ["Java"] and java.frameworks == ["spring-boot"]
    assert java.basis == ENV_DEFAULT == "직군 기본 코딩 템플릿"


def _task(**over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "task_id": "t",
        "track": "common",
        "target_competencies": [{"competency_id": "comp:a", "label": "가상 역량"}],
        "tech_env": {"basis": "공고 언어"},
        "difficulty_target": "medium",
        "time_limit_min": 60,
    }
    return base | over


def test_template_id_is_a_feature_field_and_old_specs_read_none() -> None:
    old = TaskItem.model_validate(_task(task_kind="feature"))  # 칸 없는 예전 판
    assert old.template_id is None
    assert TaskItem.model_validate(_task(task_kind="feature", template_id=FASTAPI)).template_id
    with pytest.raises(ValidationError):
        TaskItem.model_validate(_task(template_id=FASTAPI))  # 이슈형에는 없다
    # 인터뷰 과제 고치기: 화면이 스택 칸을 빼거나 바꿔 보내도 옛 판 것 (스택은 스택 고르기로만)
    kept = TaskItem.model_validate(_task(task_kind="feature", template_id=FASTAPI))
    sent = kept.model_copy(update={"template_id": None})
    assert with_server_flags(sent, kept).template_id == FASTAPI


async def test_build_common_records_the_stack_and_its_tech_env() -> None:
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    evidence = [_ev(c.competency_id) for c in BACKEND]
    kw: dict[str, Any] = {"task_id": "t", "ontology_version": ONTO}
    fastapi = (
        await build_common(profile, evidence, task_kind="feature", template_id=FASTAPI, **kw)
    ).task
    assert fastapi is not None and fastapi.template_id == FASTAPI
    assert fastapi.tech_env.languages == ["Python"] and fastapi.tech_env.basis == ENV_CHOSEN
    # 직군 기본은 기술 환경이 예전처럼 공고 언어, 스택은 적는다
    java = (await build_common(profile, evidence, task_kind="feature", **kw)).task
    assert java is not None and java.template_id == JAVA
    assert java.tech_env.languages == ["Python", "Java"] and java.tech_env.basis == "공고 언어"
    incident = (await build_common(profile, evidence, task_kind="incident", **kw)).task
    assert incident is not None and incident.template_id is None


# ── 공고 경로 (nodes/spec.py) — LLM 없음, 골격만 ──────────────────────────────


def _state(run_id: str, profile: PostingProfile, **over: Any) -> RunState:
    return RunState(
        run_id=run_id,
        ontology_version=ONTO,
        posting_id=profile.posting_id,
        posting_profile=profile,
        evidence=[_ev(c.competency_id) for c in BACKEND],
        **over,
    )


def _decision(status: str, **over: Any) -> ApprovalDecision:
    return ApprovalDecision(
        status=status,  # type: ignore[arg-type]
        reviewer="reviewer-fake",
        at=datetime(2026, 12, 4, tzinfo=UTC),
        **over,
    )


async def _feature_spec(
    store: InMemoryCommonStore, catalog: IncidentCatalog, profile: PostingProfile
) -> Any:
    """이슈형 초안 → 승인자가 기능형으로 바꾼 명세 (골격만)."""
    draft = make_draft_spec(None, store=store, incidents=catalog)
    s1 = (await draft(_state("run-a", profile)))["spec"]
    to_feature = _decision("revise", comment="기능 개발형으로", task_kind="feature")
    return (await draft(_state("run-a", profile, spec=s1, approval=to_feature)))["spec"]


async def test_the_posting_path_records_the_recommended_stack_with_its_basis() -> None:
    spec = await _feature_spec(InMemoryCommonStore(), _catalog(), _profile(JAVA_REQ))
    task = spec.common_tasks[0]
    assert task.task_kind == "feature" and task.template_id == JAVA
    assert spec.common_refs[0].prompt_ref == "skeleton+feature"  # 직군 기본 스택 — 예전 키 그대로
    assert "코딩 스택 Java (Spring Boot) — 추천 근거: 공고 언어 Java" in spec.review_flags
    # 이슈형 명세에는 스택 표시가 없다
    incident = (
        await make_draft_spec(None, store=InMemoryCommonStore(), incidents=_catalog())(
            _state("run-b", _profile(JAVA_REQ))
        )
    )["spec"]
    assert not [f for f in incident.review_flags if f.startswith("코딩 스택")]


async def test_a_python_posting_uses_fastapi_as_a_separate_version() -> None:
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    with_material = await _feature_spec(
        InMemoryCommonStore(), _catalog(_fastapi_material()), profile
    )
    task = with_material.common_tasks[0]
    assert task.template_id == FASTAPI and task.tech_env.languages == ["Python"]
    assert with_material.common_refs[0].prompt_ref == f"skeleton+feature+stack:{FASTAPI}"
    assert "코딩 스택 Python (FastAPI) — 추천 근거: 공고 언어 Python" in with_material.review_flags
    # FastAPI 재료가 없으면 Java — 저장 키가 달라 서로 다시 쓰지 않는다
    without = await _feature_spec(InMemoryCommonStore(), _catalog(), profile)
    assert without.common_tasks[0].template_id == JAVA
    assert without.common_refs[0].prompt_ref == "skeleton+feature"
    assert (
        "코딩 스택 Java (Spring Boot) — 추천 근거: 공고 언어 Java (Python — 쓸 수 있는 재료 없음)"
        in without.review_flags
    )


async def test_an_approved_stack_stays_fixed_for_the_posting() -> None:
    """불변식 3: 승인한 기능형 공통 과제의 스택은 추천이 바뀌어도(FastAPI 재료가 생겨도) 그대로 — 표시에 지금 추천을 함께 적는다."""
    store = InMemoryCommonStore()
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    s2 = await _feature_spec(store, _catalog(), profile)
    assert s2.common_tasks[0].template_id == JAVA
    await make_finalize(store)(_state("run-a", profile, spec=s2, approval=_decision("approved")))
    later = make_draft_spec(None, store=store, incidents=_catalog(_fastapi_material()))
    s3 = (await later(_state("run-b", profile)))["spec"]
    task = s3.common_tasks[0]
    assert task.task_kind == "feature" and task.template_id == JAVA
    assert s3.common_refs[0].reused and task.task_id == s2.common_tasks[0].task_id
    assert (
        f"코딩 스택 Java (Spring Boot) — {BASIS_APPROVED} · 지금 추천은 Python (FastAPI) (공고 언어 Python)"
        in s3.review_flags
    )


async def test_an_old_approved_task_without_a_stack_reads_as_the_default() -> None:
    store = InMemoryCommonStore()
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    s2 = await _feature_spec(store, _catalog(), profile)
    old = s2.common_tasks[0].model_copy(update={"template_id": None})  # 스택 칸 전에 승인한 판
    s2 = s2.model_copy(update={"common_tasks": [old]})
    store.rows[-1]["task"] = old
    await make_finalize(store)(_state("run-a", profile, spec=s2, approval=_decision("approved")))
    s3 = (
        await make_draft_spec(None, store=store, incidents=_catalog(_fastapi_material()))(
            _state("run-b", profile)
        )
    )["spec"]
    assert s3.common_refs[0].reused and s3.common_tasks[0].template_id is None
    assert any(f.startswith("코딩 스택 Java (Spring Boot) — ") for f in s3.review_flags)


async def test_a_draft_stack_is_inherited_before_approval() -> None:
    """불변식 3: 승인 전이라도 같은 공고의 초안 기능형 과제 스택을 이어받는다 — 그 사이 재료가 늘어 추천이 바뀌어도."""
    store = InMemoryCommonStore()
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    first = await _feature_spec(store, _catalog(), profile)  # FastAPI 재료 없음 → Java 초안
    assert first.common_tasks[0].template_id == JAVA
    again = await _feature_spec(store, _catalog(_fastapi_material()), profile)
    assert again.common_tasks[0].template_id == JAVA
    assert again.common_refs[0].prompt_ref == "skeleton+feature"
    assert (
        f"코딩 스택 Java (Spring Boot) — {BASIS_DRAFT} · 지금 추천은 Python (FastAPI) (공고 언어 Python)"
        in again.review_flags
    )


async def test_latest_feature_prefers_approved_then_newest_draft() -> None:
    store = InMemoryCommonStore()
    task = TaskItem.model_validate(_task(task_kind="feature", template_id=JAVA))
    at = datetime(2026, 12, 4, tzinfo=UTC)
    assert await store.latest_feature("p", ONTO) is None
    old = await store.save_draft(CommonKey("p", ONTO, "a"), task, [])
    newer = await store.save_draft(
        CommonKey("p", ONTO, "b"), task.model_copy(update={"template_id": FASTAPI}), []
    )
    got = await store.latest_feature("p", ONTO)
    assert got is not None and got.id == newer.id  # 승인된 것이 없으면 가장 최근 초안
    await store.approve(old.id, "reviewer-fake", at)
    got = await store.latest_feature("p", ONTO)
    assert got is not None and got.id == old.id  # 승인된 판이 먼저
    # 인터뷰 초안·이슈형·다른 판은 보지 않는다
    other = InMemoryCommonStore()
    await other.save_draft(CommonKey("p", ONTO, "interview:int-가상"), task, [])
    await other.save_draft(CommonKey("p", ONTO, "c"), TaskItem.model_validate(_task()), [])
    await other.save_draft(CommonKey("p", "onto-다른판", "c"), task, [])
    assert await other.latest_feature("p", ONTO) is None


async def test_a_stored_stack_of_another_sub_falls_back_to_the_recommendation() -> None:
    store = InMemoryCommonStore()
    profile = _profile(JAVA_REQ)
    s2 = await _feature_spec(store, _catalog(), profile)
    store.rows[-1]["task"] = s2.common_tasks[0].model_copy(
        update={"template_id": "frontend/react-vite-ts"}  # 손으로 고친 행 등
    )
    s3 = await _feature_spec(store, _catalog(), profile)
    assert s3.common_tasks[0].template_id == JAVA
    assert FLAG_STACK_INVALID.format(template_id="frontend/react-vite-ts") in s3.review_flags
    assert "코딩 스택 Java (Spring Boot) — 추천 근거: 공고 언어 Java" in s3.review_flags


async def test_an_inherited_stack_without_material_stops_instead_of_borrowing() -> None:
    """이어받은 FastAPI 스택에 시험할 재료가 없으면 직군 기본 사례(Java 재료)로 명세를 만들지 않는다 — 공통 과제 없이 표시."""
    store = InMemoryCommonStore()
    profile = _profile(PYTHON_DUTIES, JAVA_REQ)
    s2 = await _feature_spec(store, _catalog(_fastapi_material()), profile)
    assert s2.common_tasks[0].template_id == FASTAPI
    await make_finalize(store)(_state("run-a", profile, spec=s2, approval=_decision("approved")))
    gone = make_draft_spec(None, store=store, incidents=_catalog())  # FastAPI 재료가 빠짐
    s3 = (await gone(_state("run-b", profile)))["spec"]
    assert s3.common_tasks == []
    assert FLAG_STACK_NO_MATERIAL.format(label="Python (FastAPI)") in s3.review_flags
