"""사례 인터뷰 D1 흐름 (#262) — 포크 test_interview_incident.py 의 시나리오를 이 레포 서비스·가명화에 맞춰 옮겼다. 가상 데이터만."""

from __future__ import annotations

import copy
import os
import stat
from pathlib import Path

import httpx
import pytest

from task_spec.api.app import create_app
from task_spec.interview.incident import incident_digest
from task_spec.interview.service import NOTE_TRAP_UNKNOWN
from task_spec.interview.text import (
    CASE_OPENING,
    CASE_REOPEN_QUESTION,
    SCOPE_QUESTIONS,
    TRAP_FOLLOW_UP_LEAD,
    TRAP_RETRY_NOTICE,
    TRAP_UNKNOWN_FOLLOW_UP_LEAD,
)
from task_spec.llm.backend import Completion
from task_spec.prompting import PromptRegistry
from task_spec.schemas import PublicIncident
from task_spec.schemas.interview_incident import IncidentInterviewOutput
from tests.api.conftest import make_settings
from tests.interview.conftest import (
    FACTS,
    JD_LINES,
    PROJECT,
    REPO,
    Session,
    case,
    complete_output,
    make_service,
)


async def test_start_from_posting_pseudonymizes_jd_and_skips_known_team_context(
    session: Session,
) -> None:
    state = await session.start()
    assert state["stage"] == "incident_interview"  # 공고에 90일 성과·판단 기준이 있다
    assert state["scope_fields"] == [] and state["team_context"]["decision_situation"]
    assert state["incident_messages"] == [
        {"role": "assistant", "text": CASE_OPENING, "message_id": None}
    ]
    assert state["company"] == "(주)가상테크" and state["posting_context"]["sub"] == "sw.backend"
    # 회사 이름은 표기 변형까지 ORG 토큰으로 — 공고 줄도 가명화한 글만 저장한다
    assert "[ORG_1] 물류팀" in state["jd_text"] and "가상테크" not in state["jd_text"]
    assert state["revision"] == 1 and state["ui_drafts"] == {}
    path = session.mapping_path()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(path.parent).st_mode) == 0o700


async def test_scope_questions_only_for_missing_team_context(session: Session) -> None:
    session.postings.posting_lines = list(JD_LINES)  # 팀 맥락 줄 없음
    state = await session.start()
    assert state["stage"] == "scope_interview"
    assert state["scope_messages"][-1]["text"] == SCOPE_QUESTIONS["expected_outcome_90_days"]
    first = await session.post("messages", text="입사 90일 안에 중복 저장 장애를 0건으로 만든다")
    assert first.status_code == 200, first.text
    assert first.json()["scope_messages"][-1]["text"] == SCOPE_QUESTIONS["decision_situation"]
    second = await session.post("messages", text="미정")
    assert second.status_code == 200
    body = second.json()
    assert body["stage"] == "incident_interview"
    assert body["team_context"]["expected_outcome_90_days"].startswith("입사 90일")
    assert body["team_context"]["decision_situation"] is None  # '미정' 은 맥락으로 쓰지 않는다
    assert not session.backend.prompts  # 고정 질문 단계는 LLM 을 부르지 않는다


async def test_followup_then_confirmation_and_invalidation(session: Session) -> None:
    await session.start()
    session.push(
        IncidentInterviewOutput(missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?")
    )
    first = await session.post("project", text=PROJECT.replace(FACTS["root_cause"], ""))
    assert first.status_code == 200, first.text
    assert first.json()["stage"] == "incident_interview"
    assert first.json()["incident_messages"][-1]["text"] == "원인은 어떻게 확인했나요?"
    session.push(complete_output())
    reply = await session.post("messages", text=FACTS["root_cause"])
    assert reply.status_code == 200, reply.text
    assert reply.json()["stage"] == "trap_interview"
    trapped = await session.post(
        "trap",
        attempted_fix=FACTS["naive_fix"],
        observed_result="복구가 막힘",
        why_failed=FACTS["why_naive_fails"],
    )
    assert trapped.status_code == 200, trapped.text
    assert trapped.json()["stage"] == "success_interview"
    state = await session.success_step()
    assert state["stage"] == "incident_review" and state["incident_confirmed"] is None
    draft = PublicIncident.model_validate(state["incident_draft"])
    # 인터뷰 사례는 회사 사례 id — 인터뷰 동안 고정, D2 에서 그대로 등록
    assert draft.incident_id == state["incident_id"] and draft.incident_id.startswith(
        "co:sw.backend:"
    )
    assert draft.org == "[ORG_1]" and draft.url == draft.published == "" and not draft.verified
    # 발생 조건은 증상에 붙이지 않고 확인된 사례 인터뷰 글에 담당자 말 그대로 (H1, #351 순서 3)
    assert FACTS["conditions"] not in draft.symptom
    assert (
        f"발생 조건(담당자 진술): {FACTS['conditions']}"
        in draft.known_incident_cases[0].interview_text
    )
    assert [c.is_trap for c in draft.known_incident_cases] == [False, True]
    assert all(c.answer_text for c in draft.known_incident_cases)
    assert len(state["incident_provenance"]) == 2
    assert state["incident_evidence"]["root_cause"] == [FACTS["root_cause"]]
    assert state["answer_validation"]["passed"] is True
    tampered = {**state["incident_draft"], "sub": "sw.frontend"}
    assert (
        await session.post("incident/confirm", incident=tampered, reviewer="확인자")
    ).status_code == 422
    assert (
        await session.post("incident/confirm", incident=state["incident_draft"], reviewer=" ")
    ).status_code == 422
    stale_revision = session.revision
    confirmed = await session.post(
        "incident/confirm", incident=state["incident_draft"], reviewer="확인자"
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["stage"] == "competencies"
    assert not confirmed.json()["incident_confirmed"]["verified"]
    stale = await session.client.post(
        f"/interviews/{session.interview_id}/incident/confirm",
        json={
            "revision": stale_revision,
            "incident": state["incident_draft"],
            "reviewer": "확인자",
        },
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "interview_conflict"
    revised = await session.post("revise", target="incident", note="원인 설명 정정")
    assert revised.status_code == 200 and revised.json()["incident_confirmed"] is None
    assert revised.json()["stage"] == "incident_review"
    assert revised.json()["review_note"] == "원인 설명 정정"


REAL_TRAP = {
    "attempted_fix": "요청마다 재시도 횟수를 줄였다",
    "observed_result": "복구가 막힘",
    "why_failed": "응답 유실 뒤 복구할 길이 없어짐",
}


async def _trap_without_draft(session: Session) -> None:
    """③ 이 처음 대응만 빠진 채 끝난다 — 초안 없이 ④ 로."""
    await session.start()
    session.push(
        complete_output(
            incident=None,
            missing_fields=["naive_fix", "why_naive_fails"],
            evidence={
                k: [v] for k, v in FACTS.items() if k not in ("naive_fix", "why_naive_fails")
            },
        )
    )
    first = await session.post("project", text=PROJECT)
    assert first.status_code == 200, first.text
    assert first.json()["stage"] == "trap_interview" and first.json()["incident_draft"] is None
    assert first.json()["incident_messages"] == []  # ④ 화면이 이어받아 질문을 붙이지 않는다


async def test_trap_that_reopens_the_case_explains_why_before_the_question(
    session: Session,
) -> None:
    """처음 대응을 넣어 다시 정리하니 원인이 빠졌다 — ③ 으로 돌아가며 이유를 앞에 붙이고, 그 안내는 모델에 보내지 않는다."""
    await _trap_without_draft(session)
    session.push(
        complete_output(
            incident=None, missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
        )
    )
    trapped = await session.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    body = trapped.json()
    assert body["stage"] == "incident_interview" and body["incident_missing"] == ["root_cause"]
    assert body["incident_messages"][-1] == {
        "role": "assistant",
        "text": f"{TRAP_FOLLOW_UP_LEAD} 원인은 어떻게 확인했나요?",
        "message_id": None,
    }
    # 안내는 ④ 에서 돌아올 때만 — ③ 대화의 다음 질문에는 붙지 않는다
    session.push(
        complete_output(incident=None, missing_fields=["conditions"], question="언제 생기나요?")
    )
    again = await session.post("messages", text=FACTS["root_cause"])
    assert again.status_code == 200, again.text
    assert again.json()["incident_messages"][-1]["text"] == "언제 생기나요?"
    sent = session.backend.prompts[-1]
    assert "원인은 어떻게 확인했나요?" in sent and TRAP_FOLLOW_UP_LEAD not in sent
    # 모델이 흔한 대응을 고쳐 써도 사례에는 담당자 답 그대로 — 초안이 ④ 전에 있던 경로와 같다
    session.push(complete_output(incident=case().model_copy(update={"naive_fix": "모델 요약"})))
    done = await session.post("messages", text=FACTS["conditions"])
    assert done.status_code == 200, done.text
    # 처음 대응은 이미 받았다 — ④ 를 다시 묻지 않는다
    assert done.json()["stage"] == "success_interview"
    draft = done.json()["incident_draft"]
    assert draft["naive_fix"] == REAL_TRAP["attempted_fix"]
    assert draft["why_naive_fails"] == REAL_TRAP["why_failed"]


async def test_trap_that_completes_the_case_adds_no_lead_and_keeps_the_answer(
    session: Session,
) -> None:
    await _trap_without_draft(session)
    session.push(complete_output(incident=case().model_copy(update={"naive_fix": "모델 요약"})))
    trapped = await session.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    body = trapped.json()
    assert body["stage"] == "success_interview" and body["incident_messages"] == []
    assert body["incident_draft"]["naive_fix"] == REAL_TRAP["attempted_fix"]


@pytest.mark.parametrize("outside", [False, True])
async def test_trap_fields_written_from_the_trap_answers_keep_the_model_text(
    session: Session, outside: bool
) -> None:
    """#352 M3: ③ 모델이 ④ 답을 보고 두 칸을 썼고 두 칸의 근거를 모두 ④ 답에서 인용했으면 모델 글을 둔다 — 덮어쓰면 관찰 결과가
    빠지고 ④ 답의 1인칭 서술이 그대로 남았다. 한 칸이라도 ④ 답 밖(프로젝트 글)만 인용했으면 지금처럼 답 그대로 (outside)."""
    await _trap_without_draft(session)
    written = case().model_copy(
        update={
            "naive_fix": "재시도 횟수만 줄이는 대응 — 복구가 막힘",
            "why_naive_fails": "응답 유실 뒤 복구할 길이 없어짐",
        }
    )
    evidence = {k: [v] for k, v in FACTS.items()} | {
        "naive_fix": [REAL_TRAP["attempted_fix"], REAL_TRAP["observed_result"]],
        # outside: 프로젝트 글 인용 + ④ 답과 겹치는 한 낱말뿐 — ④ 근거로 치지 않는다 (반박 검토 A1-1)
        "why_naive_fails": [FACTS["why_naive_fails"], "복구할"]
        if outside
        else [REAL_TRAP["why_failed"]],
    }
    session.push(complete_output(incident=written, evidence=evidence))
    trapped = await session.post("trap", **REAL_TRAP)
    assert trapped.status_code == 200, trapped.text
    draft = trapped.json()["incident_draft"]
    expected = (
        REAL_TRAP
        if outside
        else {"attempted_fix": written.naive_fix, "why_failed": written.why_naive_fails}
    )
    assert (draft["naive_fix"], draft["why_naive_fails"]) == (
        expected["attempted_fix"],
        expected["why_failed"],
    )
    # 같은 답을 다시 내면 초안을 그대로 둔다 — 모델 글을 원문으로 되돌리지 않는다 (반박 검토 A1-2)
    same = await session.post("trap", **REAL_TRAP)
    assert same.status_code == 200, same.text
    assert same.json()["incident_draft"]["naive_fix"] == draft["naive_fix"]
    # 답을 바꿔 다시 내면(초안이 있다) 모델은 새 답을 보지 못했다 — 새 답 그대로
    changed = REAL_TRAP | {"attempted_fix": "요청을 큐에 넣고 재시도를 막았다"}
    again = await session.post("trap", **changed)
    assert again.status_code == 200, again.text
    assert again.json()["incident_draft"]["naive_fix"] == changed["attempted_fix"]


async def test_unknown_trap_that_reopens_the_case_says_so_and_notes_it_once(
    session: Session,
) -> None:
    await _trap_without_draft(session)
    session.push(
        complete_output(
            incident=None, missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
        )
    )
    trapped = await session.post("trap", unknown=True)
    assert trapped.status_code == 200, trapped.text
    last = trapped.json()["incident_messages"][-1]["text"]
    assert last == f"{TRAP_UNKNOWN_FOLLOW_UP_LEAD} 원인은 어떻게 확인했나요?"
    # 모델이 비고를 빠뜨려도 서버가 한 줄 넣는다 — 가상 함정 후보(모델의 흔한 대응)는 그대로 둔다
    session.push(complete_output())
    done = await session.post("messages", text=FACTS["root_cause"])
    assert done.status_code == 200, done.text
    draft = done.json()["incident_draft"]
    assert draft["notes"].split("\n").count(NOTE_TRAP_UNKNOWN) == 1
    assert draft["naive_fix"] == FACTS["naive_fix"]


async def test_trap_still_missing_in_the_case_chat_goes_back_to_the_trap_step(
    session: Session,
) -> None:
    """③ 대화로는 처음 대응을 채울 수 없다 — 오류로 막지 않고 ④ 로 돌려보낸다. ④ 에서 그러면 저장하지 않고 오류."""
    await _trap_without_draft(session)
    session.push(
        complete_output(
            incident=None, missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
        )
    )
    assert (await session.post("trap", **REAL_TRAP)).status_code == 200
    session.push(
        complete_output(
            incident=None,
            missing_fields=["naive_fix"],
            evidence={k: [v] for k, v in FACTS.items() if k != "naive_fix"},
        )
    )
    back = await session.post("messages", text=FACTS["root_cause"])
    assert back.status_code == 200, back.text
    body = back.json()
    assert body["stage"] == "trap_interview" and body["trap_answers"]["attempted_fix"]
    assert body["incident_messages"][-1]["text"] == TRAP_RETRY_NOTICE
    # ④ 에서 다시 내도 여전히 빠지면 — 저장하지 않는다 (④ 를 고쳐 다시 내면 된다)
    before = copy.deepcopy(session.store.rows[session.interview_id])
    session.push(
        complete_output(
            incident=None,
            missing_fields=["naive_fix"],
            evidence={k: [v] for k, v in FACTS.items() if k != "naive_fix"},
        )
    )
    failed = await session.post("trap", **REAL_TRAP)
    assert failed.status_code == 503 and failed.json()["error"]["code"] == "service_unavailable"
    assert session.store.rows[session.interview_id] == before
    session.push(complete_output())
    done = await session.post("trap", **REAL_TRAP)
    assert done.status_code == 200, done.text
    assert done.json()["stage"] == "success_interview"
    sent = session.backend.prompts[-1]
    assert TRAP_RETRY_NOTICE not in sent and TRAP_FOLLOW_UP_LEAD not in sent


async def test_back_to_the_case_before_a_draft_asks_what_to_add(session: Session) -> None:
    """④ 에서 사례로 돌아왔는데 마지막 글이 담당자 답이면 답할 질문이 없다 — 고정 안내를 붙이고 모델에는 보내지 않는다."""
    await _trap_without_draft(session)
    back = await session.post("revise", target="incident", note="원인 보충")
    assert back.status_code == 200, back.text
    assert back.json()["stage"] == "incident_interview"
    assert back.json()["incident_messages"][-1]["text"] == CASE_REOPEN_QUESTION
    again = await session.post("revise", target="incident", note="원인 보충")
    assert again.status_code == 200, again.text
    assert [m["text"] for m in again.json()["incident_messages"]].count(CASE_REOPEN_QUESTION) == 1
    session.push(complete_output(incident=None, missing_fields=["naive_fix", "why_naive_fails"]))
    await session.post("messages", text=FACTS["root_cause"])
    assert CASE_REOPEN_QUESTION not in session.backend.prompts[-1]


async def test_continue_without_reviewer_keeps_validation_and_records_the_version(
    session: Session,
) -> None:
    await session.start()
    session.push(complete_output())
    assert (await session.post("project", text=PROJECT)).status_code == 200
    assert (await session.post("trap", unknown=True)).status_code == 200
    state = await session.success_step(trap=False)
    draft = state["incident_draft"]
    assert [c["is_trap"] for c in draft["known_incident_cases"]] == [False]
    edited = copy.deepcopy(draft)
    edited["known_incident_cases"][0]["answer_text"] += "\n추가로 쓴 기준"
    # 고친 답안은 다시 검증해야 확인할 수 있다
    assert (await session.post("incident/confirm", incident=edited)).status_code == 422
    response = await session.post("incident/confirm", incident=draft)
    assert response.status_code == 200, response.text
    selected = response.json()
    assert selected["stage"] == "competencies" and selected["incident_confirmed"] == draft
    record = selected["incident_confirmation"]
    assert record["reviewer"] is None and record["revision"] == state["revision"]
    assert record["sha256"] == incident_digest(PublicIncident.model_validate(draft))


async def test_contacts_are_pseudonymized_before_the_model_and_secrets_never_reach_it(
    session: Session,
) -> None:
    await session.start()
    rejected = await session.post("project", text="password=private")
    assert rejected.status_code == 422 and rejected.json()["error"]["code"] == "interview_invalid"
    assert not session.backend.prompts
    session.push(IncidentInterviewOutput(missing_fields=["root_cause"], question="원인은요?"))
    reply = await session.post(
        "messages", text="가상테크 물류팀 alert@example.com 으로 중복 저장 알림이 왔다"
    )
    assert reply.status_code == 200, reply.text
    sent = session.backend.prompts[-1]
    assert "alert@example.com" not in sent and "[CONTACT_1]" in sent
    assert "가상테크" not in sent and "[ORG_1]" in sent
    stored = reply.json()["incident_messages"][-2]["text"]
    assert "[CONTACT_1]" in stored and "@" not in stored


async def test_bad_model_output_does_not_advance_or_save(session: Session) -> None:
    await session.start()
    before = copy.deepcopy(session.store.rows[session.interview_id])
    session.backend.push(Completion("broken-json"), Completion("broken-again"))
    response = await session.post("messages", text="중복 저장이 발생했다")
    assert response.status_code == 503 and response.json()["error"]["code"] == "service_unavailable"
    after = session.store.rows[session.interview_id]
    assert after.revision == before.revision and after.state == before.state


async def test_model_output_with_contact_or_unknown_token_is_rejected(session: Session) -> None:
    await session.start()
    session.push(
        IncidentInterviewOutput(
            missing_fields=["root_cause"], question="ops@example.com 으로 문의했나요?"
        )
    )
    leaked = await session.post("messages", text="중복 저장이 발생했다")
    assert leaked.status_code == 503
    session.push(
        IncidentInterviewOutput(
            missing_fields=["root_cause"], question="[PERSON_7] 님이 확인했나요?"
        )
    )
    forged = await session.post("messages", text="중복 저장이 발생했다")
    assert forged.status_code == 503
    assert session.revision == 1


async def test_message_id_replay_is_idempotent_and_conflicts_on_different_text(
    session: Session,
) -> None:
    await session.start()
    session.push(IncidentInterviewOutput(missing_fields=["root_cause"], question="원인은요?"))
    body = {"text": "중복 저장이 발생했다", "message_id": "8a8b0c1e-0000-4000-8000-000000000001"}
    first = await session.post("messages", **body)
    assert first.status_code == 200
    calls = len(session.backend.prompts)
    replay = await session.client.post(
        f"/interviews/{session.interview_id}/messages", json={**body, "revision": 1}
    )
    assert replay.status_code == 200 and replay.json() == first.json()
    assert len(session.backend.prompts) == calls
    conflict = await session.post("messages", **{**body, "text": "다른 내용"})
    assert conflict.status_code == 409


async def test_stage_and_revision_guards(session: Session) -> None:
    await session.start()
    assert (await session.post("trap", unknown=True)).status_code == 409  # 아직 사례 대화 단계
    stale = await session.client.post(
        f"/interviews/{session.interview_id}/messages", json={"text": "가상", "revision": 99}
    )
    assert stale.status_code == 409
    missing = await session.client.get("/interviews/int-" + "0" * 32)
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "interview_not_found"
    unknown_posting = await session.client.post(
        "/interviews", json={"posting_id": "prov-ffffffffffff"}
    )
    assert (
        unknown_posting.status_code == 404
        and unknown_posting.json()["error"]["code"] == "posting_not_found"
    )


def _without_current(tmp: Path) -> PromptRegistry:
    """인터뷰 프롬프트 판 파일만 (CURRENT 없음) — 평가 전 상태."""
    root = tmp / "prompts-no-current"
    for task in ("interview_incident_extended", "interview_answer", "interview_answer_check"):
        (root / task).mkdir(parents=True)
        for f in (REPO / "prompts" / task).glob("v*.md"):
            (root / task / f.name).write_text(f.read_text("utf-8"), "utf-8")
    return PromptRegistry(root)


async def test_not_ready_without_current_prompts(tmp_path: Path, detectors) -> None:
    service, backend, *_ = make_service(tmp_path, detectors, prompts=_without_current(tmp_path))
    assert not service.ready()
    app = create_app(settings=make_settings(tmp_path))
    app.state.interviews = service
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post("/interviews", json={"posting_id": "prov-0123456789ab"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "interview_not_ready"
    assert not backend.prompts


async def test_discard_deletes_mapping_and_closes_the_interview(session: Session) -> None:
    await session.start()
    assert session.mapping_path().is_file()
    response = await session.client.post(f"/interviews/{session.interview_id}/discard")
    assert response.status_code == 200
    body = response.json()
    assert body["stage"] == "discarded" and body["discard_reason"] == "recruiter"
    assert not session.mapping_path().parent.exists()
    closed = await session.post("messages", text="계속")
    assert closed.status_code == 409 and closed.json()["error"]["code"] == "interview_closed"
    viewed = await session.client.get(f"/interviews/{session.interview_id}")
    assert viewed.status_code == 200 and viewed.json()["stage"] == "discarded"


async def test_case_draft_with_new_hanja_is_asked_again_then_blocked(session: Session) -> None:
    """2026-11-30 사용자 '한자는 막는다' (llm/hanja): 입력에 없던 한자가 든 ③ 출력은 칸 위치를 알려 한 번 더 받고, 또 섞이면 그 턴을
    저장하지 않고 다시 시도 안내(503) — 표시만 하던 #352 M12 를 바꿨다."""
    import json

    await session.start()
    clean = complete_output().model_dump(mode="json")
    mixed = copy.deepcopy(clean)
    mixed["incident"]["root_cause"] += " 并发 요청"
    revision = session.revision
    session.backend.push(
        Completion(json.dumps(mixed, ensure_ascii=False)),
        Completion(json.dumps(mixed, ensure_ascii=False)),
    )
    blocked = await session.post("project", text=PROJECT)
    assert blocked.status_code == 503 and blocked.json()["error"]["code"] == "service_unavailable"
    assert session.revision == revision

    session.backend.push(
        Completion(json.dumps(mixed, ensure_ascii=False)),
        Completion(json.dumps(clean, ensure_ascii=False)),
    )
    reply = await session.post("project", text=PROJECT)
    assert reply.status_code == 200, reply.text
    assert len(session.backend.prompts) == 4
    # 재요청 문구는 칸 위치만 — 섞인 글자(모델 출력 조각)는 싣지 않는다
    assert "한자가 섞인 칸 incident.root_cause" in session.backend.prompts[-1]
    assert "并发" not in json.dumps(reply.json()["incident_draft"], ensure_ascii=False)


async def test_case_interview_drops_material_fields_it_does_not_use(session: Session) -> None:
    """#352 M5: ③ 출력의 쓰지 않는 칸(기능형 재료·템플릿·기준 답안)은 검증 전에 버린다 — 예전에는 재료 칸의 형식 오류(허용 설계
    1개)가 형식 재시도 뒤 그 턴을 503 으로 만들었다. 재료는 ⑧ 이 새로 만들고, 담당자는 그 칸을 고칠 수 없다."""
    import json

    await session.start()
    data = complete_output().model_dump(mode="json")
    data["incident"]["feature"] = {
        "hidden_requirement": "가상 숨은 요구",
        "accepted_designs": ["[설계] 하나뿐인 설계 — 조건: 가상"],
    }
    data["incident"]["templates"] = ["backend/java-spring-boot3-jpa"]
    data["incident"]["known_incident_cases"] = [{"case_id": "가상"}]
    session.backend.push(Completion(json.dumps(data, ensure_ascii=False)))
    reply = await session.post("project", text=PROJECT)
    assert reply.status_code == 200, reply.text
    assert reply.json()["stage"] == "trap_interview"
    assert len(session.backend.prompts) == 1  # 형식 재시도 없이 받았다
    draft = PublicIncident.model_validate(reply.json()["incident_draft"])
    assert draft.feature is None and draft.templates == []
    # 인터뷰 기록 칸은 서비스가 대화로 채운다 — 모델이 쓴 칸(case_id '가상')은 버렸다
    assert all(c.case_id != "가상" for c in draft.known_incident_cases)
    # 출력 스키마(프롬프트에 렌더되는 글)는 그대로 — 칸 정의를 지우지 않았다
    props = IncidentInterviewOutput.model_json_schema()["$defs"]["PublicIncident"]["properties"]
    assert {"feature", "templates", "known_incident_cases"} <= set(props)
