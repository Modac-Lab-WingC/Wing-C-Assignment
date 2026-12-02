"""인터뷰 품질 리뷰(#351) 순서 2 — 거짓 503 2종·⑥ 사례 칸 점검. 가상 데이터만, 가짜 LLM. (⑧ 프로젝트 되돌리기는 test_task)"""

from __future__ import annotations

from tests.interview.conftest import FACTS, JD_LINES, PROJECT, Session, case, complete_output


async def test_a_posting_line_is_not_evidence_for_the_case(session: Session) -> None:
    """M15: ③ 근거 원문에 공고 줄이 있고 ⑤ 에는 없어, 모델이 공고 '담당업무' 줄을 정답 조치 근거로 인용하면 ③ 은 통과하고 ⑤ 가 같은
    503 을 되풀이했다 — ③ 도 담당자 진술만 근거로 받아 그 칸을 다시 묻는다."""
    await session.start()
    quoted = {**{k: [v] for k, v in FACTS.items()}, "accepted_fixes": ["상태 기록 API 개발"]}
    assert "상태 기록 API 개발" in JD_LINES[1][1] and "상태 기록 API 개발" not in PROJECT
    session.push(complete_output(evidence=quoted))
    response = await session.post("project", text=PROJECT)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["stage"] == "incident_interview" and body["incident_draft"] is None
    assert "accepted_fixes" in body["incident_missing"]


async def test_numbers_the_model_saw_in_the_team_context_are_not_invented(
    session: Session,
) -> None:
    """M16: 프롬프트는 notes 에 '제공된 맥락'을 쓰라는데 숫자 대조 원문에는 ② 팀 맥락이 없었다 — 맥락 칸 이름의 '90일'만 옮겨도
    '근거 없는 수치' 503 이었다. 비고는 생성 입력이 아니라 숫자 대조에서 뺀다."""
    session.postings.posting_lines = list(JD_LINES)  # 팀 맥락 줄 없음 → ② 고정 질문
    await session.start()
    assert (
        await session.post("messages", text="입사 석 달 안에 중복 저장을 없앤다")
    ).status_code == 200
    assert (await session.post("messages", text="미정")).status_code == 200
    noted = case().model_copy(update={"notes": "입사 90일 안의 기대 성과와 맞는 사례"})
    session.push(complete_output(incident=noted))
    response = await session.post("project", text=PROJECT)
    assert response.status_code == 200, response.text
    assert response.json()["stage"] == "trap_interview"
    # 사례 칸(증상 등)에 지어낸 수치는 여전히 막는다 — 팀 맥락 칸 이름의 '90' 도 허용하지 않는다 (반박 검토 10)
    invented = case().model_copy(update={"symptom": f"{FACTS['symptom']} 하루 90건"})
    session.push(complete_output(incident=invented))
    refused = await session.post("project", text=PROJECT)
    assert refused.status_code == 503, refused.text


async def test_case_review_shows_content_checks(session: Session) -> None:
    """#351: ⑥ 사례 확인 화면에 사례 칸 점검을 싣는다 — 증상 속 원인 용어 (막지 않음)."""
    from task_spec.spec.material_rules import FLAG_INCIDENT_CHECK

    await session.start()
    leaky = case().model_copy(
        update={
            "hidden_terms": ["식별자 검증"],
            "symptom": f"{FACTS['symptom']} (식별자 검증 누락)",
        }
    )
    session.push(complete_output(incident=leaky))
    response = await session.post("project", text=PROJECT)
    assert response.status_code == 200, response.text
    checks = response.json()["incident_checks"]
    assert any(
        c.startswith(FLAG_INCIDENT_CHECK + "증상에 원인 용어") and "식별자 검증" in c
        for c in checks
    ), checks
    # 정답 조치 태그는 사례 프롬프트 새 판 전까지 실행 중 표시에서 끈다 — 모든 인터뷰 사례에 붙는다 (반박 검토 8)
    assert not any("태그 없음" in c for c in checks), checks


async def test_invented_numbers_in_notes_are_still_refused(session: Session) -> None:
    """두 번째 반박 검토 1: 비고(notes)도 재료 분석·함정 틀·⑤ 검증 LLM 입력으로 간다 — 지어낸 수는 막고, 팀 맥락 칸 이름의 '90' 만 받는다."""
    await session.start()
    invented = case().model_copy(update={"notes": "가상 하루 4800건 처리"})
    session.push(complete_output(incident=invented))
    refused = await session.post("project", text=PROJECT)
    assert refused.status_code == 503, refused.text
