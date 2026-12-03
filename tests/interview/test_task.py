"""사례 인터뷰 D2a — 역량 선택·과제 생성·지원자 질문에 답할 범위·과제 수정 (#266). 가상 데이터만.

무거운 생성기(build_common → draft_feature_task → 요청 글 → 슬롯)는 가짜 TaskMaker 로 바꾸고, 기능형 재료 정리·답할 범위 초안은
가짜 LLM 으로 실제 프롬프트 조립을 거친다. 실제 생성기 경로는 D2 평가에서 실제 모델로 본다.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

import task_spec.interview.service as service_module
import task_spec.interview.task as task_module
from task_spec.api.app import create_app
from task_spec.api.interview_generation import InterviewGenerationRunner
from task_spec.graph.interview_generate import interview_generate_graph
from task_spec.interview.errors import OutputRejected
from task_spec.interview.task import (
    FLAG_ANSWER_LEAK,
    FLAG_CONTACT_PATTERN,
    FLAG_INTERVIEW_INCIDENT,
    FLAG_STALE_TAIL,
    FLAG_TOKEN_VISIBLE,
    TARGETED_TASK_FIELDS,
    CompetencyChoice,
    MadeTask,
    OntologyTaskMaker,
    TaskGenerationFailed,
    TaskRequest,
    answer_leak_flags,
    coding_template,
    contact_pattern_flags,
    flag_base,
    make_task,
    mark_stale,
    prepare_coding_incident,
    pseudonymize_changes,
    questions_for,
    shown_slot_flags,
    targeted_draft_texts,
    token_flags,
    with_content_flags,
    with_interview_flag,
)
from task_spec.llm.backend import Completion
from task_spec.schemas import (
    Anchor,
    Artifact,
    BehavioralAnchors,
    Observable,
    PostingCompetency,
    PostingProfile,
    PublicIncident,
    TargetCompetency,
    TaskItem,
    TaskKind,
    TechEnv,
    Trap,
)
from task_spec.schemas.interview_answer import TargetedAnswerDraftOutput
from task_spec.schemas.interview_case import KnownIncidentCase
from task_spec.schemas.interview_state import TargetedQuestion
from task_spec.spec.analysis_request import FLAG_INVALID as REQUEST_FLAG_INVALID
from task_spec.spec.common import FLAG_COMPANY_INCIDENT, FLAG_COMPANY_INCIDENT_LEGACY
from task_spec.spec.draft import FLAG_DRAFT_INVALID, FLAG_DRAFT_REPAIRED
from task_spec.spec.feature import seed_block
from task_spec.spec.incidents import load_incidents
from task_spec.spec.store import InMemoryCommonStore
from tests.api.conftest import make_settings
from tests.interview.conftest import (
    COMPETENCIES,
    FACTS,
    POSTING_ID,
    PROJECT,
    REPO,
    Session,
    complete_output,
    make_service,
    prompts_with_current,
)

ANSWER_LINE = "상태가 중복 저장되지 않아야 한다"  # conftest answer_output 의 기준 답안 줄 (공백·문장부호 빼면 14자)
KNOWN_ANSWER = f"[성공 기준] {ANSWER_LINE}\n[확인 방법] 같은 요청을 재시도하고 저장 결과를 대조한다"
SELECTED = ["comp:api", "comp:retry"]
PROFILE = PostingProfile(
    posting_id="p",
    ontology_version="o",
    competencies=[
        PostingCompetency(competency_id=cid, label=label, primary=True)
        for cid, label in COMPETENCIES[:2]
    ],
)


def slot_task(profile: PostingProfile, scenario: str) -> TaskItem:
    return TaskItem(
        task_id="s1",
        track="extension_slot",
        target_competencies=[
            TargetCompetency(competency_id=c.competency_id, label=c.label)
            for c in profile.competencies[:1]
        ],
        tech_env=TechEnv(languages=["Java"], basis="직군 기본 코딩 템플릿"),
        difficulty_target="medium",
        time_limit_min=20,
        title="가상 확장 문항",
        scenario=scenario,
    )


def fake_task(
    profile: PostingProfile,
    task_id: str,
    *,
    scenario: str,
    source_incident: str | None = None,
    slots: list[TaskItem] | None = None,
    task_kind: TaskKind = "feature",
    memo: str = "가상 메모",
    observed: str = "요청 식별자 검증",
) -> TaskItem:
    return TaskItem(
        task_id=task_id,
        track="common",
        task_kind=task_kind,
        target_competencies=[
            TargetCompetency(competency_id=c.competency_id, label=c.label)
            for c in profile.competencies
        ],
        tech_env=TechEnv(languages=["Java"], basis="직군 기본 코딩 템플릿"),
        difficulty_target="medium",
        time_limit_min=60,
        title="가상 배송 상태 기록 기능",
        scenario=scenario,
        invariant="동일 요청을 다시 처리하지 않는다",
        artifacts=[
            Artifact(artifact_id="a1", title="재시도 기록", content="가상 기록", role="key"),
            Artifact(artifact_id="a2", title="저장 결과", content="가상 결과", role="support"),
            Artifact(artifact_id="a3", title="배포 메모", content=memo, role="distractor"),
        ],
        observables=[Observable(kind="first_mention_of", value=observed)],
        traps=[Trap(trap_id="t1", description="재시도 금지", why_ai_fails="복구를 막음")],
        behavioral_anchors=BehavioralAnchors(
            level_1=Anchor(behavior="가상 수준 1", criterion_ids=["c1"]),
            level_3=Anchor(behavior="가상 수준 3", criterion_ids=["c1"]),
            level_5=Anchor(behavior="가상 수준 5", criterion_ids=["c1"]),
        ),
        source_incident=source_incident,
        slots=list(slots or []),
        # 생성기는 co: 사례에 '공유 승인된 회사 사례' 표시를 붙인다 — 서비스가 인터뷰 사례 표시로 바꿔야 한다
        review_flags=[FLAG_COMPANY_INCIDENT] if source_incident else [],
    )


def known_incident(answer: str = KNOWN_ANSWER) -> PublicIncident:
    base = load_incidents(REPO / "incidents" / "public_v1")["sw.backend"]
    return base.model_copy(
        update={
            "incident_id": "co:sw.backend:0123456789ab",
            "known_incident_cases": [
                KnownIncidentCase(
                    case_id="00000000-0000-4000-8000-000000000001",
                    interview_text="가상 인터뷰 대화",
                    answer_text=answer,
                    is_trap=False,
                )
            ],
        }
    )


@dataclass
class FakeTaskMaker:
    scenario: str = "가상 배송 서비스에서 같은 상태가 두 번 기록된다는 문의가 들어왔다."
    slot_scenario: str | None = None
    memo: str = "가상 메모"  # 자료 a3 글 — LLM 이 지어 쓴 예시 값을 흉내 낼 때
    observed: str = "요청 식별자 검증"  # 관찰할 개념 = 짚은 질문의 숨은 조건
    task_flags: list[str] = field(
        default_factory=list
    )  # 생성기가 공통 과제에 붙인 표시 (자동 검증 실패 등)
    slot_flags: list[str] = field(default_factory=list)  # 생성기가 확장 슬롯에 붙인 표시
    fail: Exception | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)
    slot_profiles: list[list[str]] = field(default_factory=list)  # 슬롯 단계가 받은 역량 (S-F18)
    gate: asyncio.Event | None = (
        None  # 있으면 기능형 초안 단계가 열릴 때까지 기다린다 (생성 중 상태를 보려고)
    )
    entered: asyncio.Event = field(default_factory=asyncio.Event)

    async def competencies(self, profile: PostingProfile) -> CompetencyChoice:
        return CompetencyChoice(
            available=list(profile.competencies),
            matches=[],
            suggested=[c.competency_id for c in profile.competencies[:2]],
        )

    async def feature(self, req: TaskRequest) -> MadeTask:
        self.calls.append(
            {
                "competencies": [c.competency_id for c in req.profile.competencies],
                "incident": req.coding_incident,
                "template": req.template.manifest.template_id if req.template else None,
                "task_kind": req.task_kind,
                "task_id": req.task_id,
                "reviewer_note": req.reviewer_note,
                "frame": req.frame,
            }
        )
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.fail is not None:
            raise self.fail
        task = fake_task(
            req.profile,
            req.task_id,
            scenario=self.scenario,
            source_incident=req.coding_incident.incident_id,
            task_kind=req.task_kind,
            memo=self.memo,
            observed=self.observed,
        )
        task = task.model_copy(update={"review_flags": [*task.review_flags, *self.task_flags]})
        return MadeTask(task=task, flags=["가상 생성기 표시"])

    async def request(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        return made

    async def slots(self, req: TaskRequest, made: MadeTask) -> MadeTask:
        self.slot_profiles.append(
            [c.competency_id for c in (req.slot_profile or req.profile).competencies]
        )
        if not self.slot_scenario:
            return made
        slot = slot_task(req.profile, self.slot_scenario)
        slots = [slot.model_copy(update={"review_flags": list(self.slot_flags)})]
        return MadeTask(
            task=made.task.model_copy(update={"slots": slots}),
            provenance=made.provenance,
            flags=made.flags,
        )


def feature_seed_output(**updates: Any) -> str:
    # 인터뷰 재료는 템플릿 사유를 하나 이상 골라야 한다 (빈 목록 = 맞는 사유 없음) — 공개 재료(reasons 없음 = 템플릿 사유 전체)와 다르다
    seed = load_incidents(REPO / "incidents" / "public_v1")["sw.backend"].feature
    assert seed is not None
    base = {"harness": [], "reviewed": True, "reasons": ["pool_acquire_timeout"]}
    return seed.model_copy(update=base | updates).model_dump_json()


def draft(text: str) -> Completion:
    return Completion(TargetedAnswerDraftOutput(answer=text).model_dump_json())


@pytest.fixture
async def task_session(tmp_path: Path, detectors) -> Any:
    maker = FakeTaskMaker()
    common = InMemoryCommonStore()
    service, backend, store, postings, clock = make_service(
        tmp_path, detectors, tasks=maker, common_store=common
    )
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield Session(client, backend, service, store, postings, tmp_path, clock), maker, common


async def confirmed(session: Session) -> dict[str, Any]:
    await session.start()
    session.push(complete_output())
    assert (await session.post("project", text=PROJECT)).status_code == 200
    trapped = await session.post(
        "trap",
        attempted_fix=FACTS["naive_fix"],
        observed_result="복구가 막힘",
        why_failed=FACTS["why_naive_fails"],
    )
    assert trapped.status_code == 200, trapped.text
    state = await session.success_step()
    response = await session.post("incident/confirm", incident=state["incident_draft"])
    assert response.status_code == 200, response.text
    return response.json()


async def generated(session: Session) -> dict[str, Any]:
    await confirmed(session)
    selected = await session.post("competencies", competency_ids=SELECTED)
    assert selected.status_code == 200, selected.text
    session.backend.push(Completion(feature_seed_output()))
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    return response.json()


# ================================================================ 생성


async def test_generate_makes_an_interview_common_task_from_the_confirmed_case(
    task_session,
) -> None:
    session, maker, common = task_session
    state = await confirmed(session)
    assert state["stage"] == "competencies"
    preview = (await session.client.get(f"/interviews/{session.interview_id}/competencies")).json()
    assert preview["template_id"] == "backend/java-spring-boot3-jpa"
    assert [c["competency_id"] for c in preview["competencies"]] == [
        "comp:api",
        "comp:retry",
        "comp:test",
    ]
    assert preview["suggested_ids"] == SELECTED
    assert (
        await session.post("competencies", competency_ids=["comp:api", "comp:nope"])
    ).status_code == 422
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(feature_seed_output()))
    calls_before = len(session.backend.prompts)
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "task_review" and body["review_note"] is None
    spec = body["spec"]
    assert (
        spec["competency_ids"] == SELECTED
        and spec["template_id"] == "backend/java-spring-boot3-jpa"
    )
    coding = PublicIncident.model_validate(spec["coding_incident"])
    assert coding.incident_id == body["incident_id"] and coding.feature is not None
    assert coding.templates == ["backend/java-spring-boot3-jpa"] and not coding.feature.reviewed
    assert (
        coding.known_incident_cases
        == PublicIncident.model_validate(spec["incident"]).known_incident_cases
    )
    # 기능형 재료 프롬프트에는 가명화한 사례와 기준 답안이 간다 (원문 회사명 없이)
    seed_prompt = session.backend.prompts[calls_before]
    assert (
        ANSWER_LINE in seed_prompt
        and "기준 답안 (채점자용)" in seed_prompt
        and "가상테크" not in seed_prompt
    )
    call = maker.calls[-1]
    assert call["competencies"] == SELECTED and call["template"] == "backend/java-spring-boot3-jpa"
    assert "90일 내 기대 성과" in call["reviewer_note"]
    assert [q["question"] for q in spec["general_questions"]] == [
        "원인을 어떻게 찾나요?",
        "어떤 자료를 먼저 봐야 하나요?",
    ]
    assert spec["targeted_questions"][0]["hidden_condition"] == "요청 식별자 검증"
    assert spec["hidden_requirements"] == ["동일 요청을 다시 처리하지 않는다", "요청 식별자 검증"]
    assert spec["evaluation_criteria"] == [f"수준 {n}: 가상 수준 {n}" for n in (1, 3, 5)]
    # 인터뷰 사례는 공유 승인 전 — '공유 승인된 회사 사례' 표시를 인터뷰 사례 표시로 바꾼다
    task_flags = spec["common_task"]["review_flags"]
    assert FLAG_INTERVIEW_INCIDENT in task_flags and FLAG_COMPANY_INCIDENT not in task_flags
    assert spec["common_task"]["source_incident"] == coding.incident_id
    assert "가상 생성기 표시" in spec["review_flags"]
    assert not any(
        f.startswith((FLAG_ANSWER_LEAK, FLAG_TOKEN_VISIBLE)) for f in spec["review_flags"]
    )
    # 공통 과제는 interview:{id} 키의 초안으로 저장 — 승인은 D2b 그래프
    stored = next(r for r in common.rows if r["id"] == spec["common_task"]["task_id"])
    assert (
        stored["key"].prompt_ref == f"interview:{session.interview_id}"
        and stored["status"] == "draft"
    )


@pytest.mark.parametrize(
    ("fail", "reason"),
    [
        (
            TaskGenerationFailed("선택 역량의 과제 근거가 부족합니다"),
            "선택 역량의 과제 근거가 부족합니다",
        ),
        (
            OutputRejected("과제 초안을 만들지 못했습니다"),
            "과제를 만들지 못했습니다. 다시 시도해 주세요",
        ),
        (
            ValueError("입력 조각이 담긴 라이브러리 오류"),
            "과제를 만들지 못했습니다. 다시 시도해 주세요",
        ),
    ],
)
async def test_generate_separates_a_bad_selection_from_retryable_failures(
    task_session, fail: Exception, reason: str
) -> None:
    """실패는 생성 표시의 고정 문구 사유로 (#280 — 요청은 이미 202 로 끝났다). 선택을 바꿔야 하는 사유는 그 문구 그대로,
    모델 출력·라이브러리 오류는 다시 시도 문구 — 예외 메시지(입력 조각)는 싣지 않는다."""
    session, maker, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.fail = fail
    session.backend.push(Completion(feature_seed_output()))
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["generation"]["status"] == "failed" and body["generation"]["reason"] == reason
    assert body["stage"] == "competencies" and body["spec"] is None
    assert common.rows == []  # 실패하면 초안을 저장하지 않는다


def test_seed_examples_are_public_materials_of_the_same_template() -> None:
    """#338 v2: 재료 생성 입력의 예시는 같은 템플릿을 시험하고 실패 사유·정답 장치 표지를 모두 적은 공개 재료 — id 순 앞에서 둘."""
    import json

    from task_spec.interview.task import seed_examples

    incidents = load_incidents(REPO / "incidents" / "public_v1")
    template = coding_template("sw.frontend")
    picked = json.loads(seed_examples(incidents, template))
    pool = [*incidents.values(), *(i for v in incidents.alternates.values() for i in v)]
    expected = sorted(
        i.incident_id
        for i in pool
        if i.incident_id.startswith("pub:")
        and i.feature is not None
        and template.manifest.template_id in i.templates
        and i.feature.reasons
        and i.feature.fix_markers
    )[:2]
    assert [e["incident_id"] for e in picked] == expected and len(expected) == 2
    assert all(e["reasons"] and e["fix_markers"] and e["hidden_requirement"] for e in picked)
    assert seed_examples({}, template) == "(없음)"


def test_seed_examples_fall_back_to_reason_only_materials() -> None:
    """#352 M8: 정답 장치 표지까지 적은 공개 재료가 없는 템플릿(데이터 — 공개 재료 1건, 표지 없음)은 사유만 적은 재료를 예시로.
    예시가 0건이라 '(없음)'이 갔다. 표지까지 적은 재료가 있는 템플릿은 그대로 그 재료만."""
    import json

    from task_spec.interview.task import seed_examples
    from task_spec.starter.templates import load_template

    incidents = load_incidents(REPO / "incidents" / "public_v1")
    data = json.loads(seed_examples(incidents, load_template("data/python-duckdb")))
    assert [e["incident_id"] for e in data] == ["pub:data.eng:batch-rerun-late-partial"]
    assert data[0]["reasons"] and data[0]["fix_markers"] == []
    frontend = json.loads(seed_examples(incidents, coding_template("sw.frontend")))
    assert all(e["fix_markers"] for e in frontend)


async def test_v2_feature_seed_prompt_carries_public_examples(task_session) -> None:
    """v2 (#338) 만 예시 칸을 받는다 — 서비스가 공개 사례 카탈로그에서 고른 예시가 재료 생성 입력에 실린다."""
    session, _, _ = task_session
    session.service.public_incidents = load_incidents(REPO / "incidents" / "public_v1")
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.prompts.clear()
    session.backend.push(Completion(feature_seed_output()))
    await session.generate(competency_ids=SELECTED)
    seed_prompt = next(p for p in session.backend.prompts if "같은 코딩 환경의 공개 재료 예시" in p)
    assert "pub:sw.backend:" in seed_prompt and '"fix_markers"' in seed_prompt


async def test_feature_seed_without_a_template_reason_asks_for_another_case(task_session) -> None:
    """2026-11-27 운영 회사 재료 2건: 빈 실패 사유(= 템플릿 사유 전체)가 시험할 수 있는 재료로 지나가 빌드가 모두 실패했다 —
    다시 불러도 맞는 사유는 생기지 않으므로 다른 사례를 고르게 하고 저장하지 않는다."""
    from task_spec.interview.task import NO_TEMPLATE_REASON

    session, _, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(feature_seed_output(reasons=[])))
    response = await session.generate(competency_ids=SELECTED)
    generation = response.json()["generation"]
    assert generation["status"] == "failed" and generation["reason"] == NO_TEMPLATE_REASON
    assert common.rows == [] and session.store.rows[session.interview_id].state.spec is None
    # #351 H7: '이어서 하기'는 같은 재료 호출을 되풀이하지 않는다 — 같은 사례로는 맞는 사유가 생기지 않는다
    prompts_before = len(session.backend.prompts)
    resumed = await session.post("generation/resume")
    assert resumed.status_code == 409, resumed.text
    assert "다른 사례" in resumed.text
    assert len(session.backend.prompts) == prompts_before


async def test_feature_seed_outside_the_template_is_retried_not_saved(task_session) -> None:
    """템플릿 밖 사유 코드는 모델이 출력 계약을 어긴 것 — 다시 시도 (맞는 사유가 없다는 답은 빈 목록, #351 반박 검토 1)."""
    session, _, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(feature_seed_output(reasons=["가상_없는_사유"])))
    response = await session.generate(competency_ids=SELECTED)
    generation = response.json()["generation"]
    assert (
        generation["status"] == "failed"
        and generation["reason"] == "과제를 만들지 못했습니다. 다시 시도해 주세요"
    )
    assert common.rows == [] and session.store.rows[session.interview_id].state.spec is None


async def test_feature_seed_with_new_hanja_is_asked_again_then_fails(task_session) -> None:
    """2026-11-30 사용자 '한자는 막는다' (llm/hanja): ⑧ 재료에 입력에 없던 한자가 섞이면 칸 위치를 알려 한 번 더 받고, 또 섞이면 그
    단계가 실패한다 — 저장하지 않고 '이어서 하기'로."""
    session, _, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    mixed = feature_seed_output(hidden_requirement="같은 요청이 다시 와도 한 번만 处理한다")
    session.backend.push(Completion(mixed), Completion(mixed))
    response = await session.generate(competency_ids=SELECTED)
    generation = response.json()["generation"]
    assert generation["status"] == "failed", generation
    assert common.rows == [] and session.store.rows[session.interview_id].state.spec is None
    assert "한자가 섞인 칸 hidden_requirement" in session.backend.prompts[-1]


async def test_posting_without_a_coding_template_makes_a_document_task(task_session) -> None:
    """코딩 템플릿이 없는 직군은 사례형 — 명세가 곧 과제다 (2026-11-26 사용자). 시작할 때 종류를 정해 알리고 (예전에는 인터뷰를 다 한 뒤
    ⑦ 역량 고르기에서 '템플릿 없음'으로 막혔다), 기능형 재료 정리(LLM)·재현 분석·함정 틀 없이 확인한 사례 그대로 초안을 만든다."""
    session, maker, common = task_session
    session.postings.sub = "sw.embedded"  # 기본 코딩 템플릿이 없는 직군 (가상 공고)
    state = await confirmed(session)
    assert state["task_kind"] == "incident"
    preview = await session.client.get(f"/interviews/{session.interview_id}/competencies")
    assert preview.status_code == 200, preview.text
    assert preview.json()["task_kind"] == "incident" and preview.json()["template_id"] is None
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    prompts_before = len(session.backend.prompts)
    response = await session.generate(
        competency_ids=SELECTED
    )  # 기능형 재료 응답을 넣지 않는다 — 부르지 않아야 한다
    assert response.status_code == 200, response.text
    spec = response.json()["spec"]
    assert spec["template_id"] is None and spec["common_task"]["task_kind"] == "incident"
    assert spec["coding_incident"]["feature"] is None and spec["trap_frame"] is None
    assert spec["common_task"]["source_incident"] == spec["coding_incident"]["incident_id"]
    [call] = maker.calls
    assert call["task_kind"] == "incident" and call["template"] is None and call["frame"] is None
    assert len(session.backend.prompts) == prompts_before  # 재료 정리·재현 분석·틀 프롬프트 없음
    [row] = common.rows
    assert row["task"].task_kind == "incident" and row["framed"] is None


async def test_old_interview_rows_take_the_task_kind_from_the_posting(task_session) -> None:
    """과제 종류 칸 전에 만든 행(None)은 직군으로 정한다 — 템플릿 없는 직군으로 시작한 인터뷰도 막히지 않는다."""
    session, _, _ = task_session
    session.postings.sub = "sw.embedded"
    await confirmed(session)
    row = session.store.rows[session.interview_id]
    row.state.task_kind = None  # 예전 행
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    assert session.store.rows[session.interview_id].state.task_kind == "incident"


def test_an_unreadable_template_is_reported_without_its_path(monkeypatch) -> None:
    def broken(template_id: str) -> Any:
        raise OSError("/srv/private/templates/manifest.yaml")

    monkeypatch.setattr(task_module, "load_template", broken)
    with pytest.raises(TaskGenerationFailed) as err:
        coding_template("sw.backend")
    assert "/srv" not in str(err.value)
    with pytest.raises(TaskGenerationFailed):
        coding_template("sw.embedded")


async def test_feature_seed_needs_confirmed_reference_answers() -> None:
    without = known_incident().model_copy(update={"known_incident_cases": []})
    blank = known_incident(answer=" ")
    for incident in (without, blank):
        with pytest.raises(TaskGenerationFailed):  # 모델을 부르기 전에 멈춘다
            await prepare_coding_incident(
                incident,
                coding_template("sw.backend"),
                interview=None,  # type: ignore[arg-type]
                llm=None,  # type: ignore[arg-type]
                prompts=None,  # type: ignore[arg-type]
                ontology_version="o",
            )


async def test_ontology_maker_gives_reference_answers_only_to_its_own_generation(
    monkeypatch,
) -> None:
    """실제 생성기 묶음의 배선 — 인터뷰 공고 자신의 생성만 기준 답안을 기능형 재료 블록에 넣고(with_known_answers),
    기술 환경은 직군 템플릿을 따르며, 고른 역량이 빠진 과제는 선택을 바꾸라는 오류다."""
    seen: dict[str, Any] = {}

    async def build_common(profile: PostingProfile, *args: Any, **kwargs: Any) -> Any:
        seen["incidents"] = kwargs["incidents"]
        task = fake_task(PROFILE, kwargs["task_id"], scenario="가상")
        return SimpleNamespace(task=task, ctx=SimpleNamespace(env=None), flags=["가상 골격"])

    async def draft_feature_task(ctx: Any, **kwargs: Any) -> Any:
        seen["answers"] = ctx.with_known_answers
        seen["feature_calls"] = seen.get("feature_calls", 0) + 1
        return SimpleNamespace(output=object(), provenance=[])

    async def draft_analysis_request(task: Any, ctx: Any, **kwargs: Any) -> Any:
        seen["request_ctx"] = (ctx.with_known_answers, ctx.env.basis)
        seen["request_note"] = kwargs.get("reviewer_note")
        return SimpleNamespace(provenance=[])

    async def build_slots(profile: Any, matches: Any, task: Any, ctx: Any, **kwargs: Any) -> Any:
        seen["slots_ctx"] = (ctx.with_known_answers, ctx.env.basis)
        seen["slots_note"] = kwargs.get("reviewer_note")
        seen["slots_profile"] = [c.competency_id for c in profile.competencies]
        return SimpleNamespace(slots=[], provenance=[], flags=["가상 슬롯"])

    monkeypatch.setattr(task_module, "build_common", build_common)
    monkeypatch.setattr(task_module, "draft_feature_task", draft_feature_task)
    monkeypatch.setattr(task_module, "apply_feature", lambda task, result: task)
    monkeypatch.setattr(task_module, "draft_analysis_request", draft_analysis_request)
    monkeypatch.setattr(task_module, "apply_analysis", lambda task, analysis: task)
    monkeypatch.setattr(task_module, "build_slots", build_slots)
    maker = OntologyTaskMaker(ontology=None, llm=None, prompts=None)  # type: ignore[arg-type]
    template = coding_template("sw.backend")
    incident = known_incident()
    req = TaskRequest(
        profile=PROFILE.model_copy(update={"sub": "sw.backend"}),
        matches=[],
        coding_incident=incident,
        template=template,
        task_id="t",
        reviewer_note="가상 수정 요청 — 사실 답을 더 구체적으로",
    )
    made = await make_task(maker, req)
    assert seen["answers"] is True and seen["incidents"] == {"sw.backend": incident}
    # 수정 요청은 요청 글·확장 슬롯에도 (설계 검사 #332 S-F17)
    assert seen["request_note"] == seen["slots_note"] == req.reviewer_note
    # 확장 슬롯은 공고 전체 역량으로 — 공통 과제 밖 역량을 슬롯이 먼저 본다 (설계 검사 #332 S-F18)
    whole = PROFILE.model_copy(
        update={
            "sub": "sw.backend",
            "competencies": [
                *PROFILE.competencies,
                PostingCompetency(
                    competency_id="comp:extra", label="가상 다른 역량", primary=False
                ),
            ],
        }
    )
    wide = dataclasses.replace(req, slot_profile=whole, slot_matches=[])
    await maker.slots(wide, made)
    assert "comp:extra" in seen["slots_profile"]
    assert made.task.tech_env.basis == "직군 기본 코딩 템플릿" and made.flags == [
        "가상 골격",
        "가상 슬롯",
    ]
    # 단계마다 다시 만든 맥락도 같은 설정 (기준 답안·템플릿 기술 환경) — 끊긴 단계부터 이어도 같은 입력
    assert seen["request_ctx"] == seen["slots_ctx"] == (True, "직군 기본 코딩 템플릿")
    three = PROFILE.model_copy(
        update={
            "sub": "sw.backend",
            "competencies": [
                PostingCompetency(competency_id=cid, label=label, primary=True)
                for cid, label in COMPETENCIES
            ],
        }
    )
    with pytest.raises(TaskGenerationFailed):  # 생성된 과제가 고른 역량(3개) 중 일부만 잼
        await maker.feature(TaskRequest(three, [], incident, template, task_id="t"))
    # 뼈대가 이미 역량을 빠뜨렸으면 기능형 초안 LLM 을 부르지 않는다 (설계 검사 #332 S-F7)
    assert seen["feature_calls"] == 1


async def test_selecting_the_same_competencies_again_keeps_the_task(task_session) -> None:
    session, _, _ = task_session
    spec = (await generated(session))["spec"]
    revision = session.revision
    again = await session.post("competencies", competency_ids=SELECTED)
    assert again.status_code == 200 and again.json()["spec"] == spec
    assert session.revision == revision  # 저장하지 않음 (두 번 누름 등)
    other = await session.post("competencies", competency_ids=["comp:api", "comp:test"])
    assert other.status_code == 200 and other.json()["spec"] is None


# ================================================================ 누설·토큰 검사


def test_leak_check_covers_every_visible_text_but_not_grading_fields() -> None:
    incident = known_incident()
    clean = fake_task(PROFILE, "t", scenario="가상 배송 서비스 문의")
    assert answer_leak_flags(clean, incident) == []
    # 채점·승인용 칸(유지할 구조·함정·행동 기준)은 지원자에게 보이지 않는다
    hidden = clean.model_copy(
        update={
            "invariant": ANSWER_LINE,
            "traps": [Trap(trap_id="t1", description=ANSWER_LINE, why_ai_fails="가상")],
        }
    )
    assert answer_leak_flags(hidden, incident) == []
    # 짧은 겹침(공백·문장부호 빼고 14자 미만)은 표시하지 않는다
    short = clean.model_copy(update={"scenario": "상태가 중복 저장되면 곤란하다"})
    assert answer_leak_flags(short, incident) == []
    # 확장 슬롯 — 줄바꿈이 끼어도 잡는다
    with_slot = clean.model_copy(
        update={"slots": [slot_task(PROFILE, "슬롯 상황: 상태가 중복\n저장되지 않아야 한다")]}
    )
    [flag] = answer_leak_flags(with_slot, incident)
    assert flag.startswith(FLAG_ANSWER_LEAK) and "slots[s1].scenario" in flag
    # 자료 내용·짚은 질문의 답 (지원자가 정확히 물으면 그대로 준다)
    in_artifact = clean.model_copy(
        update={
            "artifacts": [
                *clean.artifacts[:2],
                Artifact(
                    artifact_id="a3", title="메모", content=f"- {ANSWER_LINE}", role="support"
                ),
            ]
        }
    )
    [flag] = answer_leak_flags(in_artifact, incident)
    assert "artifacts[a3].content" in flag
    answered = [
        TargetedQuestion(
            question_id="q1",
            question="가상 질문",
            hidden_condition="가상 조건",
            answer=f"네, {ANSWER_LINE}",
        )
    ]
    [flag] = answer_leak_flags(clean, incident, answered)
    assert "targeted_questions[q1].answer" in flag
    # 기준 답안이 없는 사례는 검사할 것이 없다
    assert (
        answer_leak_flags(with_slot, incident.model_copy(update={"known_incident_cases": []})) == []
    )


def test_cjk_in_visible_text_is_flagged_and_recomputed() -> None:
    """#352 M12: 지원자에게 보이는 글(짚은 질문의 답 포함)의 한자 — 칸 경로만 싣고, 글을 고치면 다시 계산해 빠진다. 숨은 칸은 보지 않는다."""
    from task_spec.interview.task import FLAG_CJK_VISIBLE, cjk_flags

    task = fake_task(PROFILE, "t", scenario="가상 배송 服务 요청")
    [flag] = cjk_flags(task)
    assert flag.startswith(FLAG_CJK_VISIBLE) and "scenario" in flag and "服务" not in flag
    assert (
        cjk_flags(task.model_copy(update={"scenario": "가상 배송", "invariant": "库存 규칙"})) == []
    )
    clean = task.model_copy(update={"scenario": "가상 배송 요청"})
    flags = with_content_flags(["다른 표시", flag], clean, known_incident())
    assert flags == ["다른 표시"]
    answered = [
        TargetedQuestion(
            question_id="q1", question="가?", hidden_condition="나", answer="确认 범위"
        )
    ]
    [shown] = cjk_flags(clean, answered)
    assert "targeted_questions[q1].answer" in shown


def test_tokens_left_in_visible_text_are_flagged() -> None:
    task = fake_task(PROFILE, "t", scenario="[ORG_1] 의 배송 서비스")
    [flag] = token_flags(task)
    assert flag.startswith(FLAG_TOKEN_VISIBLE) and "scenario" in flag
    hidden_only = task.model_copy(update={"scenario": "가상 배송", "invariant": "[ORG_1] 규칙"})
    assert token_flags(hidden_only) == []  # 숨은 칸은 지원자에게 보이지 않는다


URL = "https://cdn.example-media.io/avatars/101.jpg"  # 가상 — LLM 이 API 응답 예시에 지어 쓴 꼴


def test_contact_patterns_in_the_answer_draft_input_are_flagged() -> None:
    """답할 범위 초안이 LLM 에 다시 보내는 칸만 본다 — 걸린 칸 경로를 적고, 고치면 빠진다."""
    task = fake_task(PROFILE, "t", scenario="가상 배송", memo=f'응답 예: {{"avatar": "{URL}"}}')
    _, targeted = questions_for(task)
    [flag] = contact_pattern_flags(task, targeted)
    assert flag.startswith(FLAG_CONTACT_PATTERN) and "(artifacts[a3].content)" in flag
    # 10자리 유닉스 타임스탬프도 휴대전화 형식에 걸린다 (입력 검사와 같은 판정이라 문구에 적어 둔다)
    stamped = task.model_copy(update={"artifacts": [*task.artifacts[:2]]})
    stamped = stamped.model_copy(update={"scenario": "기록 timestamp=1732600000"})
    assert "(scenario)" in contact_pattern_flags(stamped)[0]
    hidden = [targeted[0].model_copy(update={"hidden_condition": f"{URL} 검증"})]
    assert "targeted_questions[q1].hidden_condition" in contact_pattern_flags(stamped, hidden)[0]


def test_contact_patterns_outside_the_answer_draft_input_are_not_flagged() -> None:
    """확장 슬롯·숨은 칸은 다시 LLM 에 가지 않고 지어낸 예시 값이라 표시하지 않는다. 시스템 id 는 가린 뒤 본다."""
    slot = slot_task(PROFILE, f"이미지는 {URL} 에서 받는다")
    task = fake_task(
        PROFILE,
        "t",
        scenario="사례 co:sw.backend:0123456789ab 의 항목 00000000-0000-4000-8000-000000000001",
        slots=[slot],
    ).model_copy(update={"invariant": f"{URL} 형식 유지"})
    _, targeted = questions_for(task)
    assert contact_pattern_flags(task, targeted) == []


def test_flagged_fields_are_the_fields_the_answer_draft_sends() -> None:
    """표시가 보는 글 = 초안 입력(TARGETED_TASK_FIELDS)의 모든 글 + 숨은 조건 — 칸 목록이 둘로 갈라지지 않게."""
    task = fake_task(PROFILE, "t", scenario="가상 배송")
    _, targeted = questions_for(task)

    def leaves(value: Any) -> list[str]:
        if isinstance(value, str):
            return [value]
        items = value.values() if isinstance(value, dict) else value
        return [s for item in items for s in leaves(item)]

    sent = leaves(task.model_dump(mode="json", include=TARGETED_TASK_FIELDS))
    texts = targeted_draft_texts(task, targeted)
    assert sorted(t for _, t in texts) == sorted([*sent, *(q.hidden_condition for q in targeted)])
    assert all("_id" not in path.rsplit(".", 1)[-1] for path, _ in texts)  # id 칸은 경로에만


def test_recomputing_drops_computed_flags_saved_in_the_old_wording() -> None:
    """2026-11-23 문구를 바꾸기 전에 저장된 인터뷰 과제 — 다시 계산할 때 옛 문구 표시도 지워 두 판이 함께 남지 않는다."""
    old_leak = "기준 답안 문장이 지원자에게 보이는 글에 들어감 — 채점 근거가 새지 않았는지 승인자 확인 필요"
    old_token = "지원자에게 보이는 글에 가명화 토큰([ORG_1] 같은)이 있음 — 지원자에게 그대로 보이므로 소재를 바꾸거나 지워 주세요"
    task = fake_task(PROFILE, "t", scenario="[ORG_1] 의 배송 서비스")
    saved = [f"{old_leak} (scenario)", f"{old_token} (scenario)", "다른 표시"]
    flags = with_content_flags(saved, task, known_incident())
    assert flags[0] == "다른 표시"
    assert not any(f.startswith((old_leak, old_token)) for f in flags)
    [token] = [f for f in flags if f.startswith(FLAG_TOKEN_VISIBLE)]  # 지금 글 기준으로 다시 붙는다
    assert "scenario" in token
    assert not any(f.startswith(FLAG_ANSWER_LEAK) for f in flags)  # 기준 답안은 지금 글에 없다


def test_interview_flag_replaces_a_company_flag_in_the_old_wording() -> None:
    """생성 중에 문구가 바뀐 초안 — 옛 문구의 회사 사례 표시도 인터뷰 사례 표시로 바꾼다."""
    incident = known_incident()
    task = fake_task(PROFILE, "t", scenario="가상 배송").model_copy(
        update={
            "source_incident": incident.incident_id,
            "review_flags": [FLAG_COMPANY_INCIDENT_LEGACY, FLAG_COMPANY_INCIDENT],
        }
    )
    assert with_interview_flag(task, incident).review_flags == [FLAG_INTERVIEW_INCIDENT]


def test_seed_block_carries_reference_answers_only_when_asked() -> None:
    """기준 답안은 인터뷰 공고 자신의 생성에만 — 같은 사례를 다른 공고가 쓰는 기본 경로에는 없다."""
    incident = known_incident()
    assert ANSWER_LINE not in seed_block(incident)
    with_answers = seed_block(incident, answers=True)
    assert "기준 답안 (채점자용)" in with_answers and ANSWER_LINE in with_answers


def test_questions_follow_artifacts_and_hidden_conditions() -> None:
    task = fake_task(PROFILE, "t", scenario="가상")
    general, targeted = questions_for(task)
    assert [q.artifact_ids for q in general] == [["a1", "a2", "a3"], ["a1"]]
    assert [(q.question_id, q.hidden_condition) for q in targeted] == [("q1", "요청 식별자 검증")]
    assert questions_for(task.model_copy(update={"artifacts": []})) == ([], [])


def test_pseudonymize_changes_touches_only_changed_text() -> None:
    seen: list[str] = []

    def fake(text: str) -> str:
        seen.append(text)
        return f"<{text}>"

    old = {
        "title": "그대로",
        "artifacts": [
            {"artifact_id": "a1", "content": "자료 1"},
            {"artifact_id": "a2", "content": "자료 2"},
        ],
    }
    new = {
        "title": "그대로",
        "artifacts": [
            {"artifact_id": "a2", "content": "자료 2"},  # 순서만 바뀜 — id 로 짝짓는다
            {"artifact_id": "a1", "content": "고친 자료"},
            {"artifact_id": "a3", "content": "새 자료"},
        ],
        "새 칸": "값",
    }
    out = pseudonymize_changes(new, old, fake)
    assert out["title"] == "그대로" and out["artifacts"][0] == {
        "artifact_id": "a2",
        "content": "자료 2",
    }
    assert out["artifacts"][1] == {"artifact_id": "a1", "content": "<고친 자료>"}
    # 새 항목과 새 dict 키는 키까지 전부 가명화한다 (키도 글)
    assert out["artifacts"][2] == {"<artifact_id>": "<a3>", "<content>": "<새 자료>"}
    assert out["<새 칸>"] == "<값>"
    assert "그대로" not in seen and "자료 2" not in seen


# ================================================================ 답할 범위


async def test_answers_are_pseudonymized_and_checked_for_leaks(task_session) -> None:
    session, _, _ = task_session
    await generated(session)
    saved = await session.post(
        "answers", answers={"q1": "ops@example.com 담당에게 확인한 범위까지만 알려 준다"}
    )
    assert saved.status_code == 200, saved.text
    spec = saved.json()["spec"]
    answer = spec["targeted_questions"][0]["answer"]
    assert answer.startswith("[CONTACT_1]") and "@" not in answer
    # 답은 지원자에게 그대로 나간다 — 남은 토큰을 표시
    assert any(
        f.startswith(FLAG_TOKEN_VISIBLE) and "targeted_questions[q1].answer" in f
        for f in spec["review_flags"]
    )
    leaked = await session.post("answers", answers={"q1": f"네, {ANSWER_LINE}는 조건입니다"})
    flags = leaked.json()["spec"]["review_flags"]
    assert any(
        f.startswith(FLAG_ANSWER_LEAK) and "targeted_questions[q1].answer" in f for f in flags
    )
    assert not any(f.startswith(FLAG_TOKEN_VISIBLE) for f in flags)
    fixed = await session.post(
        "answers", answers={"q1": "자료로 확인할 수 있는 범위까지만 알려 준다"}
    )
    assert not any(
        f.startswith((FLAG_ANSWER_LEAK, FLAG_TOKEN_VISIBLE))
        for f in fixed.json()["spec"]["review_flags"]
    )
    assert "가상 생성기 표시" in fixed.json()["spec"]["review_flags"]
    assert (await session.post("answers", answers={"q9": "없는 질문"})).status_code == 422
    assert (await session.post("answers", answers={"q1": "가" * 1001})).status_code == 422
    assert (await session.post("answers", answers={})).status_code == 422


async def test_targeted_answer_draft_retries_on_artifact_ids_and_copied_answers(
    task_session,
) -> None:
    session, _, _ = task_session
    await generated(session)
    revision = session.revision
    question = "요청 식별자를 꼭 검증해야 하나요?"
    session.backend.push(draft("a2 자료를 보면 된다"), draft("저장 결과 자료로 확인할 수 있습니다"))
    first = await session.post("answers/q1/draft", question=question)
    assert first.status_code == 200, first.text
    assert first.json() == {"question_id": "q1", "answer": "저장 결과 자료로 확인할 수 있습니다"}
    session.backend.push(
        draft(f"{ANSWER_LINE}는 꼭 지켜야 합니다"), draft("요청 기록으로 확인합니다")
    )
    second = await session.post("answers/q1/draft", question=question)
    assert second.json()["answer"] == "요청 기록으로 확인합니다"
    # 한자가 섞인 초안은 형식 재요청으로 한 번 더 받는다 (llm/hanja — 2026-11-30 사용자 '한자는 막는다')
    session.backend.push(draft("저장 结果 자료로 확인합니다"), draft("저장 결과 자료로 확인합니다"))
    third = await session.post("answers/q1/draft", question=question)
    assert third.json()["answer"] == "저장 결과 자료로 확인합니다"
    # 질문에 있던 한자를 옮긴 것은 받는다 — 두 번 모두 막혀 원인 없는 503 이 되지 않게 (반박 검토 A1-4)
    session.backend.push(draft("갱신(更新) 결과 자료로 확인합니다"))
    echoed = await session.post(
        "answers/q1/draft", question="갱신(更新) 결과를 꼭 확인해야 하나요?"
    )
    assert echoed.json()["answer"] == "갱신(更新) 결과 자료로 확인합니다"
    # 두 번째에도 섞이면 막는다 — 초안을 주지 않고 다시 시도 안내 (503)
    session.backend.push(draft("저장 结果 자료"), draft("저장 结果 자료로 확인"))
    blocked = await session.post("answers/q1/draft", question=question)
    assert blocked.status_code == 503 and blocked.json()["error"]["code"] == "service_unavailable"
    session.backend.push(draft(ANSWER_LINE), draft(f"다시 말해 {ANSWER_LINE}"))
    failed = await session.post("answers/q1/draft", question=question)
    assert failed.status_code == 503 and failed.json()["error"]["code"] == "service_unavailable"
    assert session.revision == revision  # 초안은 저장하지 않는다


async def test_generated_contact_patterns_are_flagged_and_name_the_field_on_answer_draft(
    task_session,
) -> None:
    """LLM 이 과제 자료에 지어 쓴 URL — 생성 때 표시하고, 답할 범위 초안은 LLM 을 부르지 않고 고칠 칸을 422 로 알린다
    (예전엔 입력 검사에서 매번 거절돼 503 '다시 시도'). 담당자가 예시 값을 바꾸면 표시가 빠지고 초안이 나온다."""
    session, maker, _ = task_session
    maker.memo = f'응답 예: {{"avatar": "{URL}"}}'
    spec = (await generated(session))["spec"]
    [flag] = [f for f in spec["review_flags"] if f.startswith(FLAG_CONTACT_PATTERN)]
    assert "(artifacts[a3].content)" in flag
    calls = len(session.backend.prompts)
    question = "이미지 주소도 알려 주나요?"
    blocked = await session.post("answers/q1/draft", question=question)
    assert blocked.status_code == 422 and "artifacts[a3].content" in blocked.text
    assert len(session.backend.prompts) == calls  # LLM 을 부르지 않는다
    task = copy.deepcopy(spec["common_task"])
    task["artifacts"][2]["content"] = '응답 예: {"avatar": "<이미지 주소>"}'
    revised = await session.post("revise", target="common", note="예시 값 바꿈", task=task)
    assert revised.status_code == 200, revised.text
    body = revised.json()["spec"]
    assert not any(f.startswith(FLAG_CONTACT_PATTERN) for f in body["review_flags"])
    session.backend.push(draft("자료로 확인할 수 있는 범위만"))
    ok = await session.post("answers/q1/draft", question=question)
    assert ok.status_code == 200, ok.text
    # 초안 입력은 칸마다 검사하지만 LLM 에 가는 글은 예전(model_dump_json)과 같다
    edited = TaskItem.model_validate(body["common_task"])
    assert edited.model_dump_json(include=TARGETED_TASK_FIELDS) in session.backend.prompts[-1]


async def test_generation_flags_contact_patterns_in_hidden_conditions(task_session) -> None:
    """짚은 질문의 숨은 조건도 답 초안 입력이다 — 생성 마무리가 짚은 질문까지 넘겨 표시를 계산한다."""
    session, maker, _ = task_session
    maker.observed = f"{URL} 형식 검증"
    spec = (await generated(session))["spec"]
    [flag] = [f for f in spec["review_flags"] if f.startswith(FLAG_CONTACT_PATTERN)]
    assert "(targeted_questions[q1].hidden_condition)" in flag


# ================================================================ 과제·질문 고치기


async def test_revise_common_pseudonymizes_edits_and_recomputes_criteria(task_session) -> None:
    session, maker, common = task_session
    maker.slot_scenario = "가상 확장 문항 상황"
    spec = (await generated(session))["spec"]
    assert (
        await session.post("answers", answers={"q1": "자료로 확인할 수 있는 범위만"})
    ).status_code == 200
    task = copy.deepcopy(spec["common_task"])
    task["scenario"] = "ops@example.com 으로 들어온 가상 문의를 처리한다"
    task["behavioral_anchors"]["level_1"]["behavior"] = "가상 수준 1 (고침)"
    response = await session.post("revise", target="common", note="상황 수정", task=task)
    assert response.status_code == 200, response.text
    body = response.json()["spec"]
    edited = body["common_task"]
    assert (
        edited["scenario"].startswith("[CONTACT_1]")
        and edited["title"] == spec["common_task"]["title"]
    )
    assert body["evaluation_criteria"][0] == "수준 1: 가상 수준 1 (고침)"
    # 자료·숨은 조건이 그대로면 담당자가 정한 답과 질문을 둔다
    assert body["targeted_questions"][0]["answer"] == "자료로 확인할 수 있는 범위만"
    assert body["general_questions"] == spec["general_questions"]
    assert any(f.startswith(FLAG_TOKEN_VISIBLE) and "scenario" in f for f in body["review_flags"])
    stored = next(r for r in common.rows if r["id"] == edited["task_id"])
    assert TaskItem.model_validate(stored["task"]).scenario == edited["scenario"]


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("target_competencies", lambda t: t["target_competencies"][:1]),
        ("tech_env", lambda t: {**t["tech_env"], "languages": ["Kotlin"]}),
        ("source_incident", lambda t: "pub:sw.backend:gasang"),
        ("slots", lambda t: []),
        ("behavioral_anchors", lambda t: None),
    ],
)
async def test_revise_common_keeps_the_frame(task_session, name: str, value: Any) -> None:
    session, maker, common = task_session
    maker.slot_scenario = "가상 확장 문항 상황"
    spec = (await generated(session))["spec"]
    rows = len(common.rows)
    task = copy.deepcopy(spec["common_task"])
    task[name] = value(task)
    response = await session.post("revise", target="common", note="뼈대 변경", task=task)
    assert response.status_code == 422, response.text
    assert len(common.rows) == rows  # 새 판을 저장하지 않는다


async def test_revising_the_leaking_text_clears_the_leak_flag(task_session) -> None:
    session, maker, _ = task_session
    maker.scenario = f"지원자는 다음을 지켜야 한다: {ANSWER_LINE}."
    spec = (await generated(session))["spec"]
    assert any(f.startswith(FLAG_ANSWER_LEAK) and "scenario" in f for f in spec["review_flags"])
    task = {**spec["common_task"], "scenario": "가상 배송 서비스에서 상태 기록 문의가 들어왔다."}
    response = await session.post("revise", target="common", note="누설 문장 고침", task=task)
    assert response.status_code == 200, response.text
    flags = response.json()["spec"]["review_flags"]
    assert not any(f.startswith(FLAG_ANSWER_LEAK) for f in flags)
    assert "가상 생성기 표시" in flags and FLAG_INTERVIEW_INCIDENT in flags


async def test_an_edit_that_overflows_after_pseudonymization_names_only_the_field(
    task_session,
) -> None:
    session, _, _ = task_session
    spec = (await generated(session))["spec"]
    text = "가" * 293 + " x@y.io"  # 300자 — 가명화하면 [CONTACT_1] 로 늘어 305자
    task = {**spec["common_task"], "requirements": [{"req_id": "r1", "text": text}]}
    response = await session.post("revise", target="common", note="요구 추가", task=task)
    assert response.status_code == 422, response.text
    message = response.json()["error"]["message"]
    assert "requirements.0.text" in message and "x@y.io" not in message and "가가" not in message


async def test_revise_questions_resets_answers(task_session) -> None:
    session, _, _ = task_session
    spec = (await generated(session))["spec"]
    await session.post("answers", answers={"q1": f"네, {ANSWER_LINE}"})
    targeted = [{**spec["targeted_questions"][0], "question": "식별자 검증 범위를 물으면?"}]
    response = await session.post(
        "revise", target="questions", note="질문 다듬기", targeted_questions=targeted
    )
    assert response.status_code == 200, response.text
    body = response.json()["spec"]
    q = body["targeted_questions"][0]
    assert q["question"] == "식별자 검증 범위를 물으면?" and q["answer"] is None
    assert not any(
        f.startswith(FLAG_ANSWER_LEAK) for f in body["review_flags"]
    )  # 지운 답의 표시도 뺀다
    wrong = [{**spec["general_questions"][0], "artifact_ids": ["a9"]}]
    assert (
        await session.post("revise", target="questions", note="자료 바꿈", general_questions=wrong)
    ).status_code == 422


async def test_going_back_drops_the_generated_task(task_session) -> None:
    session, _, _ = task_session
    await generated(session)
    response = await session.post("revise", target="success", note="성공 기준 보완")
    assert response.status_code == 200
    body = response.json()
    assert (
        body["spec"] is None
        and body["competency_ids"] == []
        and body["stage"] == "success_interview"
    )


async def test_generate_is_not_ready_without_feature_seed_current(
    tmp_path: Path, detectors
) -> None:
    root = tmp_path / "prompts"
    prompts = prompts_with_current(tmp_path)
    (root / "interview_feature_seed" / "CURRENT").unlink()
    service, backend, store, postings, clock = make_service(
        tmp_path,
        detectors,
        prompts=prompts,
        tasks=FakeTaskMaker(),
        common_store=InMemoryCommonStore(),
    )
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        session = Session(client, backend, service, store, postings, tmp_path, clock)
        await confirmed(session)
        assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
        response = await session.post("generate", competency_ids=SELECTED)
    assert response.status_code == 503 and response.json()["error"]["code"] == "interview_not_ready"


# ================================================================ 검토 표시 — ⑧ 화면·고치기

# 합친 표시 문장 안에도 '; ' 가 있다 (spec/draft.py 방해 자료 수 문제) — 쪼개지 않고 통째로 다룬다
SLOT_INVALID = (
    FLAG_DRAFT_INVALID
    + "방해 자료가 모자람 — 핵심 1개·보조 1개·방해 2개: 가상 이유 하나; 가상 이유 둘"
)
TASK_INVALID = FLAG_DRAFT_INVALID + "원 사례의 원인 용어가 1·2단계 자료 제목에 나옴: 가상 용어"
REQUEST_INVALID = REQUEST_FLAG_INVALID + "가상 참조 문제"
REPAIRED = FLAG_DRAFT_REPAIRED + "가상 고침"


def _with_flags(maker: FakeTaskMaker) -> None:
    maker.slot_scenario = "가상 확장 문항 상황"
    maker.task_flags = [TASK_INVALID, REQUEST_INVALID, REPAIRED]
    maker.slot_flags = [SLOT_INVALID]


def _slot_shown(spec: dict[str, Any], flag: str) -> str:
    label = spec["extension_slots"][0]["target_competencies"][0]["label"]
    return f"{flag} (확장 슬롯 s1 · {label})"


async def _revise(session: Session, task: dict[str, Any]) -> dict[str, Any]:
    response = await session.post("revise", target="common", note="가상 고침", task=task)
    assert response.status_code == 200, response.text
    return response.json()["spec"]


def _counts(flags: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in flags:
        out[flag_base(f)] = out.get(flag_base(f), 0) + 1
    return out


def test_slot_tail_and_stale_tail_come_off_even_with_parentheses_in_the_label() -> None:
    slot = slot_task(PROFILE, "가상 상황").model_copy(
        update={
            "target_competencies": [TargetCompetency(competency_id="comp:x", label="설계(모델링)")],
            "review_flags": mark_stale([SLOT_INVALID, REPAIRED]),
        }
    )
    shown = shown_slot_flags(fake_task(PROFILE, "t1", scenario="가상 상황", slots=[slot]))
    assert shown == [
        SLOT_INVALID + FLAG_STALE_TAIL + " (확장 슬롯 s1 · 설계(모델링))",
        REPAIRED + " (확장 슬롯 s1 · 설계(모델링))",  # 사실 기록은 수정 전 판정이 아니다
    ]
    assert [flag_base(f) for f in shown] == [SLOT_INVALID, REPAIRED]
    assert flag_base("가상 표시 (참고)") == "가상 표시 (참고)"
    assert mark_stale(mark_stale([TASK_INVALID])) == [TASK_INVALID + FLAG_STALE_TAIL]


async def test_slot_flags_show_on_the_review_screen_right_after_generation(task_session) -> None:
    """Wing ⑧ 화면은 spec.review_flags 만 보여 준다 — 예전에는 슬롯 문제가 고친 뒤에야 나타나 모른 채 승인됐다."""
    session, maker, _ = task_session
    _with_flags(maker)
    spec = (await generated(session))["spec"]
    assert [f for f in spec["review_flags"] if flag_base(f) == SLOT_INVALID] == [
        _slot_shown(spec, SLOT_INVALID)
    ]
    # 슬롯에 저장하는 문장은 그대로 (꼬리말은 화면용)
    assert spec["extension_slots"][0]["review_flags"] == [SLOT_INVALID]


async def test_flags_sent_back_by_the_screen_are_ignored(task_session) -> None:
    session, maker, _ = task_session
    _with_flags(maker)
    spec = (await generated(session))["spec"]
    task = copy.deepcopy(spec["common_task"])
    task["review_flags"] = ["가상 화면 표시"]
    task["slots"][0]["review_flags"] = []
    body = await _revise(session, task)
    # 글은 그대로라 꼬리말도 없다 — 표시만 지우거나 바꿔 보내도 서버 것이 남는다
    assert body["common_task"]["review_flags"] == spec["common_task"]["review_flags"]
    assert body["extension_slots"][0]["review_flags"] == [SLOT_INVALID]
    assert sorted(body["review_flags"]) == sorted(spec["review_flags"])


async def test_editing_the_task_marks_its_judgments_as_before_the_edit(task_session) -> None:
    session, maker, common = task_session
    _with_flags(maker)
    spec = (await generated(session))["spec"]
    task = {**spec["common_task"], "title": "가상 배송 상태 기록 기능 (고침)"}
    body = await _revise(session, task)
    flags = body["common_task"]["review_flags"]
    assert TASK_INVALID + FLAG_STALE_TAIL in flags and TASK_INVALID not in flags
    assert REQUEST_INVALID + FLAG_STALE_TAIL in flags
    assert REPAIRED in flags  # 사실 기록은 그대로
    assert body["extension_slots"][0]["review_flags"] == [SLOT_INVALID]  # 안 고친 슬롯
    shown = body["review_flags"]
    # 꼬리말이라 머리말 묶음(Wing analysis-flags·서버 startswith)이 그대로
    assert [f for f in shown if f.startswith("요청 글·사실")] == [REQUEST_INVALID + FLAG_STALE_TAIL]
    assert TASK_INVALID + FLAG_STALE_TAIL in shown and TASK_INVALID not in shown
    # 빌드·평가 키트는 저장된 과제 표시를 가져간다 (merged_flags) — 거기서도 수정 전 판정으로
    stored = next(r for r in common.rows if r["id"] == body["common_task"]["task_id"])
    assert TASK_INVALID + FLAG_STALE_TAIL in TaskItem.model_validate(stored["task"]).review_flags


async def test_editing_twice_keeps_one_of_each_flag(task_session) -> None:
    session, maker, _ = task_session
    _with_flags(maker)
    spec = (await generated(session))["spec"]
    slot_edit = copy.deepcopy(spec["common_task"])
    slot_edit["slots"][0]["scenario"] = "가상 확장 문항 상황 (고침)"
    first = await _revise(session, slot_edit)
    assert first["extension_slots"][0]["review_flags"] == [SLOT_INVALID + FLAG_STALE_TAIL]
    assert TASK_INVALID in first["common_task"]["review_flags"]  # 공통 과제 글은 안 고침
    second = await _revise(session, {**first["common_task"], "title": "가상 제목 (고침)"})
    third = await _revise(session, {**second["common_task"], "title": "가상 제목 (다시 고침)"})
    for body in (second, third):
        shown = body["review_flags"]
        assert len(shown) == len(set(shown))
        assert all(n == 1 for n in _counts(shown).values()), shown
        # 한 번 붙은 꼬리말은 다음 고치기에도 남고, 순서는 '본문 + 수정 전 판정 + 확장 슬롯'
        assert _slot_shown(body, SLOT_INVALID + FLAG_STALE_TAIL) in shown
        assert TASK_INVALID + FLAG_STALE_TAIL in shown
    assert sorted(second["review_flags"]) == sorted(third["review_flags"])


async def test_editing_a_spec_saved_with_bare_slot_flags_leaves_no_duplicate(
    task_session, monkeypatch
) -> None:
    """이 변경 전 판은 고치기가 슬롯 표시를 꼬리말 없이 spec.review_flags 에 섞었다 — 그 명세를 고쳐도 한 번만."""
    session, maker, _ = task_session
    _with_flags(maker)
    monkeypatch.setattr(
        service_module,
        "shown_slot_flags",
        lambda task: [f for s in task.slots for f in s.review_flags],
    )
    spec = (await generated(session))["spec"]
    assert SLOT_INVALID in spec["review_flags"]
    monkeypatch.undo()
    body = await _revise(session, {**spec["common_task"], "title": "가상 제목 (고침)"})
    assert [f for f in body["review_flags"] if flag_base(f) == SLOT_INVALID] == [
        _slot_shown(body, SLOT_INVALID)
    ]


# ================================================================ 백그라운드 생성 (#280)


async def _started(session: Session, maker: FakeTaskMaker) -> dict[str, Any]:
    """역량을 고르고 과제 만들기를 시작해 기능형 초안 단계에서 멈춘다 (maker.gate)."""
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.gate = asyncio.Event()
    session.backend.push(Completion(feature_seed_output()))
    started = await session.post("generate", competency_ids=SELECTED)
    assert started.status_code == 202, started.text
    await maker.entered.wait()
    return started.json()


def _runner(session: Session) -> InterviewGenerationRunner:
    runner = session.service.generation
    assert isinstance(runner, InterviewGenerationRunner)
    return runner


async def test_generation_runs_in_background_and_blocks_changes_until_done(task_session) -> None:
    session, maker, common = task_session
    started = await _started(session, maker)
    generation = started["generation"]
    assert generation["status"] == "running" and generation["competency_ids"] == SELECTED
    # 요약만 — 단계 산출물(재료 사례·과제 초안) 사본은 싣지 않는다 (개인정보 점검 I1)
    assert set(generation) == {"status", "thread_id", "started_at", "competency_ids", "reason"}
    assert started["stage"] == "competencies" and started["spec"] is None  # 과제는 아직
    progress = (await session.client.get(f"/interviews/{session.interview_id}/generation")).json()
    assert progress["status"] == "running" and progress["current_node"] == "feature"
    assert progress["revision"] == session.revision
    # 새로고침해도 생성 중이 보인다
    view = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert view["generation"]["status"] == "running"
    # 생성 중에는 그 인터뷰를 바꾸지 않는다 — 임시 저장만 된다
    for blocked in (
        await session.post("generate", competency_ids=SELECTED),
        await session.post("competencies", competency_ids=SELECTED),
        await session.client.post(f"/interviews/{session.interview_id}/discard"),
    ):
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error"]["code"] == "interview_generating"
    drafts = await session.client.patch(
        f"/interviews/{session.interview_id}/drafts",
        json={
            "draft_revision": view["draft_revision"],
            "steps": {"8": {"values": {}, "applied": {}}},
        },
    )
    assert drafts.status_code == 200, drafts.text
    assert maker.gate is not None
    maker.gate.set()
    await _runner(session).wait(generation["thread_id"])
    done = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert (
        done["stage"] == "task_review" and done["spec"] is not None and done["generation"] is None
    )
    idle = (await session.client.get(f"/interviews/{session.interview_id}/generation")).json()
    assert idle["status"] == "idle" and idle["current_node"] is None
    assert len(maker.calls) == 1 and len(common.rows) == 1


async def test_failed_generation_resumes_from_the_failed_step(task_session) -> None:
    session, maker, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.fail = OutputRejected("가상 형식 오류")
    session.backend.push(Completion(feature_seed_output()))
    failed = (await session.generate(competency_ids=SELECTED)).json()
    assert failed["generation"]["status"] == "failed"
    progress = (await session.client.get(f"/interviews/{session.interview_id}/generation")).json()
    assert progress["status"] == "failed" and progress["current_node"] == "feature"
    prompts_before = len(session.backend.prompts)
    maker.fail = None
    resumed = await session.post("generation/resume")
    assert resumed.status_code == 202, resumed.text
    assert resumed.json()["generation"]["status"] == "running"
    assert resumed.json()["generation"]["reason"] is None
    await _runner(session).wait(failed["generation"]["thread_id"])
    done = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert done["stage"] == "task_review" and done["generation"] is None
    # 재료 정리(seed, LLM)는 다시 하지 않고 실패한 기능형 초안부터
    assert len(session.backend.prompts) == prompts_before and len(maker.calls) == 2
    assert len(common.rows) == 1


async def test_restart_leaves_an_interrupted_generation_that_resumes(task_session) -> None:
    session, maker, _ = task_session
    started = await _started(session, maker)
    before = _runner(session)
    await before.shutdown()  # 재시작·배포 — 기능형 초안 단계 중에 끊긴다
    maker.gate = None
    # 새 프로세스 — 같은 체크포인터에 새 실행기
    session.service.generation = InterviewGenerationRunner(
        interview_generate_graph(session.service, before._graph.checkpointer)
    )
    view = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert view["generation"]["status"] == "interrupted" and view["generation"]["reason"] is None
    progress = (await session.client.get(f"/interviews/{session.interview_id}/generation")).json()
    assert progress["status"] == "interrupted" and progress["current_node"] == "feature"
    assert (await session.post("generation/resume")).status_code == 202
    await _runner(session).wait(started["generation"]["thread_id"])
    done = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert done["stage"] == "task_review" and done["spec"] is not None
    assert len(maker.calls) == 2  # 끊긴 기능형 초안만 다시


async def test_choosing_competencies_again_drops_a_failed_generation(task_session) -> None:
    session, maker, _ = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.fail = OutputRejected("가상")
    session.backend.push(Completion(feature_seed_output()))
    failed = (await session.generate(competency_ids=SELECTED)).json()
    assert failed["generation"]["status"] == "failed"
    again = await session.post("competencies", competency_ids=["comp:api", "comp:test"])
    assert again.status_code == 200 and again.json()["generation"] is None
    gone = await session.post("generation/resume")
    assert gone.status_code == 409  # 버린 생성은 이어서 할 수 없다 — 새로 만든다


async def _gen_threads(session: Session) -> dict[str, set[str]]:
    """생성 thread → 체크포인트 상태의 칸 이름 (이름만 — 값은 보지 않는다)."""
    saver = _runner(session)._graph.checkpointer
    assert saver is not None
    found: dict[str, set[str]] = {}
    async for t in saver.alist(None):
        tid = t.config["configurable"]["thread_id"]
        if tid.startswith("interview-gen-"):
            found.setdefault(tid, set()).update(
                k for k in t.checkpoint["channel_values"] if not k.startswith(("__", "branch:"))
            )
    return found


async def _failed(session: Session, maker: FakeTaskMaker) -> dict[str, Any]:
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.fail = OutputRejected("가상")
    session.backend.push(Completion(feature_seed_output()))
    failed = (await session.generate(competency_ids=SELECTED)).json()
    assert failed["generation"]["status"] == "failed"
    return failed


async def test_generation_checkpoint_keeps_only_ids_and_is_forgotten_when_done(
    task_session,
) -> None:
    session, maker, _ = task_session
    failed = await _failed(session, maker)
    kept = await _gen_threads(session)  # 실패한 thread 는 이어서 하기에 남는다 — 칸은 id·결과뿐
    assert list(kept) == [failed["generation"]["thread_id"]]
    assert set().union(*kept.values()) <= {"interview_id", "thread_id", "result"}
    maker.fail = None
    assert (await session.post("generation/resume")).status_code == 202
    await _runner(session).wait(failed["generation"]["thread_id"])
    done = (await session.client.get(f"/interviews/{session.interview_id}")).json()
    assert done["stage"] == "task_review" and done["generation"] is None
    assert await _gen_threads(session) == {}  # 끝까지 갔으면 thread 를 지운다 (#280 I2)
    # 단계 산출물은 끝나면 인터뷰 상태에서도 비운다 (사본을 남기지 않는다)
    assert session.store.rows[session.interview_id].state.generation is None


@pytest.mark.parametrize("drop", ["regenerate", "competencies", "discard"])
async def test_dropping_a_failed_generation_forgets_its_thread(task_session, drop: str) -> None:
    """실패한 생성을 버리면(다시 만들기·역량 바꾸기·폐기) 그 thread 를 지운다 — 이어서 할 일이 없다 (#280 I2)."""
    session, maker, _ = task_session
    failed = await _failed(session, maker)
    old = failed["generation"]["thread_id"]
    assert old in await _gen_threads(session)
    if drop == "regenerate":
        maker.fail = None
        session.backend.push(Completion(feature_seed_output()))
        done = (await session.generate(competency_ids=SELECTED)).json()
        assert done["stage"] == "task_review"
    elif drop == "competencies":
        again = await session.post("competencies", competency_ids=["comp:api", "comp:test"])
        assert again.status_code == 200 and again.json()["generation"] is None
    else:
        discarded = await session.client.post(f"/interviews/{session.interview_id}/discard")
        assert discarded.status_code == 200
    assert old not in await _gen_threads(session)


async def test_first_step_reads_the_marker_saved_by_start(task_session, monkeypatch) -> None:
    """Postgres 처럼 저장이 이벤트 루프에 양보해도, 첫 단계는 시작이 저장한 생성 표시를 읽는다 — 저장 전 행을 읽으면
    stale 로 끝나 화면에 '중단됨'으로 남았다 (#280 개인정보 점검 I3)."""
    session, _, _ = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    original = session.store.save

    async def slow_save(*args: Any, **kwargs: Any) -> Any:
        for _ in range(50):  # DB 왕복 — 그 사이 막 띄운 그래프가 첫 단계까지 간다
            await asyncio.sleep(0)
        return await original(*args, **kwargs)

    monkeypatch.setattr(session.store, "save", slow_save)
    session.backend.push(Completion(feature_seed_output()))
    done = (await session.generate(competency_ids=SELECTED)).json()
    assert done["stage"] == "task_review" and done["generation"] is None, done["generation"]


async def test_discarding_drops_a_failed_generation_copy(task_session) -> None:
    """실패·중단한 생성의 산출물 사본은 폐기한 인터뷰 행에도 남기지 않는다 (개인정보 점검 L1)."""
    session, maker, _ = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    maker.fail = OutputRejected("가상")
    session.backend.push(Completion(feature_seed_output()))
    failed = (await session.generate(competency_ids=SELECTED)).json()
    assert failed["generation"]["status"] == "failed"
    assert session.store.rows[session.interview_id].state.generation is not None
    discarded = await session.client.post(f"/interviews/{session.interview_id}/discard")
    assert discarded.status_code == 200, discarded.text
    assert session.store.rows[session.interview_id].state.generation is None


def test_kept_competencies_follow_the_common_task_rule() -> None:
    """설계 검사 #332 S-F7: 공통 과제 뼈대는 주 역량을 먼저 담고 보조 역량은 2개를 채울 때만 — 역량 선택(⑦)이 같은 규칙으로 미리 본다."""
    from task_spec.interview.task import kept_competencies
    from task_spec.schemas import CompetencyEvidence, NcsUnitRef

    def comp(cid: str, primary: bool) -> PostingCompetency:
        return PostingCompetency(competency_id=cid, label=f"가상 {cid}", primary=primary)

    def ev(cid: str) -> CompetencyEvidence:
        unit = NcsUnitRef(unit_cl_cd=f"u-{cid}", name="가상 단위", scope="primary", n_criteria=3)
        return CompetencyEvidence(competency_id=cid, ncs_units=[unit])

    def kept(*comps: PostingCompetency) -> set[str]:
        profile = PROFILE.model_copy(update={"competencies": list(comps)})
        return set(kept_competencies(profile, [ev(c.competency_id) for c in comps]))

    assert kept(comp("p1", True), comp("p2", True)) == {"p1", "p2"}
    assert kept(comp("p1", True), comp("s1", False)) == {"p1", "s1"}
    assert kept(comp("p1", True), comp("p2", True), comp("s1", False)) == {"p1", "p2"}  # 보조 빠짐
    assert kept(comp("p1", True), comp("s1", False), comp("s2", False)) == {"p1", "s1"}  # 하나만


async def test_selecting_a_mix_the_common_task_cannot_hold_is_refused_at_once(
    task_session: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """설계 검사 #332 S-F7: 주 역량 하나 + 보조 역량 둘이면 뼈대가 보조 하나를 뺀다 — 과제 만들기 끝이 아니라 고를 때 알린다."""
    from task_spec.interview.task import CompetencyChoice
    from task_spec.schemas import CompetencyEvidence, NcsUnitRef

    session, maker, _ = task_session
    await confirmed(session)
    profile = await session.service.postings.profile(POSTING_ID)
    assert profile is not None
    mixed = profile.model_copy(
        update={
            "competencies": [
                c.model_copy(update={"primary": c.competency_id == "comp:api"})
                for c in profile.competencies
            ]
        }
    )

    async def mixed_profile(posting_id: str) -> PostingProfile:
        return mixed

    async def with_evidence(p: PostingProfile) -> CompetencyChoice:
        unit = NcsUnitRef(unit_cl_cd="u-가상", name="가상 단위", scope="primary", n_criteria=3)
        return CompetencyChoice(
            available=list(p.competencies),
            matches=[
                CompetencyEvidence(competency_id=c.competency_id, ncs_units=[unit])
                for c in p.competencies
            ],
            suggested=[],
        )

    monkeypatch.setattr(session.service.postings, "profile", mixed_profile)
    monkeypatch.setattr(maker, "competencies", with_evidence)
    refused = await session.post("competencies", competency_ids=[c for c, _ in COMPETENCIES])
    assert refused.status_code == 422, refused.text
    assert "제외" in refused.text and "가상 검증 설계" in refused.text
    fine = await session.post("competencies", competency_ids=["comp:api", "comp:retry"])
    assert fine.status_code == 200, fine.text


async def test_a_feature_seed_the_code_can_fit_goes_on_with_a_flag(task_session) -> None:
    """설계 검사 #332 S-F2: 템플릿 밖 실패 사유가 섞였어도 맞는 사유가 남으면 그것만, 모르는 조절값 이름은 빼고 계속 — 예전에는
    단계 실패로 멈추고 '이어서 하기'가 같은 호출을 되풀이했다. 고친 것은 검토 표시로 남긴다."""
    from task_spec.interview.task import FLAG_SEED_FIT

    session, maker, _ = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    manifest = coding_template("sw.backend").manifest
    code = manifest.failure_reasons[0].code
    param = manifest.harness_params[0].name
    session.backend.push(
        Completion(
            feature_seed_output(reasons=[code, "가상_없는_사유"], harness=[param, "가상_조절값"])
        )
    )
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "task_review", body
    feature = body["spec"]["coding_incident"]["feature"]
    assert feature["reasons"] == [code] and feature["harness"] == [param]
    flags = body["spec"]["review_flags"]
    assert any(f.startswith(FLAG_SEED_FIT) and "가상_없는_사유" in f for f in flags), flags
    assert any(f.startswith(FLAG_SEED_FIT) and "가상_조절값" in f for f in flags), flags


def test_seed_words_already_in_the_business_need_are_dropped_with_a_flag() -> None:
    """설계 검사 #332 S-F6: LLM 이 쓴 재료의 금지 낱말이 공개된 업무 요구에 나오면 뺀다 — 막으면 명세 검사가 고칠 수 없는 재요청을 낸다."""
    from task_spec.interview.task import FLAG_SEED_FIT, fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(leak_terms=["감사 기록", "커넥션 풀"])
    )
    fitted, notes = fit_seed_to_template(seed, manifest)
    assert fitted.leak_terms == ["커넥션 풀"]
    assert any(n.startswith(FLAG_SEED_FIT) and "감사 기록" in n for n in notes)


def test_material_names_with_hidden_words_are_dropped_or_trimmed() -> None:
    """#351 순서 3 (README 자료 종류 이름 규칙 — 프롬프트 지시만으로 막았다): 금지어·2단계 원인 개념이 이름(괄호 앞 — 명세 생성기가 자료
    제목으로 씀)에 있으면 그 자료를 빼고, 괄호 설명(본문 값 안내)에만 있으면 설명을 지운다. 운영 조건 단서가 든 1단계 자료는 빼면 단서가
    사라지므로 그대로 두고 표시한다 (예전보다 나빠지게 하지 않는다 — 명세 검사가 예전처럼 본다). 표시에는 자료 이름 대신 걸린 낱말을
    싣는다 (뺀 이름은 등록 검사를 거치지 않는다 — 반박 검토 8)."""
    from task_spec.interview.task import FLAG_SEED_FIT, fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    clue = "피크 시간대 커넥션풀 지표 (동시 처리 수)"  # 띄어쓰기 변형도 (반박 검토 1) — 단서어 '피크'·'동시 처리'
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            discoverable_by=[
                "운영 환경 설정 (DB 연결 최대값·요청 처리 스레드 수)",
                "커넥션 풀 설정 문서",
                clue,
                "평시 DB 연결 사용량 대시보드 (커넥션 고갈 직전)",
            ],
            stage2_evidence=[
                "DB 연결 상태 로그 (사용 중·유휴·대기 수)",
                "커넥션 풀 교착 로그",
                "DB 서버 자원 지표 (점유 대기 시간)",
            ],
        )
    )
    fitted, notes = fit_seed_to_template(seed, manifest)
    assert fitted.discoverable_by == [
        "운영 환경 설정 (DB 연결 최대값·요청 처리 스레드 수)",
        clue,
        "평시 DB 연결 사용량 대시보드",
    ]
    assert fitted.stage2_evidence == [
        "DB 연결 상태 로그 (사용 중·유휴·대기 수)",
        "DB 서버 자원 지표",
    ]
    mine = [n for n in notes if n.startswith(FLAG_SEED_FIT)]
    assert (
        f"{FLAG_SEED_FIT}1단계 자료 1개 제외 — 이름에 금지어·원인 용어 포함 ('커넥션 풀')" in mine
    )
    assert (
        f"{FLAG_SEED_FIT}1단계 자료 1개 괄호 설명 삭제 — 설명에 금지어·원인 용어 포함 ('커넥션 고갈')"
        in mine
    )
    assert any(
        n.startswith(f"{FLAG_SEED_FIT}1단계 자료 1개 유지 — 운영 조건 단서") and "'커넥션 풀'" in n
        for n in mine
    ), mine
    assert (
        f"{FLAG_SEED_FIT}1단계 자료 제목 확인 필요 — 명세가 자료 제목을 다시 요청할 수 있음" in mine
    )
    assert any(n.startswith(f"{FLAG_SEED_FIT}2단계 자료 1개 제외") for n in mine), mine
    assert any(n.startswith(f"{FLAG_SEED_FIT}2단계 자료 1개 괄호 설명 삭제") for n in mine), mine
    assert not any("교착 로그" in n or "설정 문서" in n for n in mine), "자료 이름은 싣지 않는다"
    FeatureSeed.model_validate(fitted.model_dump())  # 저장 뒤 다시 읽을 때와 같은 검증


def test_the_key_stage2_evidence_is_kept_and_hidden_terms_guard_stage2_names() -> None:
    """반박 검토 2: 2단계 핵심 증거(첫 항목)는 이름이 원인을 드러내도 빼지 않는다 — 빼면 다음 자료가 핵심이 되어 1단계 대조
    (stage2_kinds_in_stage1)가 뒤틀린다. 다시 받지도 않는다 (끝까지 생성 평가 12-01: 다시 받게 하자 예전에는 명세 재요청으로 넘어갔을
    표본이 실패) — 그대로 두고 표시한다. 설명만 지우면 핵심 그대로. 2단계 이름은 원 사례 원인 용어도 본다 — 명세 검사는 1단계 이름에
    나온 원인 용어만 제목에 허용한다 (반박 검토 1, A2-F6)."""
    from task_spec.interview.task import FLAG_SEED_FIT, fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    key = FeatureSeed.model_validate_json(
        feature_seed_output(stage2_evidence=["커넥션 풀 교착 로그", "DB 서버 자원 지표"])
    )
    fitted, notes = fit_seed_to_template(key, manifest)
    assert fitted.stage2_evidence == ["커넥션 풀 교착 로그", "DB 서버 자원 지표"]
    assert any(n.startswith(f"{FLAG_SEED_FIT}2단계 자료 1개 유지") for n in notes), notes
    assert (
        f"{FLAG_SEED_FIT}2단계 자료 제목 확인 필요 — 명세가 자료 제목을 다시 요청할 수 있음"
        in notes
    )
    trimmed = FeatureSeed.model_validate_json(
        feature_seed_output(
            stage2_evidence=["DB 연결 상태 로그 (커넥션 풀 교착)", "DB 서버 자원 지표"]
        )
    )
    fitted, _ = fit_seed_to_template(trimmed, manifest)
    assert fitted.stage2_evidence == ["DB 연결 상태 로그", "DB 서버 자원 지표"]
    hidden = FeatureSeed.model_validate_json(
        feature_seed_output(
            stage2_evidence=["DB 연결 상태 로그", "감사 기록 쓰기 지연 경보", "DB 서버 자원 지표"]
        )
    )
    fitted, _ = fit_seed_to_template(hidden, manifest, hidden_terms=["쓰기 지연"])
    assert fitted.stage2_evidence == ["DB 연결 상태 로그", "DB 서버 자원 지표"]
    # 1단계 이름에 나온 원인 용어는 제목에 허용되므로(title_allowed_text) 2단계에서도 보지 않는다
    shown = FeatureSeed.model_validate_json(
        feature_seed_output(
            discoverable_by=["쓰기 지연 지표", "평시 DB 연결 사용량 대시보드"],
            stage2_evidence=["DB 연결 상태 로그", "감사 기록 쓰기 지연 경보"],
        )
    )
    fitted, _ = fit_seed_to_template(shown, manifest, hidden_terms=["쓰기 지연"])
    assert fitted.stage2_evidence == ["DB 연결 상태 로그", "감사 기록 쓰기 지연 경보"]
    # 1단계 괄호 설명(본문 값 안내)에 든 원인 용어는 지운다 — 명세는 1단계 본문을 검사하지 않는다 (반박 검토 2차 M1)
    described = FeatureSeed.model_validate_json(
        feature_seed_output(
            discoverable_by=[
                "주문 테이블 설정 (쓰기 지연 허용 여부)",
                "평시 DB 연결 사용량 대시보드",
            ]
        )
    )
    fitted, notes = fit_seed_to_template(described, manifest, hidden_terms=["쓰기 지연"])
    assert fitted.discoverable_by == ["주문 테이블 설정", "평시 DB 연결 사용량 대시보드"]
    assert any("1단계 자료 1개 괄호 설명 삭제" in n and "'쓰기 지연'" in n for n in notes), notes


def test_hidden_terms_are_recomputed_when_a_stage1_name_drops() -> None:
    """반박 검토 3차 2: 1단계 이름이 구분 기호 꼴 원인 용어로 빠지면 그 이름 덕에 허용되던 원인 용어가 다시 원인 용어가 된다 — 명세 검사는
    맞춘 재료의 남은 1단계 이름으로 허용 글을 다시 계산하므로 2단계 이름도 그 기준으로 본다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            discoverable_by=["락 경합 데드락 지표", "평시 DB 연결 사용량 대시보드"],
            stage2_evidence=["DB 연결 상태 로그", "데드락 감지 로그", "DB 서버 자원 지표"],
        )
    )
    fitted, _ = fit_seed_to_template(seed, manifest, hidden_terms=["락-경합", "데드락"])
    assert fitted.discoverable_by == ["평시 DB 연결 사용량 대시보드"]
    assert fitted.stage2_evidence == ["DB 연결 상태 로그", "DB 서버 자원 지표"]


def test_only_the_leading_cause_terms_are_matched_without_word_boundaries() -> None:
    """반박 검토 2차 L2: 명세가 띄어쓰기·낱말 경계 없이 대조하는 것은 '먼저 말할 개념'으로 심는 2단계 원인 개념 앞 STAGE2_CONCEPT_TERMS 개
    뿐이다 — 나머지까지 넓히면 'CAS' 가 'Cassandra' 에 걸려 하지 않아도 될 거절(503)이 난다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed
    from task_spec.spec.feature import STAGE2_CONCEPT_TERMS

    assert STAGE2_CONCEPT_TERMS == 2
    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            stage2_cause_terms=["버전 충돌", "갱신 손실", "CAS"],
            stage2_evidence=["Cassandra 쓰기 오류 로그", "DB 서버 자원 지표"],
        )
    )
    fitted, _ = fit_seed_to_template(seed, manifest)
    assert fitted.stage2_evidence == ["Cassandra 쓰기 오류 로그", "DB 서버 자원 지표"]
    lead = FeatureSeed.model_validate_json(
        feature_seed_output(
            stage2_cause_terms=["CAS", "갱신 손실"],
            stage2_evidence=["DB 서버 자원 지표", "Cassandra 쓰기 오류 로그"],
        )
    )
    fitted, _ = fit_seed_to_template(lead, manifest)  # 앞 두 개는 명세 '먼저 말할 개념' 대조처럼
    assert fitted.stage2_evidence == ["DB 서버 자원 지표"]


def test_material_names_keep_words_the_business_need_already_shows() -> None:
    """업무 요구에 나온 말은 금지어에서 먼저 빠진다 (S-F6) — 그 말이 든 자료 이름은 그대로 둔다 (명세 검사도 그 말을 보지 않는다).
    자료가 모두 빠져야 하면(스키마 최소 1개) 그대로 두고 표시한다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    kept = FeatureSeed.model_validate_json(
        feature_seed_output(
            leak_terms=["감사 기록", "커넥션 풀"],
            discoverable_by=["감사 기록 테이블 발췌", "평시 DB 연결 사용량 대시보드"],
        )
    )
    fitted, _ = fit_seed_to_template(kept, manifest)
    assert fitted.discoverable_by == ["감사 기록 테이블 발췌", "평시 DB 연결 사용량 대시보드"]
    # 모두 빼야 하면 그대로 두고 표시 (스키마 최소 1개 — 예전처럼 명세 검사가 본다)
    for name in ("discoverable_by", "stage2_evidence"):
        leaky = FeatureSeed.model_validate_json(
            feature_seed_output(**{name: ["커넥션 풀 설정 문서"]})
        )
        fitted, notes = fit_seed_to_template(leaky, manifest)
        assert getattr(fitted, name) == ["커넥션 풀 설정 문서"]
        assert any("1개 유지" in n for n in notes), notes


def test_fitted_seed_stays_valid_when_params_are_dropped() -> None:
    """#351 H8: 맞춤이 템플릿 밖 조절값을 harness 에서만 빼고 harness_rules 를 남기면 스키마를 어긴 재료가 저장돼 Postgres 저장소가
    그 인터뷰를 다시 읽지 못했다 — 규칙·메모도 함께 뺀다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed, HarnessRule

    manifest = coding_template("sw.backend").manifest
    param = manifest.harness_params[0].name
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            harness=[param, "가상_조절값"],
            harness_rules={param: HarnessRule(), "가상_조절값": HarnessRule()},
            harness_notes={param: "근거", "가상_조절값": "근거"},
        )
    )
    fitted, _ = fit_seed_to_template(seed, manifest)
    assert fitted.harness == [param]
    assert set(fitted.harness_rules) == {param} and set(fitted.harness_notes) == {param}
    FeatureSeed.model_validate(fitted.model_dump())  # 저장 뒤 다시 읽을 때와 같은 검증


def test_a_business_need_that_shows_every_cause_term_is_asked_again() -> None:
    """#351 H8·반박 검토 11: 2단계 원인 개념이 모두 업무 요구(지원자에게 보이는 상황)에 나오면 업무 요구가 원인을 드러낸 재료다 — 빼서
    비우면 스키마를 어기고, 남겨도 명세 검사가 S-F6 예외로 보지 않는다. 다시 받는다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            business_need="중복 결제를 막는 결제 API 를 만든다", stage2_cause_terms=["중복 결제"]
        )
    )
    with pytest.raises(OutputRejected):
        fit_seed_to_template(seed, manifest)


def test_reason_codes_spelled_differently_are_matched() -> None:
    """#351 반박 검토 1: 표기만 다른 사유 코드(lost-update·대문자·복수형)는 템플릿 코드로 맞춘다 — 시험할 수 있는 사례를 '맞는 사유
    없음'으로 버리지 않는다. 템플릿 밖 코드만 남으면 다시 받는다."""
    from task_spec.interview.task import FLAG_SEED_FIT, fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(reasons=["lost-update", "DUPLICATE_RECORDS", "가상_없는_사유"])
    )
    fitted, notes = fit_seed_to_template(seed, manifest)
    assert fitted.reasons == ["lost_update", "duplicate_record"]
    assert any(n.startswith(FLAG_SEED_FIT) and "lost-update → lost_update" in n for n in notes)
    assert any("가상_없는_사유" in n for n in notes)
    with pytest.raises(OutputRejected):
        fit_seed_to_template(
            FeatureSeed.model_validate_json(feature_seed_output(reasons=["가상_없는_사유"])),
            manifest,
        )


def test_sentence_fix_markers_are_dropped_with_a_flag() -> None:
    """#337 1절: 인터뷰 재료(v1)는 정답 장치 표지를 문장으로 썼다 — 코드에 걸리지 않아 ③ 의 무력화 판정이 꺼진다. 빼고 알린다
    (생성은 막지 않는다 — 출력 모델 검증으로 막으면 형식 재시도 한 번 뒤 재료 생성 전체가 실패한다)."""
    from task_spec.interview.task import FLAG_SEED_FIT, fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(
            fix_markers=["요청 번호를 먼저 저장해 중복을 막음", r"\bfindByRequestId\b"]
        )
    )
    fitted, notes = fit_seed_to_template(seed, manifest)
    assert fitted.fix_markers == [r"\bfindByRequestId\b"]
    assert f"{FLAG_SEED_FIT}정답 장치 표지 1개 제외 — 코드 꼴이 아님" in notes


async def test_interview_slots_see_the_whole_posting(task_session) -> None:
    """설계 검사 #332 S-F18 (사용자 결정 2026-11-26): 공통 과제는 고른 역량으로, 확장 슬롯은 공고 전체 역량으로 — 슬롯이 공통 과제 밖
    역량을 먼저 확인한다. 예전에는 고른 역량만 넘겨 그 규칙이 성립하지 않았다."""
    session, maker, _ = task_session
    await generated(session)
    assert maker.slot_profiles and set(maker.slot_profiles[-1]) == {c for c, _ in COMPETENCIES}
    assert set(SELECTED) < set(maker.slot_profiles[-1])


async def test_project_can_be_revised_from_task_review(task_session) -> None:
    """L5: ⑧(task_review)에서 프로젝트로 돌아가기가 409 였다 — 화면 명세대로 받고, 만든 과제는 버린다."""
    session, _, _ = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(feature_seed_output()))
    generated = await session.generate(competency_ids=SELECTED)
    assert generated.json()["stage"] == "task_review", generated.text
    session.push(complete_output())
    response = await session.post(
        "revise", target="project", note="프로젝트 설명을 보완함", text=PROJECT
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "trap_interview" and body["spec"] is None


async def test_material_content_checks_reach_the_review_flags(task_session) -> None:
    """#351 (반박 검토 7a): 인터뷰 재료의 칸 내용 점검(README 규칙·함정 관문)이 과제 검토 표시까지 간다 — 막지 않는다."""
    from task_spec.spec.material_rules import FLAG_MATERIAL_CHECK, TRAPLESS_NOTE

    session, _, common = task_session
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    thin = feature_seed_output(
        trigger_terms=["같은 요청이 응답 유실 뒤 다시 들어오는 상황"],
        accepted_designs=["[설계] 요청 식별자 확인 — 조건: 가", "[설계] 저장 뒤 대조 — 조건: 나"],
    )
    session.backend.push(Completion(thin))
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "task_review", body
    flags = body["spec"]["review_flags"]
    assert any(f.startswith(FLAG_MATERIAL_CHECK + "단서어(trigger_terms) 1개") for f in flags), (
        flags
    )
    assert any(f.startswith(FLAG_MATERIAL_CHECK + "단서어가 긴 구절") for f in flags), flags
    assert FLAG_MATERIAL_CHECK + TRAPLESS_NOTE in flags
    # #352 M11: 저장하는 공통 과제에도 실린다 — 빌드 승인 화면·평가 키트가 읽는 표시
    [row] = common.rows
    saved = row["task"].review_flags
    assert any(f.startswith(FLAG_MATERIAL_CHECK + "단서어(trigger_terms) 1개") for f in saved)
    # 함정 관문 생략은 빌드가 따로 낸다 — 과제 표시에 실으면 빌드 승인에 같은 사실이 두 번 온다 (브랜치 리뷰 2). ⑧ 에는 그대로
    assert FLAG_MATERIAL_CHECK + TRAPLESS_NOTE not in saved
    assert len(flags) == len(set(flags))  # 승인 화면 표시는 겹치지 않는다


def test_fit_drops_what_the_template_cannot_grade() -> None:
    """#352 S-F14: 새 인터뷰 재료도 채점 장치가 다룰 수 없는 칸을 뺀다 — 숨은 장치 나열(Java bursts)·항목별 실패 지정(TypeScript 밖)."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed
    from task_spec.starter.material_fit import FLAG_MATERIAL_FIT

    manifest = coding_template("sw.backend").manifest
    seed = FeatureSeed.model_validate_json(
        feature_seed_output(harness=["concurrency", "bursts"], fault_by="item")
    )
    fitted, notes = fit_seed_to_template(seed, manifest)
    assert fitted.harness == ["concurrency"] and fitted.fault_by is None
    # 머리말은 빌드 계약 입력과 같게 — 같은 문장이면 빌드 승인 표시가 하나로 합쳐진다
    assert (
        sum(n.startswith(FLAG_MATERIAL_FIT) and ("bursts" in n or "fault_by" in n) for n in notes)
        == 2
    )


def test_data_coding_tasks_say_the_material_has_no_interface() -> None:
    """#352 S-F14: 인터뷰·회사 재료의 데이터 과제는 재료 인터페이스가 없어 계약이 명령·입출력을 정한다 — ⑧ 에서 미리 알린다."""
    from task_spec.interview.task import interface_flags
    from task_spec.starter.interface import FLAG_NO_INTERFACE

    assert interface_flags(coding_template("data.eng")) == [FLAG_NO_INTERFACE]
    assert interface_flags(coding_template("sw.backend")) == []
    assert interface_flags(coding_template("sw.frontend")) == []


def test_reason_text_that_is_not_a_code_is_not_matched() -> None:
    """두 번째 반박 검토 5: 'lost_update(해당 없음)'·'lost_update 아님' 같은 글은 코드 표기 차이가 아니다 — 맞추지 않는다."""
    from task_spec.interview.task import fit_seed_to_template
    from task_spec.schemas import FeatureSeed

    manifest = coding_template("sw.backend").manifest
    for text in ("lost_update(해당 없음)", "lost_update 아님"):
        seed = FeatureSeed.model_validate_json(feature_seed_output(reasons=[text]))
        with pytest.raises(OutputRejected):
            fit_seed_to_template(seed, manifest)


async def test_seed_examples_are_recorded_in_provenance(task_session) -> None:
    """#352 M20 (불변식 8): 재료 생성 입력에 보인 공개 재료 예시 id 를 seed provenance 의 fewshot_ids 에 남긴다."""
    session, _, _ = task_session
    session.service.public_incidents = load_incidents(REPO / "incidents" / "public_v1")
    await confirmed(session)
    assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
    session.backend.push(Completion(feature_seed_output()))
    response = await session.generate(competency_ids=SELECTED)
    assert response.status_code == 200, response.text
    provs = response.json()["spec"]["generation_provenance"]
    seed = next(p for p in provs if p["prompt"].startswith("interview_feature_seed@"))
    assert seed["fewshot_ids"] and all(i.startswith("pub:sw.backend:") for i in seed["fewshot_ids"])


def test_number_source_includes_posting_lines_and_team_context() -> None:
    """#352 M16: ⑤ 검증도 ③·⑤ 초안과 같은 수치 원문 — 담당자 진술 + 공고 줄 + 팀 맥락 값."""
    from task_spec.interview.answers import number_source
    from task_spec.schemas.interview_state import InterviewState, PostingContext, TeamContext

    state = InterviewState(
        stage="success_interview",
        company="가상회사",
        title="가상",
        posting_id="prov-0123456789ab",
        posting_context=PostingContext(
            posting_id="prov-0123456789ab", sub="sw.backend", ontology_version="onto-test"
        ),
        incident_sub="sw.backend",
        jd_text="하루 주문 3000건",
        team_context=TeamContext(expected_outcome_90_days="장애 0건 목표 2주"),
    )
    text = number_source(state, "담당자 진술 12건")
    assert {"12", "3000", "0", "2"} <= set(__import__("re").findall(r"\d+", text))


async def test_seed_examples_are_not_recorded_when_the_prompt_has_no_example_field(
    tmp_path: Path, detectors
) -> None:
    """반박 검토 A1-3 (불변식 8): 예시 칸이 없는 판(v1 — 평가 고정·되돌림)에는 예시가 가지 않으니 provenance 에 예시 id 를 적지 않는다."""
    from task_spec.prompting import PromptRegistry

    prompts_with_current(tmp_path)  # 판 파일 + CURRENT 를 tmp 에 — 재료 생성만 v1 로
    (tmp_path / "prompts" / "interview_feature_seed" / "CURRENT").write_text("v1\n")
    common = InMemoryCommonStore()
    service, backend, store, postings, clock = make_service(
        tmp_path,
        detectors,
        prompts=PromptRegistry(tmp_path / "prompts"),
        tasks=FakeTaskMaker(),
        common_store=common,
    )
    service.public_incidents = load_incidents(REPO / "incidents" / "public_v1")
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        session = Session(client, backend, service, store, postings, tmp_path, clock)
        await confirmed(session)
        assert (await session.post("competencies", competency_ids=SELECTED)).status_code == 200
        session.backend.push(Completion(feature_seed_output()))
        response = await session.generate(competency_ids=SELECTED)
        assert response.status_code == 200, response.text
    provs = response.json()["spec"]["generation_provenance"]
    seed = next(p for p in provs if p["prompt"].startswith("interview_feature_seed@"))
    assert seed["prompt"] == "interview_feature_seed@1" and seed["fewshot_ids"] == []
