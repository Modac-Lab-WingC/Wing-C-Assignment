"""사례 프롬프트 v5 경로 (#351 순서 3 — 묶음 C 갈래 A): v5 출력 → v4 꼴 변환 · H1 발생 조건 위치 · 옛 회사 사례 꼬리 분리 · ⑤ 정리 턴
(첫 제출만) · 재료 칸 점검의 예시 닮음(실제로 보인 예시와).

레포 CURRENT 는 2026-12-01 부터 v5 — 기존 테스트(session)는 conftest 가 v4 로 고정하고, 이 파일은 pins 로 v5 를 고른다. 가짜 LLM·가상 데이터만.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

import task_spec.interview.service as service_module
from task_spec.api.app import create_app
from task_spec.interview.answers import digest
from task_spec.interview.incident import (
    CONDITIONS_TOLD,
    attach_interview_cases,
    conditions_told,
    incident_output,
    prepare_incident,
    readme_fix,
    told_conditions,
)
from task_spec.interview.stream import QuestionStream
from task_spec.llm.backend import Completion
from task_spec.nodes.pseudonymize.engine import Detectors
from task_spec.schemas import (
    FixDraft,
    IncidentDraftV5,
    IncidentInterviewOutputV5,
    Provenance,
    PublicIncident,
)
from task_spec.schemas.interview_answer import InterviewAnswerOutput
from task_spec.schemas.interview_incident import IncidentInterviewOutput
from task_spec.schemas.interview_state import InterviewState
from task_spec.spec.incidents import (
    incident_block,
    incident_by_id,
    incident_ref,
    known_cases_block,
    load_incidents,
)
from task_spec.spec.material_rules import incident_problems, untagged_fixes
from task_spec.spec.store import InMemoryCommonStore
from task_spec.starter.traps import design_trap
from tests.api.conftest import make_settings
from tests.interview.conftest import (
    FACTS,
    PROJECT,
    REPO,
    SUCCESS,
    Session,
    answer_output,
    case,
    check_output,
    complete_output,
    make_service,
    prompts_with_current,
)
from tests.interview.test_stream import events
from tests.interview.test_task import SELECTED, FakeTaskMaker, confirmed

KWARGS = dict(
    incident_id="co:sw.backend:0123456789ab", sub="sw.backend", source=PROJECT, check=lambda t: t
)
SUMMARY = "응답이 유실된 뒤 재시도할 때만 생김"  # 모델의 발생 조건 요약 — 완성 판정에만, 저장 글에는 쓰지 않는다
FIX = FixDraft(
    tag="복구",
    action=FACTS["accepted_fixes"],
    condition="같은 요청 식별자로 다시 오면 처음 결과를 돌려준다",
)
REAL_TRAP = {
    "attempted_fix": "요청마다 재시도 횟수를 줄였다",
    "observed_result": "복구가 막힘",
    "why_failed": "응답 유실 뒤 복구할 길이 없어짐",
}
ALT_ACTION = "중복 저장을 막으면서 복구를 유지하는 처리"
V5_REF = "interview_incident_extended@5"
# ⑤ 대안 글(SUCCESS["alternatives"])에서 인용 — 상태에는 가명화한 글이 남는다 (규칙 탐지기가 뒷부분을 이름 토큰으로 바꾼다).
# 가명화 뒤에도 그대로인 앞부분을 인용한다
ALT_QUOTE = "중복 저장을 막고 복구를"


def v5_case(**updates: Any) -> IncidentDraftV5:
    return IncidentDraftV5(
        **{
            "title": "중복 저장 사례",
            "symptom": FACTS["symptom"],
            "root_cause": FACTS["root_cause"],
            "naive_fix": FACTS["naive_fix"],
            "why_naive_fails": FACTS["why_naive_fails"],
            "key_insight": "요청 식별자의 검증 여부",
            "deep_structure": "동일 요청을 다시 처리하지 않는다",
            "accepted_fixes": [FIX],
            **updates,
        }
    )


def v5_output(**updates: Any) -> IncidentInterviewOutputV5:
    return IncidentInterviewOutputV5(
        **{
            "incident": v5_case(),
            "conditions": SUMMARY,
            "evidence": {k: [v] for k, v in FACTS.items()},
            **updates,
        }
    )


def cleaned_output(**case_updates: Any) -> IncidentInterviewOutputV5:
    """⑤ 정리 턴 응답 — 담당자가 인정한 대안을 정답 조치로, 불변 조건을 조치의 조건으로 (근거는 ⑤ 답 글자 그대로)."""
    return v5_output(
        incident=v5_case(
            accepted_fixes=[
                FIX.model_copy(update={"condition": SUCCESS["invariants"]}),
                FixDraft(tag="재발 방지", action=ALT_ACTION, trap="재시도를 막기만 함"),
            ],
            **case_updates,
        ),
        evidence={k: [v] for k, v in FACTS.items()}
        | {"accepted_fixes": [FACTS["accepted_fixes"], ALT_QUOTE]},
    )


@pytest.fixture
async def v5(tmp_path: Path, detectors: Detectors) -> AsyncIterator[Session]:
    """사례 프롬프트 v5 를 CURRENT 로 둔 서비스."""
    prompts = prompts_with_current(tmp_path, pins={"interview_incident_extended": 5})
    service, backend, store, postings, clock = make_service(tmp_path, detectors, prompts=prompts)
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield Session(client, backend, service, store, postings, tmp_path, clock)


async def to_success(s: Session) -> dict[str, Any]:
    """③ v5 완성 초안 → ④ 처음 시도한 대응 — ⑤ 직전 상태."""
    await s.start()
    s.push(v5_output())
    made = await s.post("project", text=PROJECT)
    assert made.status_code == 200, made.text
    assert made.json()["stage"] == "trap_interview"
    trapped = await s.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    assert trapped.json()["stage"] == "success_interview"
    return trapped.json()


async def succeed(s: Session, *cleanup: Any) -> dict[str, Any]:
    """⑤ 제출 — 정리 턴 응답(모델 출력·Completion·예외) 뒤 기준 답안·검증 응답."""
    for item in cleanup:
        if isinstance(item, IncidentInterviewOutputV5):
            s.push(item)
        else:
            s.backend.push(item)
    s.push(answer_output(), check_output())
    response = await s.post("success", **SUCCESS)
    assert response.status_code == 200, response.text
    return response.json()


def _case_text(state: dict[str, Any]) -> str:
    return next(
        c["interview_text"]
        for c in state["incident_draft"]["known_incident_cases"]
        if not c["is_trap"]
    )


# ---------------------------------------------------------------- 변환 (LLM 없음)
def test_readme_fix_writes_the_readme_form_and_keeps_separators_out_of_the_fields() -> None:
    assert readme_fix(FixDraft(tag="진단", action="로그 비교")) == "[진단] 로그 비교"
    text = readme_fix(
        FixDraft(
            tag="재발 방지",
            action="[복구] 키를 둔다 / 응답을 저장",  # 모델이 다시 쓴 태그는 떼고 tag 칸의 태그를 붙인다
            condition="조건: 같은 키 — 처음 결과 반환",
            trap="함정: 재시도 금지만 / 근거 없이",
        )
    )
    assert text == (
        "[재발 방지] 키를 둔다·응답을 저장 — 조건: 같은 키, 처음 결과 반환 — 함정: 재시도 금지만·근거 없이"
    )
    # 칸 안의 칸 표지('함정(…)'·'조건:')는 함정 읽기가 잘못 나누지 않게 풀어 쓴다 · 줄바꿈은 한 줄로 · '없음' 은 빈 칸
    odd = readme_fix(
        FixDraft(
            tag="복구",
            action="풀 크기\n산정",
            condition="흔한 함정(근거 없이 늘림)을 피함",
            trap="크기만 늘림 조건: 근거 없음",
        )
    )
    assert odd == (
        "[복구] 풀 크기 산정 — 조건: 흔한 오답(근거 없이 늘림)을 피함 — 함정: 크기만 늘림 조건 근거 없음"
    )
    assert design_trap(odd) == "크기만 늘림 조건 근거 없음"
    assert design_trap(text) == "재시도 금지만·근거 없이"
    # 조건·함정 칸의 '없음' 꼴은 빈 칸 (끝 마침표·공백을 뗀 뒤)
    for none in (
        "없음",
        "해당 없음.",
        "특이사항 없음",
        "특이 사항 없음",
        "N/A",
        "n/a",
        "함정 없음",
        "-",
        "—",
        "없습니다.",
    ):
        empty = readme_fix(FixDraft(tag="복구", action="키 검증", condition=none, trap=none))
        assert empty == "[복구] 키 검증" and design_trap(empty) is None, none
    # 낱말 속 '조건'·'함정' 은 칸 표지가 아니다 — 건드리지 않는다
    inner = readme_fix(
        FixDraft(tag="복구", action="제약조건-위반 행을 거른다", condition="전제조건: 같은 키")
    )
    assert inner == "[복구] 제약조건-위반 행을 거른다 — 조건: 전제조건: 같은 키"


def test_readme_fix_strips_every_leading_tag_and_refuses_an_empty_action() -> None:
    """글 앞의 [태그] 는 이어진 것 모두 떼고 tag 칸의 태그를 쓴다. 조치 글이 공백뿐이거나 태그를 뗀 뒤 비면 ValueError."""
    assert readme_fix(FixDraft(tag="복구", action="[진단] [복구]키 검증")) == "[복구] 키 검증"
    for action in ("   ", "[진단]", "[복구] [재발 방지] "):
        with pytest.raises(ValueError, match="action 이 비었음"):
            readme_fix(FixDraft(tag="진단", action=action))


async def test_an_empty_fix_action_is_asked_again_as_a_format_error(v5: Session) -> None:
    """빈 조치 글은 출력 검증(fix_output_model)에서 걸려 LLM 클라이언트가 형식 재요청을 한다 — 칸 위치만 싣는다. 두 번 비면 그 턴은
    실패(다시 시도 안내)하고 저장하지 않는다."""
    await v5.start()
    bad = v5_output(incident=v5_case(accepted_fixes=[FixDraft(tag="진단", action="[진단]")]))
    before = v5.store.rows[v5.interview_id]
    v5.push(bad, bad)
    failed = await v5.post("project", text=PROJECT)
    assert failed.status_code == 503 and v5.store.rows[v5.interview_id] == before
    v5.push(bad, v5_output())
    made = await v5.post("project", text=PROJECT)
    assert made.status_code == 200, made.text
    assert made.json()["incident_draft"]["accepted_fixes"] == [readme_fix(FIX)]
    retry = v5.backend.prompts[-1]
    notice = retry.split("직전 응답이 출력 형식을 만족하지 않았습니다")[-1]
    assert "incident.accepted_fixes[0].action 이 비었음" in notice and "[진단]" not in notice


def test_v5_output_becomes_the_v4_form_that_prepare_incident_reads() -> None:
    output = v5_output(
        incident=v5_case(
            accepted_fixes=[FIX, FixDraft(tag="진단", action="요청 식별자별 저장 기록을 비교")]
        )
    )
    v4 = incident_output(output)
    assert isinstance(v4, IncidentInterviewOutput)
    assert (v4.question, v4.conditions, v4.evidence) == ("", SUMMARY, output.evidence)
    assert v4.incident is not None and v4.incident.accepted_fixes == [
        f"[복구] {FACTS['accepted_fixes']} — 조건: 같은 요청 식별자로 다시 오면 처음 결과를 돌려준다",
        "[진단] 요청 식별자별 저장 기록을 비교",
    ]
    draft, missing, _ = prepare_incident(v4, **KWARGS)
    assert draft is not None and missing == []
    # 정체 칸 자리값은 prepare_incident 가 덮는다
    assert draft.incident_id == KWARGS["incident_id"] and draft.sub == "sw.backend"
    assert draft.org == "[ORG_1]" and not draft.verified and draft.feature is None
    # H1 — 증상에 발생 조건을 붙이지 않는다 (요약은 완성 판정에만)
    assert draft.symptom == FACTS["symptom"] and SUMMARY not in draft.model_dump_json()
    # 태그는 구조로 — 실행 중·평가 칸 점검이 공개 사례와 같은 기준으로 본다
    assert untagged_fixes(draft) == [] and incident_problems(draft) == []
    # v4 출력은 그대로 지나간다 · 모르는 모델은 설정 오류
    plain = IncidentInterviewOutput(incident=case(), conditions=FACTS["conditions"])
    assert incident_output(plain) is plain
    with pytest.raises(TypeError):
        incident_output(case())
    # 조건 요약이 비면 완성으로 치지 않는다 (v4 와 같은 판정)
    assert prepare_incident(incident_output(v5_output(conditions=" ")), **KWARGS)[0] is None


async def test_v5_question_is_the_first_field_for_the_stream() -> None:
    received: list[str] = []

    async def emit(name: str, data: dict) -> None:
        received.append(data["text"])

    stream = QuestionStream(emit)
    source = v5_output(question="원인은 어떻게 확인했나요?", incident=None).model_dump_json()
    assert source.startswith('{"question":')
    for offset in range(0, len(source), 5):
        await stream(source[offset : offset + 5])
    assert received[-1] == "원인은 어떻게 확인했나요?"


# ---------------------------------------------------------------- ③ v5 사례 턴 · H1
async def test_v5_case_turn_asks_until_complete_then_writes_the_readme_case(v5: Session) -> None:
    await v5.start()
    v5.push(
        v5_output(
            incident=None, missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
        )
    )
    asked = await v5.post("project", text=PROJECT.replace(FACTS["root_cause"], ""))
    assert asked.status_code == 200, asked.text
    body = asked.json()
    assert body["stage"] == "incident_interview" and body["incident_draft"] is None
    assert body["incident_messages"][-1]["text"] == "원인은 어떻게 확인했나요?"
    v5.push(v5_output())
    reply = await v5.post("messages", text=FACTS["root_cause"])
    assert reply.status_code == 200, reply.text
    state = reply.json()
    assert state["stage"] == "trap_interview"
    draft = PublicIncident.model_validate(state["incident_draft"])
    assert draft.incident_id == state["incident_id"] and draft.incident_id.startswith(
        "co:sw.backend:"
    )
    assert draft.accepted_fixes == [readme_fix(FIX)] and untagged_fixes(draft) == []
    # H1 — 증상은 관찰만, 발생 조건은 확인된 사례 인터뷰 글에 담당자 말 그대로 (모델 요약이 아니라 근거 인용)
    assert draft.symptom == FACTS["symptom"]
    text = _case_text(state)
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in text.splitlines()
    assert SUMMARY not in json.dumps(state, ensure_ascii=False)
    assert [p["prompt"] for p in state["incident_provenance"]] == [V5_REF, V5_REF]


async def test_the_conditions_line_is_the_same_when_the_trap_step_rebuilds_the_cases(
    v5: Session,
) -> None:
    await v5.start()
    v5.push(v5_output())
    made = await v5.post("project", text=PROJECT)
    assert made.status_code == 200, made.text
    before = _case_text(made.json())
    trapped = await v5.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    state = trapped.json()
    assert [c["is_trap"] for c in state["incident_draft"]["known_incident_cases"]] == [False, True]
    assert _case_text(state) == before
    # 같은 공고 재료 입력(known_cases_block)에도 발생 조건 줄이 간다
    block = known_cases_block(PublicIncident.model_validate(state["incident_draft"]))
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in block


def test_the_conditions_line_comes_from_the_quotes_and_only_then_from_the_summary() -> None:
    """발생 조건 줄 = 담당자 말 그대로(근거 인용). 완성 초안은 늘 인용이 있다 — 인용이 없을 때만 모델 요약을 글 검사에 통과시켜 쓴다."""

    def reject(text: str) -> str:
        raise ValueError("검사 거절")

    assert conditions_told({"conditions": ["응답 유실 뒤"]}, "모델 요약", reject) == "응답 유실 뒤"
    assert conditions_told({}, " 모델 요약 ", lambda t: f"<{t}>") == "<모델 요약>"
    assert conditions_told({"conditions": []}, " ", reject) == ""
    # 글 통째 인용이어도 사례 인터뷰 글 상한(12000자)을 넘기지 않게 앞부분만
    long = told_conditions({"conditions": ["응답 유실 " * 1000]})
    assert len(long) == 2000 and long.endswith("…") and long.startswith("응답 유실 응답 유실")
    state = InterviewState(
        stage="trap_interview",
        company="가상테크",
        title="백엔드",
        posting_id="p",
        posting_context={"posting_id": "p", "sub": "sw.backend", "ontology_version": "onto-test"},
        incident_sub="sw.backend",
    )
    lines = attach_interview_cases(case(), state).known_incident_cases[0].interview_text
    assert CONDITIONS_TOLD not in lines
    given = attach_interview_cases(case(), state, conditions="요약한 조건")
    assert f"{CONDITIONS_TOLD}요약한 조건" in given.known_incident_cases[0].interview_text
    state.incident_evidence = {"conditions": [" 응답 유실 뒤 ", "응답 유실 뒤", "재시도 시"]}
    quoted = attach_interview_cases(case(), state).known_incident_cases[0].interview_text
    assert f"{CONDITIONS_TOLD}응답 유실 뒤 / 재시도 시" in quoted.splitlines()


def test_an_old_symptom_tail_moves_to_the_conditions_line_without_overlap() -> None:
    """배포 전에 ③ 을 마친 진행 중 인터뷰 — 초안 증상의 옛 꼬리를 증상에서 떼고, 근거 인용이 없을 때만 그 조건을 줄로 (인용 우선)."""
    state = InterviewState(
        stage="trap_interview",
        company="가상테크",
        title="백엔드",
        posting_id="p",
        posting_context={"posting_id": "p", "sub": "sw.backend", "ontology_version": "onto-test"},
        incident_sub="sw.backend",
    )
    old = case().model_copy(
        update={
            "incident_id": "co:sw.backend:0123456789ab",
            "symptom": f"{FACTS['symptom']}\n발생 조건: {SUMMARY}",
        }
    )
    tail = attach_interview_cases(old, state)
    text = tail.known_incident_cases[0].interview_text
    assert tail.symptom == FACTS["symptom"]
    assert f"{CONDITIONS_TOLD}{SUMMARY}" in text.splitlines() and text.count(SUMMARY) == 1
    state.incident_evidence = {"conditions": [FACTS["conditions"]]}
    quoted = attach_interview_cases(old, state)
    text = quoted.known_incident_cases[0].interview_text
    assert quoted.symptom == FACTS["symptom"] and SUMMARY not in text
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in text.splitlines()


async def test_the_trap_step_moves_an_old_tail_out_of_an_in_progress_draft(
    session: Session,
) -> None:
    """③ 을 배포 전에 마친 인터뷰가 ④ 를 낸다 — 저장된 초안 증상의 옛 꼬리가 빠지고, 발생 조건 줄은 근거 인용으로."""
    await session.start()
    session.push(complete_output())
    made = await session.post("project", text=PROJECT)
    assert made.status_code == 200, made.text
    row = session.store.rows[session.interview_id]
    draft = row.state.incident_draft
    assert draft is not None
    row.state.incident_draft = draft.model_copy(
        update={
            "symptom": f"{draft.symptom}\n발생 조건: {SUMMARY}"
        }  # 배포 전 prepare_incident 가 붙인 꼬리
    )
    trapped = await session.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    state = trapped.json()
    assert state["incident_draft"]["symptom"] == FACTS["symptom"]
    text = _case_text(state)
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in text.splitlines() and SUMMARY not in text


async def test_v5_question_streams_end_to_end(v5: Session) -> None:
    await v5.start()
    question = "재시도 기록에서 같은 요청의 응답과 저장 결과를 어떻게 비교하셨나요?"
    v5.push(v5_output(question=question, incident=None, missing_fields=["root_cause"]))
    response = await v5.client.post(
        f"/interviews/{v5.interview_id}/messages/stream",
        json={"text": PROJECT, "revision": v5.revision},
    )
    result = events(response)
    partial = [data["text"] for name, data in result if name == "assistant" and data["text"]]
    assert len(partial) > 2 and partial[-1] == question
    assert result[-1][0] == "done" and result[-1][1]["incident_messages"][-1]["text"] == question


# ---------------------------------------------------------------- 옛 회사 사례 꼬리 (incident_block 만)
def test_old_company_rows_move_the_condition_tail_out_of_the_symptom() -> None:
    tailed = case().model_copy(
        update={
            "incident_id": "co:sw.backend:0123456789ab",
            "symptom": f"{FACTS['symptom']}\n발생 조건: 응답 유실 뒤\n재시도 시",
        }
    )
    ref = incident_ref(tailed)
    block = incident_block(tailed).splitlines()
    assert f"겉 증상: {FACTS['symptom']}" in block
    assert "발생 조건 (지원자 상황 글에 그대로 쓰지 않음): 응답 유실 뒤 재시도 시" in block
    assert block.index(f"겉 증상: {FACTS['symptom']}") + 1 == block.index(
        "발생 조건 (지원자 상황 글에 그대로 쓰지 않음): 응답 유실 뒤 재시도 시"
    )
    # 사례 JSON·지문은 그대로 — 승인된 공통 과제는 그대로 다시 쓴다
    assert "\n발생 조건: " in tailed.symptom and incident_ref(tailed) == ref
    # 공개 사례·꼬리 없는 회사 사례·꼬리만 있는 증상은 예전 블록 그대로
    public = tailed.model_copy(update={"incident_id": "pub:sw.backend:tailed"})
    plain = tailed.model_copy(update={"symptom": FACTS["symptom"]})
    only = tailed.model_copy(update={"symptom": "\n발생 조건: 응답 유실 뒤"})
    for inc in (public, plain, only):
        assert "지원자 상황 글에 그대로 쓰지 않음" not in incident_block(inc)
        assert f"겉 증상: {inc.symptom}" in incident_block(inc)
    catalog = load_incidents(REPO / "incidents" / "public_v1")
    for inc in [*catalog.values(), *(i for v in catalog.alternates.values() for i in v)]:
        assert "지원자 상황 글에 그대로 쓰지 않음" not in incident_block(inc)


# ---------------------------------------------------------------- ⑤ 정리 턴
async def test_cleanup_turn_folds_the_alternative_into_the_fixes_and_validation_matches(
    v5: Session,
) -> None:
    before = (await to_success(v5))["incident_draft"]
    calls = len(v5.backend.calls)
    state = await succeed(v5, cleaned_output())
    assert len(v5.backend.calls) - calls == 3  # 정리 턴 · 기준 답안 · 검증
    assert state["stage"] == "incident_review" and state["answer_validation"]["passed"] is True
    draft = PublicIncident.model_validate(state["incident_draft"])
    assert draft.accepted_fixes != before["accepted_fixes"]
    assert draft.accepted_fixes == [
        f"[복구] {FACTS['accepted_fixes']} — 조건: {SUCCESS['invariants']}",
        f"[재발 방지] {ALT_ACTION} — 함정: 재시도를 막기만 함",
    ]
    assert state["incident_evidence"]["accepted_fixes"] == [FACTS["accepted_fixes"], ALT_QUOTE]
    # 흔한 대응 두 칸의 근거가 ④ 답이 아니다(프로젝트 글 인용) — 지금 안전장치대로 ④ 답 그대로
    assert (draft.naive_fix, draft.why_naive_fails) == (
        REAL_TRAP["attempted_fix"],
        REAL_TRAP["why_failed"],
    )
    # ⑤ 답은 지우지 않는다 (③ 턴과 다름) · 정리 턴도 provenance 를 남긴다
    assert state["success_answers"]["invariants"] == SUCCESS["invariants"]
    assert [p["prompt"] for p in state["incident_provenance"]] == [V5_REF, V5_REF]
    # 검증 지문이 정리된 사례와 맞는다 — ⑥ 확인이 같은 사례로 대조해 통과
    assert state["answer_validation"]["incident_sha256"] == digest(draft.model_dump(mode="json"))
    assert all(c.answer_text for c in draft.known_incident_cases)
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in _case_text(state).splitlines()
    confirmed = await v5.post(
        "incident/confirm", incident=state["incident_draft"], reviewer="확인자"
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["stage"] == "competencies"
    # 입력: 정리 턴은 ⑤ 답을 context_json 에 · ⑤ 답안은 사례 요약에 발생 조건(담당자 말) · ⑤ 검증은 사례 인터뷰 글의 조건 줄
    cleanup, answer, check = v5.backend.prompts[-3:]
    assert "success_answers" in cleanup and ALT_QUOTE in cleanup
    assert '"conditions":' in answer and FACTS["conditions"] in answer
    assert CONDITIONS_TOLD in check


@pytest.mark.parametrize("failure", ["incomplete", "format", "provider"])
async def test_a_failed_cleanup_keeps_the_previous_draft_and_success_goes_on(
    v5: Session, failure: str
) -> None:
    before = (await to_success(v5))["incident_draft"]
    cleanup: dict[str, tuple[Any, ...]] = {
        "incomplete": (
            v5_output(incident=None, missing_fields=["accepted_fixes"], question="대안은요?"),
        ),
        "format": (Completion("broken-json"), Completion("broken-again")),
        "provider": (RuntimeError("공급자 오류"),),
    }
    state = await succeed(v5, *cleanup[failure])
    assert state["stage"] == "incident_review" and state["answer_validation"]["passed"] is True
    draft = state["incident_draft"]
    assert {k: v for k, v in draft.items() if k != "known_incident_cases"} == {
        k: v for k, v in before.items() if k != "known_incident_cases"
    }
    assert [c["interview_text"] for c in draft["known_incident_cases"]] == [
        c["interview_text"] for c in before["known_incident_cases"]
    ]
    # 쓰지 않은 정리 출력도 쓴 비용은 남긴다 (반박 검토 2차 4 — llm-client: 실패 호출도 provenance). 공급자 오류는 비용 기록이 없다
    spent = {"incomplete": 2, "format": 2, "provider": 1}[failure]
    assert len(state["incident_provenance"]) == spent
    assert "대안은요?" not in json.dumps(state, ensure_ascii=False)
    assert state["answer_validation"]["incident_sha256"] == digest(draft)


async def test_cleanup_keeps_trap_fields_it_wrote_from_the_trap_answers(v5: Session) -> None:
    """#352 M3 남은 길 — ③ 이 ④ 전에 초안을 냈으면 ④ 첫 제출은 ④ 원문으로 두 칸을 덮는다. ⑤ 정리 턴이 ④ 답을 보고 두 칸을 다시
    쓰고 근거를 ④ 답에서 인용했으면 모델 글을 둔다 (아니면 지금처럼 원문)."""
    before = (await to_success(v5))["incident_draft"]
    assert before["naive_fix"] == REAL_TRAP["attempted_fix"]  # ④ 첫 제출 — 원문
    written = {
        "naive_fix": "근거 없이 재시도 횟수만 줄이는 대응",
        "why_naive_fails": "재시도를 줄이자 복구가 막혔고, 응답 유실 뒤 복구할 길이 없어진다",
    }
    output = cleaned_output(**written)
    trap_quotes = {
        "naive_fix": [REAL_TRAP["attempted_fix"], REAL_TRAP["observed_result"]],
        "why_naive_fails": [REAL_TRAP["why_failed"]],
    }
    state = await succeed(v5, output.model_copy(update={"evidence": output.evidence | trap_quotes}))
    assert (state["incident_draft"]["naive_fix"], state["incident_draft"]["why_naive_fails"]) == (
        written["naive_fix"],
        written["why_naive_fails"],
    )


async def test_cleanup_runs_only_on_the_first_success_submission(v5: Session) -> None:
    """정리 턴은 ⑤ 첫 제출(success_interview 단계 · 이번 호출 전 ⑤ 답 없음)에서만 — 보충 질문 라운드와 incident_review 에서 다시
    낸 ⑤ 는 건너뛴다 (정리 턴 호출 없이 기준 답안·검증 두 번)."""
    await to_success(v5)
    v5.push(cleaned_output(), InterviewAnswerOutput(questions=["감사 기록도 남겨야 하나요?"]))
    calls = len(v5.backend.calls)
    asked = await v5.post("success", **SUCCESS)
    assert asked.status_code == 200, asked.text
    first = asked.json()
    assert len(v5.backend.calls) - calls == 2  # 정리 턴 · 기준 답안(보충 질문)
    assert first["stage"] == "success_interview" and first["answer_questions"]
    cleaned = first["incident_draft"]
    assert len(cleaned["accepted_fixes"]) == 2
    # 보충 질문 라운드 — 같은 ⑤ 의 다음 호출
    reply = {first["answer_questions"][0]["question_id"]: "감사 기록은 남기지 않아도 된다"}
    v5.push(answer_output(), check_output())
    calls = len(v5.backend.calls)
    answered = await v5.post("success", **SUCCESS, clarification_answers=reply)
    assert answered.status_code == 200, answered.text
    assert len(v5.backend.calls) - calls == 2  # 기준 답안 · 검증
    state = answered.json()
    assert state["stage"] == "incident_review"
    assert state["incident_draft"]["accepted_fixes"] == cleaned["accepted_fixes"]
    # ⑥(incident_review)에서 ⑤ 를 다시 낸다
    again = await succeed(v5)
    assert again["incident_draft"]["accepted_fixes"] == cleaned["accepted_fixes"]
    assert [p["prompt"] for p in again["incident_provenance"]] == [V5_REF, V5_REF]


async def test_cleanup_keeps_the_case_edited_at_review_until_the_trap_step_resets_success(
    v5: Session,
) -> None:
    """⑥ 에서 고친 사례(validate 가 초안에 저장)는 ⑤ 로 돌아가 다시 내도 그대로 — 정리 턴이 대화에서 다시 쓴 사례로 덮지 않는다.
    ④ 를 다시 내면 ⑤ 답이 지워져 다음 ⑤ 가 첫 제출 — 그때는 정리 턴이 돈다."""
    await to_success(v5)
    reviewed = await succeed(v5, cleaned_output())
    v5.push(check_output())
    edited = await v5.post(
        "incident/validate",
        incident=reviewed["incident_draft"] | {"title": "응답 유실 뒤 재시도로 생긴 중복 저장"},
    )
    assert edited.status_code == 200, edited.text
    title = edited.json()["incident_draft"]["title"]
    assert title != reviewed["incident_draft"]["title"]
    back = await v5.post("revise", target="success", note="성공 기준 보완")
    assert back.status_code == 200 and back.json()["stage"] == "success_interview"
    calls = len(v5.backend.calls)
    kept = await succeed(v5)
    assert len(v5.backend.calls) - calls == 2  # 정리 턴 없음
    assert kept["incident_draft"]["title"] == title
    # ④ 다시 내기 → ⑤ 답이 지워진다 → 다음 ⑤ 는 첫 제출
    retrapped = await v5.post("trap", **(REAL_TRAP | {"why_failed": "복구할 길이 없어짐"}))
    assert retrapped.status_code == 200, retrapped.text
    assert retrapped.json()["success_answers"] is None
    calls = len(v5.backend.calls)
    again = await succeed(v5, cleaned_output())
    assert len(v5.backend.calls) - calls == 3
    # 반박 검토 2차 1: 정리 턴은 ④·⑤ 에서 나오는 칸(정답 조치·흔한 처방·실패 이유)만 바꾼다 — ⑥ 에서 고친 제목은 그대로
    assert again["incident_draft"]["title"] == title


async def test_review_checks_flag_an_untagged_fix_only_when_the_case_prompt_writes_tags(
    v5: Session, tmp_path: Path
) -> None:
    """M9 (#351 순서 3): 정답 조치 태그 점검은 사례 프롬프트가 태그를 구조로 쓰는 판(v5)일 때만 켠다 — v5 초안은 태그가 붙어 깨끗하고,
    담당자가 ⑥ 에서 태그를 지우면 표시한다 (막지 않음). v4 로 되돌리면 꺼진다 (v4 사례는 모든 조치가 걸린다 — test_quality_guards)."""
    assert v5.service._fix_tags_on() is True
    v4 = prompts_with_current(
        tmp_path / "v4"
    )  # 기본 고정 = 사례 v4 (같은 tmp_path 의 v5 사본을 덮지 않게 다른 폴더)
    assert dataclasses.replace(v5.service, prompts=v4)._fix_tags_on() is False
    assert dataclasses.replace(v5.service, prompts=None)._fix_tags_on() is False
    await to_success(v5)
    reviewed = await succeed(v5, cleaned_output())
    assert reviewed["stage"] == "incident_review"
    assert not any("태그 없음" in c for c in reviewed["incident_checks"]), reviewed[
        "incident_checks"
    ]
    fixes = reviewed["incident_draft"]["accepted_fixes"]
    untagged = [fixes[0].split("] ", 1)[1], *fixes[1:]]
    v5.push(check_output())
    edited = await v5.post(
        "incident/validate", incident=reviewed["incident_draft"] | {"accepted_fixes": untagged}
    )
    assert edited.status_code == 200, edited.text
    checks = edited.json()["incident_checks"]
    assert any("정답 조치 1개에 태그 없음" in c for c in checks), checks


async def test_cleanup_input_is_pseudonymized(v5: Session) -> None:
    await to_success(v5)
    v5.push(v5_output(incident=None, missing_fields=["accepted_fixes"]))
    v5.push(answer_output(), check_output())
    response = await v5.post(
        "success",
        **(SUCCESS | {"alternatives": "ops@example.com 으로 알림을 받아 재처리하는 방법"}),
    )
    assert response.status_code == 200, response.text
    cleanup = v5.backend.prompts[-3]
    assert "success_answers" in cleanup
    assert "ops@example.com" not in cleanup and "[CONTACT_1]" in cleanup


async def test_v4_success_has_no_cleanup_turn(session: Session) -> None:
    """사례 v4 (CURRENT 를 v4 로 되돌린 경우 — conftest 기본 고정) — 정리 턴 없이 기준 답안·검증 두 번만. v4 출력 경로도 그대로 돈다."""
    await session.start()
    session.push(
        IncidentInterviewOutput(
            incident=case(), conditions=SUMMARY, evidence={k: [v] for k, v in FACTS.items()}
        )
    )
    made = await session.post("project", text=PROJECT)
    assert made.status_code == 200, made.text
    assert made.json()["incident_draft"]["symptom"] == FACTS["symptom"]
    trapped = await session.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    calls = len(session.backend.calls)
    state = await session.success_step()
    assert len(session.backend.calls) - calls == 2
    assert state["answer_validation"]["passed"] is True
    assert [p["prompt"] for p in state["incident_provenance"]] == ["interview_incident_extended@4"]
    assert f"{CONDITIONS_TOLD}{FACTS['conditions']}" in _case_text(state).splitlines()


# ---------------------------------------------------------------- 재료 칸 점검의 예시 닮음 (재료 검토 H1)
@pytest.mark.parametrize("shown", ["pub:sw.backend:retry-double-processing", None])
async def test_material_similarity_compares_with_the_examples_actually_shown(
    tmp_path: Path, detectors: Detectors, monkeypatch: pytest.MonkeyPatch, shown: str | None
) -> None:
    """재료 칸 점검의 공개 예시 닮음은 이번 재료 생성에 실제로 보인 예시(provenance 의 예시 id)와 비교한다. v2 예시 목록(백엔드 앞 두 건 —
    list-query-per-row·read-modify-write-lost-update)과 비교하면 보인 셋째 재료를 옮겨도 놓치고, 예시를 보이지 않은 생성(id 없음)이
    앞 두 건과 닮았다고 했다. 재료 생성 판(v2·v3)과 무관하게 서비스가 기록된 id 로 되찾는다 — 생성 함수는 가짜로 바꾼다."""
    catalog = load_incidents(REPO / "incidents" / "public_v1")
    copied = incident_by_id(catalog, shown or "pub:sw.backend:list-query-per-row")
    assert copied is not None and copied.feature is not None
    feature = copied.feature.model_copy(update={"reviewed": False, "starter": None})

    async def seeded(
        incident: PublicIncident, template: Any, **_: Any
    ) -> tuple[PublicIncident, list[Provenance], list[str]]:
        made = Provenance(
            provenance_id="seed",
            prompt="interview_feature_seed@2",
            prompt_sha256="0" * 64,
            model="opencode:fake",
            ontology_version="onto-test",
            fewshot_ids=[shown] if shown else [],
        )
        coding = incident.model_copy(
            update={"feature": feature, "templates": [template.manifest.template_id]}
        )
        return coding, [made], []

    monkeypatch.setattr(service_module, "prepare_coding_incident", seeded)
    service, backend, store, postings, clock = make_service(
        tmp_path, detectors, tasks=FakeTaskMaker(), common_store=InMemoryCommonStore()
    )
    service.public_incidents = catalog
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        s = Session(client, backend, service, store, postings, tmp_path, clock)
        await confirmed(s)
        assert (await s.post("competencies", competency_ids=SELECTED)).status_code == 200
        done = await s.generate(competency_ids=SELECTED)
    assert done.status_code == 200, done.text
    spec = done.json()["spec"]
    assert spec is not None, done.json()["generation"]
    similar = [f for f in spec["review_flags"] if "와 크게 닮음" in f]
    if shown:
        assert len(similar) == 1 and f"공개 예시 {shown} 와 크게 닮음" in similar[0]
    else:
        assert similar == []


@pytest.mark.parametrize(
    ("fix", "trap"),
    [
        # 낱말 속 '함정:' 이 조치 글에서 가짜 함정을 시작하지 않는다 (design_trap 은 낱말 경계를 보지 않는다)
        (FixDraft(tag="복구", action="보안함정: 우회 경로를 막음"), None),
        # 함정 글 속 '전제조건:' 에서 함정이 끊기지 않는다 · 조건 칸의 '제약조건-3개' 는 그대로
        (
            FixDraft(
                tag="복구",
                action="요청 식별자로 중복 막기",
                condition="제약조건-3개 제한",
                trap="전제조건: 확인 없이 따로 갱신",
            ),
            "전제조건 확인 없이 따로 갱신",
        ),
        (FixDraft(tag="진단", action="로그 대조", condition="함정(재시도) 없음"), None),
    ],
)
def test_trap_markers_inside_words_do_not_fool_the_trap_reader(
    fix: FixDraft, trap: str | None
) -> None:
    from task_spec.interview.incident import readme_fix
    from task_spec.starter.traps import design_trap

    line = readme_fix(fix)
    assert design_trap(line) == trap
    if fix.condition.startswith("제약조건"):
        assert "제약조건-3개" in line


@pytest.mark.parametrize("none", ["(없음)", "[N/A]", "없음.", "해당 사항 없음"])
def test_none_like_fix_parts_are_empty_like_the_material_designs(none: str) -> None:
    """반박 검토 3차 1: 사례 정답 조치도 재료 허용 설계와 같은 '없음' 판정 — '— 함정: (없음)' 을 남기지 않는다."""
    from task_spec.interview.incident import readme_fix
    from task_spec.starter.traps import design_trap

    line = readme_fix(
        FixDraft(tag="복구", action="요청 식별자로 중복 막기", condition=none, trap=none)
    )
    assert line == "[복구] 요청 식별자로 중복 막기" and design_trap(line) is None
    kept = readme_fix(
        FixDraft(tag="복구", action="재고 없음 상태를 막음", trap="재고 없음 상태를 무시")
    )
    assert design_trap(kept) == "재고 없음 상태를 무시"


async def test_cleanup_accepts_an_answer_that_only_rewrites_the_fixes(v5: Session) -> None:
    """2026-12-01 dev: 정리 모드의 모델이 흔한 처방·실패 이유를 비우거나(형식 오류) 정답 조치 근거만 인용해(미완성) 정리 턴 5/10 이
    실패했다. 정리 턴은 정답 조치·흔한 처방·실패 이유만 바꾸므로 — 비운 칸은 지금 초안에서, 다른 칸 근거는 지금 상태에서 채워 받는다."""
    before = (await to_success(v5))["incident_draft"]
    sparse = {
        "question": "",
        "conditions": "",
        "evidence": {"accepted_fixes": [FACTS["accepted_fixes"], ALT_QUOTE]},
        "missing_fields": ["symptom"],  # 모델의 '빠진 칸' 표시는 정리 턴에서 무시한다
        "incident": {
            "title": "",
            "symptom": "",
            "root_cause": "",
            "naive_fix": "",
            "why_naive_fails": "",
            "key_insight": "",
            "deep_structure": "",
            "accepted_fixes": [
                FIX.model_dump(),
                {"tag": "재발 방지", "action": ALT_ACTION, "trap": "재시도를 막기만 함"},
            ],
        },
    }
    state = await succeed(v5, Completion(json.dumps(sparse, ensure_ascii=False)))
    draft = state["incident_draft"]
    assert any(ALT_ACTION in f for f in draft["accepted_fixes"])  # 대안이 정답 조치로
    for key in ("title", "symptom", "root_cause", "key_insight", "deep_structure"):
        assert draft[key] == before[key]
    assert draft["naive_fix"] and draft["why_naive_fails"]
    assert state["answer_validation"]["incident_sha256"] == digest(draft)


# ── #383 인터뷰 흐름 점검 — 다시 내기·되돌리기 ─────────────────────────────

NEW_ALT = "요청마다 고유 키를 확인해서 다시 처리하지 않는 처리"
NEW_ALT_QUOTE = "요청마다 고유 키를 확인해서"


def recleaned_output() -> IncidentInterviewOutputV5:
    """다시 낸 ⑤ 의 새 대안을 정답 조치로 쓴 정리 턴 응답 — 다른 칸은 일부러 바꿔 둔다 (정답 조치만 쓰여야 한다)."""
    output = cleaned_output(naive_fix="정리 턴이 지어낸 흔한 처방", title="정리 턴이 바꾼 제목")
    return output.model_copy(
        update={
            "incident": output.incident.model_copy(  # type: ignore[union-attr]
                update={
                    "accepted_fixes": [
                        FIX.model_copy(update={"condition": SUCCESS["invariants"]}),
                        FixDraft(tag="재발 방지", action=NEW_ALT, trap="재시도를 막기만 함"),
                    ]
                }
            ),
            "evidence": output.evidence
            | {"accepted_fixes": [FACTS["accepted_fixes"], NEW_ALT_QUOTE]},
        }
    )


async def _reviewed_with_edit(s: Session, **edit: Any) -> dict[str, Any]:
    """⑤ 첫 제출(정리 턴) → ⑥ 에서 담당자가 사례를 고쳐 검증."""
    await to_success(s)
    reviewed = await succeed(s, cleaned_output())
    assert reviewed["incident_evidence"]["accepted_fixes"] == [FACTS["accepted_fixes"], ALT_QUOTE]
    s.push(check_output())
    edited = await s.post("incident/validate", incident=reviewed["incident_draft"] | edit)
    assert edited.status_code == 200, edited.text
    return dict(edited.json())


@pytest.mark.parametrize("via_revise", [True, False])
async def test_resubmitting_success_with_the_quoted_alternative_changed_redoes_only_the_fixes(
    v5: Session, via_revise: bool
) -> None:
    """#383 A1: 정리 턴은 ⑤ 첫 제출에만 돌고 ⑤ 대안을 인용해 정답 조치 근거로 남긴다. ⑥ 에서(바로, 또는 revise success 로 돌아가)
    그 대안을 고쳐 다시 내면 기준 답안 검증이 옛 인용을 찾지 못해 매번 503 이었다. 이제 근거가 사라진 그때만 정답 조치 칸만 다시
    정리한다 — ⑥ 에서 고친 다른 칸(흔한 처방)과 제목은 그대로."""
    edited = await _reviewed_with_edit(v5, naive_fix="담당자가 손본 흔한 처방")
    if via_revise:
        back = await v5.post("revise", target="success", note="대안을 바꿈")
        assert back.status_code == 200 and back.json()["stage"] == "success_interview"
    v5.push(recleaned_output(), answer_output(), check_output())
    calls = len(v5.backend.calls)
    response = await v5.post("success", **(SUCCESS | {"alternatives": NEW_ALT}))
    assert response.status_code == 200, response.text
    state = response.json()
    assert len(v5.backend.calls) - calls == 3  # 정답 조치만 다시 정리 · 기준 답안 · 검증
    draft = state["incident_draft"]
    assert draft["accepted_fixes"][-1] == f"[재발 방지] {NEW_ALT} — 함정: 재시도를 막기만 함"
    assert (
        draft["naive_fix"] == "담당자가 손본 흔한 처방"
    )  # ⑥ 수정 그대로 (정리 턴이 쓴 글로 덮지 않음)
    assert draft["title"] == edited["incident_draft"]["title"]
    assert state["incident_evidence"]["accepted_fixes"] == [FACTS["accepted_fixes"], NEW_ALT_QUOTE]
    assert state["answer_validation"]["passed"] is True


async def test_a_failed_redo_drops_only_the_quotes_the_new_answer_no_longer_says(
    v5: Session,
) -> None:
    """#383 A1: 다시 정리하지 못하면(공급자 오류) 지금 글에 없는 인용만 빼고 기준 답안으로 간다 — 예전처럼 막히지 않는다."""
    await _reviewed_with_edit(v5, title="응답 유실 뒤 재시도로 생긴 중복 저장")
    v5.backend.push(RuntimeError("공급자 오류"))
    v5.push(answer_output(), check_output())
    response = await v5.post("success", **(SUCCESS | {"alternatives": NEW_ALT}))
    assert response.status_code == 200, response.text
    assert response.json()["incident_evidence"]["accepted_fixes"] == [FACTS["accepted_fixes"]]


async def test_resubmitting_success_without_touching_the_quoted_text_runs_no_cleanup(
    v5: Session,
) -> None:
    """정답 조치 근거가 지금 글에 그대로 있으면 다시 내는 ⑤ 는 예전처럼 정리 턴 없이 (기준 답안 · 검증 두 번)."""
    await _reviewed_with_edit(v5, title="응답 유실 뒤 재시도로 생긴 중복 저장")
    calls = len(v5.backend.calls)
    await succeed(v5)
    assert len(v5.backend.calls) - calls == 2


async def test_the_same_trap_answers_again_keep_success_and_the_reviewed_fixes(v5: Session) -> None:
    """#383 A3: 같은 ④ 를 다시 내도 예전에는 ⑤ 답을 지워, 다음 ⑤ 가 첫 제출이 되어 정리 턴이 ⑥ 에서 고친 정답 조치를 덮었다. 이제 같은
    ④ 면 ⑤ 답을 두고 확인만 푼다 — 다음 ⑤ 는 정리 턴 없이, 고친 정답 조치 그대로. (④ 가 바뀌면 지금처럼 지운다 — 위 테스트)"""
    reviewed = await _reviewed_with_edit(v5)
    fixes = reviewed["incident_draft"]["accepted_fixes"][:1]
    v5.push(check_output())
    narrowed = await v5.post(
        "incident/validate", incident=reviewed["incident_draft"] | {"accepted_fixes": fixes}
    )
    assert narrowed.status_code == 200, narrowed.text
    assert (await v5.post("revise", target="trap", note="④ 다시 확인")).status_code == 200
    same = await v5.post("trap", **REAL_TRAP)
    assert same.status_code == 200, same.text
    assert same.json()["stage"] == "success_interview"
    assert same.json()["success_answers"] is not None
    calls = len(v5.backend.calls)
    again = await succeed(v5)
    assert len(v5.backend.calls) - calls == 2  # 정리 턴 없음
    assert again["incident_draft"]["accepted_fixes"] == fixes


async def test_revise_goes_back_only_to_steps_already_passed(v5: Session) -> None:
    """#383 A2: revise 가 앞 단계로도 건너뛰었다 — ④ 전에 ⑤(④ 답 없음), ④ 직후 ⑥(⑤ 답 없어 확인할 수 없음). 이제 지나온 단계로만:
    ⑤ 는 사례 초안과 ④ 답이 있어야, ⑥ 은 ⑤ 를 낸 뒤에만 — 아니면 ③ 대화로(답할 질문과 함께)."""
    await v5.start()
    v5.push(v5_output())
    made = await v5.post("project", text=PROJECT)
    assert made.json()["stage"] == "trap_interview"  # 초안은 있고 ④ 전
    early = await v5.post("revise", target="success", note="성공 기준부터")
    assert early.status_code == 422 and service_module.REVISE_NOT_YET in early.text
    assert (await v5.post("trap", **REAL_TRAP)).json()["stage"] == "success_interview"
    back = await v5.post("revise", target="incident", note="사례 보완")  # ⑤ 를 내기 전
    assert back.status_code == 200, back.text
    state = back.json()
    assert state["stage"] == "incident_interview"
    assert state["incident_messages"][-1]["role"] == "assistant"  # 답할 질문


async def test_revise_still_returns_to_review_after_success_was_answered(v5: Session) -> None:
    """⑥ → ⑤ 로 돌아간 뒤 ⑤ 를 고치지 않고 사례 확인(⑥)으로 다시 가는 길은 그대로 — ⑤ 답이 있으면 ⑥."""
    await to_success(v5)
    await succeed(v5, cleaned_output())
    assert (await v5.post("revise", target="success", note="성공 기준 보기")).status_code == 200
    review = await v5.post("revise", target="incident", note="사례 확인")
    assert review.status_code == 200 and review.json()["stage"] == "incident_review"
