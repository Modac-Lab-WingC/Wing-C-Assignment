"""인터뷰 보관 기간 (결정 4 [확정: 2026-11-19 사용자], #262) — 원문 임시 저장 최대 하루·제출하면 바로 삭제,
승인·폐기 없이 30일 방치되면 폐기로 보고 이름 대응표 삭제, 주인 없는 대응표 삭제. 가상 데이터만."""

from __future__ import annotations

from task_spec.nodes.pseudonymize.engine import RunMapping
from task_spec.schemas.interview_state import InterviewState
from tests.interview.conftest import FACTS, PROJECT, Session, complete_output

DRAFT = {"values": {"attempted_fix": "재시도 금지라고 적다 만 원문"}}


async def save_drafts(session: Session, steps: dict, draft_revision: int):
    return await session.client.patch(
        f"/interviews/{session.interview_id}/drafts",
        json={"draft_revision": draft_revision, "steps": steps},
    )


async def test_drafts_expire_after_a_day_and_conflicts_are_detected(session: Session) -> None:
    await session.start()
    saved = await save_drafts(session, {"4": DRAFT}, 0)
    assert saved.status_code == 200 and saved.json() == {
        "ui_drafts": {"4": {**DRAFT, "applied": {}}},
        "draft_revision": 1,
    }
    stale = await save_drafts(session, {"4": DRAFT}, 0)
    assert stale.status_code == 409
    session.clock.advance(hours=23)
    assert (await session.client.get(f"/interviews/{session.interview_id}")).json()["ui_drafts"]
    session.clock.advance(hours=2)
    # 하루가 지나면 보이지 않고, 정리하면 지워진다
    assert (await session.client.get(f"/interviews/{session.interview_id}")).json()[
        "ui_drafts"
    ] == {}
    result = await session.service.sweep()
    assert result["drafts"] == 1
    assert session.store.rows[session.interview_id].ui_drafts == {}


async def test_submitting_a_step_clears_only_that_steps_draft(session: Session) -> None:
    await session.start()
    await save_drafts(session, {"3": {"values": {"message": "쓰다 만 답"}}, "4": DRAFT}, 0)
    session.push(complete_output())
    response = await session.post("project", text=PROJECT)
    assert response.status_code == 200, response.text
    drafts = response.json()["ui_drafts"]
    assert (
        "3" not in drafts and "4" in drafts
    )  # 사례 대화(3)를 제출 — 처음 시도한 대응(4) 임시 저장은 남음
    trapped = await session.post(
        "trap",
        attempted_fix=FACTS["naive_fix"],
        observed_result="복구가 막힘",
        why_failed=FACTS["why_naive_fails"],
    )
    assert trapped.status_code == 200 and trapped.json()["ui_drafts"] == {}


async def test_stale_interview_is_discarded_and_its_mapping_deleted(session: Session) -> None:
    await session.start()
    assert session.mapping_path().is_file()
    session.clock.advance(days=29)
    assert (await session.service.sweep())["stale"] == 0
    session.clock.advance(days=2)
    result = await session.service.sweep()
    assert result["stale"] == 1
    row = session.store.rows[session.interview_id]
    assert row.state.stage == "discarded" and row.state.discard_reason == "stale"
    assert not session.mapping_path().parent.exists()
    assert (await session.post("messages", text="다시")).status_code == 409


async def test_business_activity_keeps_the_mapping_but_drafts_do_not(session: Session) -> None:
    await session.start()
    session.clock.advance(days=20)
    assert (await session.post("project", text="")).status_code == 200  # 업무 저장 = 활동
    session.clock.advance(days=20)
    assert (await session.service.sweep())["stale"] == 0
    assert session.mapping_path().is_file()
    # 임시 저장만 계속 보내면 활동으로 세지 않는다 — 열어 둔 화면이 대응표를 무기한 살리지 않게 (M4)
    draft_revision = session.store.rows[session.interview_id].draft_revision
    for _ in range(3):
        session.clock.advance(days=8)
        saved = await save_drafts(session, {"4": DRAFT}, draft_revision)
        draft_revision = saved.json()["draft_revision"]
    assert (await session.service.sweep())["stale"] == 1
    assert not session.mapping_path().parent.exists()


async def test_orphan_mapping_is_deleted(session: Session) -> None:
    await session.start()
    orphan = "int-" + "f" * 32
    session.service.pseudo.save(orphan, RunMapping())
    assert (session.data_dir / "interviews" / orphan).exists()
    result = await session.service.sweep()
    assert result["orphan_mappings"] == 1
    assert not (session.data_dir / "interviews" / orphan).exists()
    assert session.mapping_path().is_file()  # 살아 있는 인터뷰의 대응표는 그대로


async def test_one_unreadable_row_does_not_stop_the_sweep(session: Session, monkeypatch) -> None:
    """#351 H8: 검증을 어긴 상태가 저장돼 읽을 수 없는 행 하나가 정리 작업 전체를 멈췄다 — 행마다 예외를 받고 나머지는 정리한다.
    읽을 수 없는(다시 읽기 검증 실패) 방치 행은 닫을 수 없지만 30일 보관 결정대로 대응표는 지운다 (반박 검토 6)."""
    await session.start()
    bad = "int-" + "e" * 32
    session.service.pseudo.save(bad, RunMapping())
    real_stale, real_get = session.store.stale, session.store.get

    async def stale(cutoff):  # type: ignore[no-untyped-def]
        return [bad, *(await real_stale(cutoff))]

    async def get(interview_id: str):  # type: ignore[no-untyped-def]
        if interview_id == bad:
            InterviewState.model_validate(
                {}
            )  # Pg 저장소의 다시 읽기 검증 실패와 같은 ValidationError
        return await real_get(interview_id)

    monkeypatch.setattr(session.store, "stale", stale)
    monkeypatch.setattr(session.store, "get", get)
    session.clock.advance(days=31)
    result = await session.service.sweep()
    assert result["stale"] == 1 and result["failed"] == 1
    assert session.store.rows[session.interview_id].state.discard_reason == "stale"
    # 읽을 수 없는 방치 행도 30일 보관 결정대로 대응표는 지운다 (반박 검토 6) — 대응표 고리에서는 이미 없다
    assert not (session.data_dir / "interviews" / bad).exists()
    # 다음 정리에서는 같은 행을 다시 실패로 세지 않는다 — 대응표가 이미 없으면 지난 정리가 알린 행 (브랜치 리뷰 6)
    again = await session.service.sweep()
    assert again["failed"] == 0


async def test_the_sweep_stops_when_the_store_is_down(session: Session, monkeypatch) -> None:
    """#351 반박 검토 6: 저장소가 끊기면 행마다 연결을 기다리지 않고 이번 정리를 멈춘다 (다음 주기에 다시)."""
    from psycopg import OperationalError

    await session.start()
    calls = 0

    async def get(interview_id: str):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        raise OperationalError("가상 연결 끊김")

    async def stale(cutoff):  # type: ignore[no-untyped-def]
        return ["int-" + "1" * 32, "int-" + "2" * 32, "int-" + "3" * 32]

    monkeypatch.setattr(session.store, "stale", stale)
    monkeypatch.setattr(session.store, "get", get)
    result = await session.service.sweep()
    assert calls == 1 and result["failed"] == 1 and result["stale"] == 0
    assert session.mapping_path().is_file()  # 끊김으로는 대응표를 지우지 않는다


async def test_store_refuses_a_state_that_would_not_read_back(session: Session) -> None:
    """#351 H8: 저장 전에 다시 읽을 때와 같은 검증 — 커밋 뒤가 아니라 저장 호출에서 멈추고 행은 그대로 둔다 (메모리 저장소도 Pg 와 같게)."""
    import pytest

    from task_spec.interview.store import StateNotStorable
    from task_spec.spec.incidents import load_incidents
    from tests.interview.conftest import REPO

    await session.start()
    row = session.store.rows[session.interview_id]
    public = load_incidents(REPO / "incidents" / "public_v1")["sw.backend"]
    assert public.feature is not None
    broken = public.model_copy(
        update={"feature": public.feature.model_copy(update={"stage2_cause_terms": []})}
    )
    state = row.state.model_copy(update={"incident_draft": broken})
    with pytest.raises(StateNotStorable):  # 모델 오류(ValueError)와 구별되는 코드 결함
        await session.store.save(session.interview_id, row.revision, state)
    assert session.store.rows[session.interview_id].revision == row.revision


async def test_a_row_that_fails_for_another_reason_keeps_its_mapping(
    session: Session, monkeypatch
) -> None:
    """두 번째 반박 검토 2: 대응표는 다시 읽기 검증 실패(닫을 수 없는 방치 행)일 때만 지운다 — 닫기 도중의 다른 오류는 두고 넘어간다."""
    await session.start()
    session.clock.advance(days=31)

    async def broken_close(row, reason):  # type: ignore[no-untyped-def]
        raise ValueError("가상 — 닫기 실패")

    monkeypatch.setattr(session.service, "_close", broken_close)
    result = await session.service.sweep()
    assert result["failed"] == 1 and result["stale"] == 0
    assert session.mapping_path().is_file()
