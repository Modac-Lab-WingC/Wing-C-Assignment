"""데이터 과제 재료 인터페이스 (결정 6) — 골격·결정적 검사·다시 받기. 가짜 LLM, 가상 데이터만 (공개 재료를 빌린 회사 재료)."""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

import pytest

from task_spec.interview.interface import (
    COMMAND_PATH,
    FLAG_INTERFACE,
    FLAG_INTERFACE_FAILED,
    FLAG_INTERFACE_SPEC,
    INTERFACE_PROMPT,
    build_interface,
    draft_interface,
    interface_problems,
    public_examples,
    wanted,
)
from task_spec.llm import Completion, FakeBackend, LLMClient, TransientLLMError
from task_spec.nodes.pseudonymize import mint_pseudonymized
from task_spec.prompting import PromptRegistry
from task_spec.schemas import (
    Artifact,
    InterviewInterfaceOutput,
    LinkedAcceptance,
    Requirement,
    TargetCompetency,
    TaskItem,
    TechEnv,
    TrapFrame,
)
from task_spec.schemas.trap_frame import ForbiddenStorage
from task_spec.spec.incidents import load_incidents
from task_spec.spec.interface_terms import FLAG_SPEC_INTERFACE
from task_spec.starter.templates import load_template

REPO = Path(__file__).resolve().parents[2]
CATALOG = load_incidents(REPO / "incidents" / "public_v1")
POOL = [*CATALOG.values(), *(i for v in CATALOG.alternates.values() for i in v)]
PUBLIC = next(i for i in POOL if i.incident_id == "pub:data.eng:batch-rerun-late-partial")
CO = PUBLIC.model_copy(update={"incident_id": "co:data.eng:aaaaaaaaaaaa"})
DATA = load_template("data/python-duckdb")
JAVA = load_template("backend/java-spring-boot3-jpa")
GOOD: dict[str, Any] = {
    "command_summary": "매장별 일간 매출을 요약하는 배치",
    "files": [
        {
            "role": "input",
            "path": "{raw}/{date}/*.jsonl",
            "format": "jsonl",
            "entity": "SaleEvent",
            "summary": "원시 판매 이벤트 — 날짜 폴더마다 jsonl 파일",
            "content": "jsonl, 한 줄에 SaleEvent 하나",
        },
        {
            "role": "output",
            "path": "{out}/daily_sales/date=YYYY-MM-DD/*.parquet",
            "format": "parquet",
            "entity": "DailySales",
            "summary": "일별 매장 매출 요약 — parquet 파일",
            "content": "parquet, 한 행에 DailySales 하나",
        },
    ],
    "entities": [
        {
            "name": "SaleEvent",
            "fields": [
                {"name": "store_id", "type": "string"},
                {"name": "amount", "type": "integer"},
                {"name": "sold_at", "type": "datetime"},
            ],
        },
        {
            "name": "DailySales",
            "fields": [
                {"name": "store_id", "type": "string"},
                {"name": "total_amount", "type": "integer"},
            ],
        },
    ],
}


def _task(*requirements: str, artifact: str = "가상 판매 기록") -> TaskItem:
    return TaskItem(
        task_id="c1",
        track="common",
        task_kind="feature",
        target_competencies=[TargetCompetency(competency_id="comp:data", label="가상 역량")],
        tech_env=TechEnv(languages=["Python"], basis="직군 기본 코딩 템플릿"),
        difficulty_target="medium",
        time_limit_min=60,
        title="가상 매장 매출 요약",
        scenario="가상 매장의 하루 매출을 요약한다",
        requirements=[Requirement(req_id=f"r{i}", text=t) for i, t in enumerate(requirements, 1)],
        acceptance_public=[LinkedAcceptance(ac_id="p1", text="실행하면 요약 파일이 생긴다")],
        artifacts=[Artifact(artifact_id="a1", title="판매 기록", content=artifact, role="key")],
    )


TASK = _task("매장(store_id)별 total_amount 를 parquet 로 기록한다")


def _out(**over: Any) -> InterviewInterfaceOutput:
    return InterviewInterfaceOutput.model_validate(GOOD | over)


def _same(text: str) -> str:
    return text


def test_command_skeleton_matches_the_template_entry_point() -> None:
    """골격은 템플릿 run.py 의 argparse 와 같아야 한다 — 템플릿 판이 바뀌면 여기서 깨진다."""
    run = (DATA.root / "project" / COMMAND_PATH).read_text("utf-8")
    assert set(re.findall(r'add_argument\("--(\w+)"', run)) == {"date", "raw", "out"}
    iface = build_interface(_out(), CO.incident_id, _same)
    assert [o.name for o in iface.commands[0].options] == ["date", "raw", "out"]
    assert iface.commands[0].path == COMMAND_PATH
    assert [f.fixture_id for f in iface.files] == ["f1", "f2"]
    assert [m.entity_id for m in iface.entities] == ["m1", "m2"]


def test_only_company_data_materials_get_an_interface() -> None:
    assert wanted(DATA, CO)
    assert not wanted(DATA, PUBLIC)  # 공개 재료는 레포 인터페이스 파일
    assert not wanted(JAVA, CO.model_copy(update={"sub": "sw.backend"}))
    assert not wanted(DATA, CO.model_copy(update={"feature": None}))


def test_problems_catch_layout_names_leaks_and_frame_entities() -> None:
    assert interface_problems(build_interface(_out(), CO.incident_id, _same), CO) == []
    bad = json.loads(json.dumps(GOOD))
    bad["files"][0]["path"] = "{raw}/*.jsonl"  # 날짜 폴더 없음
    bad["files"][1]["path"] = "results/*.parquet"  # 출력 폴더 밖
    bad["entities"][1]["fields"][0]["name"] = "StoreId"
    bad["command_summary"] = "멱등하게 다시 돌려도 되는 배치"  # 재료 금지어
    text = " ".join(interface_problems(build_interface(_out(**bad), CO.incident_id, _same), CO))
    assert "{raw}/{date}/" in text and "{out}/" in text and "snake_case" in text
    assert "쓰면 안 되는 말 — 멱등" in text
    # 파일 위치도 공개 계약 글이다 — 금지어가 위치로 새지 않게 (반박 검토 M3)
    moved = json.loads(json.dumps(GOOD))
    moved["files"][1]["path"] = "{out}/dedup_sales/date=YYYY-MM-DD/*.parquet"
    assert any(
        "쓰면 안 되는 말 — dedup" in p
        for p in interface_problems(build_interface(_out(**moved), CO.incident_id, _same), CO)
    )
    # 금지 저장 엔티티는 계약 검사 4 와 같은 규칙 — 단·복수를 같게 (반박 검토 L1)
    frame = TrapFrame.model_validate(
        {
            "kind": "design",
            "hidden_requirement": "가상 숨은 요구",
            "reason": "rerun_not_idempotent",
            "forbidden_storage": [ForbiddenStorage(entity="DailySale", why="가상").model_dump()],
        }
    )
    assert any(
        "두지 않을 엔티티 — DailySales" in p
        for p in interface_problems(build_interface(_out(), CO.incident_id, _same), CO, frame)
    )


def _prompts(tmp_path: Path) -> PromptRegistry:
    root = tmp_path / "prompts"
    shutil.copytree(
        REPO / "prompts" / INTERFACE_PROMPT, root / INTERFACE_PROMPT, dirs_exist_ok=True
    )
    (root / INTERFACE_PROMPT / "CURRENT").write_text("v1\n")
    return PromptRegistry(root)


async def _no_sleep(_: float) -> None:
    return None


def _reject_contacts(text: str) -> str:
    """서비스의 clean(가명화 검사)처럼 — 연락처 모양이면 화면에 보여도 되는 고정 문구로 거절."""
    if "@" in text:
        raise ValueError("생성한 글에 연락처·링크 같은 개인정보 형식이 있습니다")
    return text


async def _draft(
    tmp_path: Path,
    *outputs: dict[str, Any] | Exception,
    task: TaskItem = TASK,
    clean: Any = _same,
) -> Any:
    fake = FakeBackend()
    for o in outputs:
        fake.push(o if isinstance(o, Exception) else Completion(json.dumps(o, ensure_ascii=False)))
    res = await draft_interface(
        CO,
        material=mint_pseudonymized("가상 재료 블록"),
        spec=mint_pseudonymized("가상 명세 글"),
        task=task,
        template=DATA,
        examples=public_examples(CATALOG.interfaces),
        llm=LLMClient({"opencode": fake}, sleep=_no_sleep),
        prompts=_prompts(tmp_path),
        ontology_version="onto-test",
        clean=clean,
    )
    return res, fake


async def test_a_bad_first_answer_is_asked_again_with_its_problems(tmp_path: Path) -> None:
    bad = json.loads(json.dumps(GOOD))
    bad["files"][0]["path"] = "{raw}/*.jsonl"
    res, fake = await _draft(tmp_path, bad, GOOD)
    assert len(fake.calls) == 2 and res.interface is not None
    assert res.interface.incident_id == CO.incident_id
    assert (
        res.flags
        and res.flags[0].startswith(FLAG_INTERFACE)
        and "{raw}/{date}/*.jsonl" in res.flags[0]
    )
    # 예시로 보인 공개 재료 인터페이스 id 를 provenance 에 (불변식 8)
    assert set(res.provenance[0].fewshot_ids) >= set(CATALOG.interfaces)


async def test_two_bad_answers_leave_no_interface_and_a_flag(tmp_path: Path) -> None:
    bad = json.loads(json.dumps(GOOD))
    bad["files"][1]["path"] = "results/*.parquet"
    res, fake = await _draft(tmp_path, bad, bad)
    assert len(fake.calls) == 2 and res.interface is None
    assert res.flags == [FLAG_INTERFACE_FAILED]


def test_repo_interface_files_stay_public_only(tmp_path: Path) -> None:
    """레포 인터페이스 파일은 공개 사례만 — 회사 사례(co:) 인터페이스는 common_task.interface 에만 (스키마는 co: 도 받는다)."""
    from task_spec.spec.incidents import load_interfaces

    folder = tmp_path / "interfaces"
    folder.mkdir()
    iface = build_interface(_out(), CO.incident_id, _same)
    (folder / "co.yaml").write_text(json.dumps(iface.model_dump(mode="json"), ensure_ascii=False))
    with pytest.raises(ValueError, match="공개 사례가 아님"):
        load_interfaces(tmp_path)


async def test_names_the_spec_uses_are_asked_for_then_kept_with_a_flag(tmp_path: Path) -> None:
    """명세가 먼저 승인 대상으로 만들어진다 — 공개 요구의 칸 이름·형식이 인터페이스에 없으면 다시 받고, 그것만 남으면 버리지 않고
    덜 어긋난 답을 표시와 함께 쓴다 (인터페이스가 없으면 계약이 명령·입출력을 통째로 지어낸다)."""
    task = _task("매장별 store_id·sale_count 를 csv 로 기록한다")
    res, fake = await _draft(tmp_path, GOOD, GOOD, task=task)
    assert len(fake.calls) == 2 and res.interface is not None
    (flag,) = [f for f in res.flags if f.startswith(FLAG_INTERFACE_SPEC)]
    assert "r1 CSV·sale_count" in flag
    fixed = json.loads(json.dumps(GOOD))
    fixed["entities"][1]["fields"].append({"name": "sale_count", "type": "integer"})
    fixed["files"][1]["format"] = "csv"
    fixed["files"][1]["path"] = "{out}/daily_sales/date=YYYY-MM-DD/*.csv"
    fixed["files"][1]["summary"] = "일별 매장 매출 요약 — csv 파일"
    fixed["files"][1]["content"] = "csv, 한 행에 DailySales 하나"
    res, fake = await _draft(tmp_path, GOOD, fixed, task=task)
    assert res.interface is not None and res.interface.files[1].format == "csv"
    assert not any(f.startswith(FLAG_INTERFACE_SPEC) for f in res.flags)


async def test_a_spec_mismatch_does_not_outweigh_a_broken_layout(tmp_path: Path) -> None:
    """앞 답이 명세 이름만 어긋났고 다음 답이 배치를 어기면 앞 답을 쓴다 — 결정적 검사에 걸린 답은 쓰지 않는다."""
    task = _task("매장별 sale_count 를 기록한다")
    broken = json.loads(json.dumps(GOOD))
    broken["files"][0]["path"] = "{raw}/*.jsonl"
    res, _ = await _draft(tmp_path, GOOD, broken, task=task)
    assert res.interface is not None and res.interface.files[0].path == "{raw}/{date}/*.jsonl"
    assert any(f.startswith(FLAG_INTERFACE_SPEC) for f in res.flags)


async def test_sample_records_in_the_spec_are_compared_for_the_reviewer(tmp_path: Path) -> None:
    """1단계 자료의 원시 데이터 예시 줄 키가 인터페이스와 다르면 공개 재료와 같은 확인 표시 (다시 받지 않는다)."""
    task = _task(artifact='{"store_id": "S1", "amt": 3000}')
    res, fake = await _draft(tmp_path, GOOD, task=task)
    assert len(fake.calls) == 1 and res.interface is not None
    assert any(f.startswith(FLAG_SPEC_INTERFACE) and "amt" in f for f in res.flags)


async def test_a_rejected_second_answer_keeps_the_first_usable_one(tmp_path: Path) -> None:
    """가명화 검사(clean)가 거절한 답도 다시 받는 사유일 뿐 — 앞 답(명세 이름만 어긋남)과 두 호출의 provenance 를 버리지 않는다
    (반박 검토 H2: 예외로 빠져나가 서비스가 실패 표시로 바꿨다)."""
    task = _task("매장별 sale_count 를 기록한다")
    leaky = json.loads(json.dumps(GOOD))
    leaky["command_summary"] = "ops@example.com 으로 알리는 매출 요약 배치"
    res, fake = await _draft(tmp_path, GOOD, leaky, task=task, clean=_reject_contacts)
    assert len(fake.calls) == 2 and res.interface is not None and len(res.provenance) == 2
    assert res.interface.commands[0].summary == GOOD["command_summary"]
    assert any(f.startswith(FLAG_INTERFACE_SPEC) for f in res.flags)
    # 첫 답이 거절되면 그 사유를 다음 입력에 싣고 다시 받는다
    res, fake = await _draft(tmp_path, leaky, GOOD, clean=_reject_contacts)
    assert len(fake.calls) == 2 and res.interface is not None


async def test_an_llm_error_on_the_second_call_keeps_the_first_answer(tmp_path: Path) -> None:
    task = _task("매장별 sale_count 를 기록한다")
    gone = [TransientLLMError("InternalServerError")] * 4  # 래퍼의 재시도까지 다 실패
    res, _ = await _draft(tmp_path, GOOD, *gone, task=task)
    assert res.interface is not None and len(res.provenance) == 1
    res, _ = await _draft(tmp_path, *gone)
    assert res.interface is None and res.flags == [FLAG_INTERFACE_FAILED] and res.provenance == []


class _Recording(FakeBackend):
    """받은 입력까지 남기는 가짜 LLM — 다시 받을 때 무엇을 실었는지 본다 (가상 데이터)."""

    def __init__(self) -> None:
        super().__init__()
        self.inputs: list[str] = []

    async def complete(self, model: str, messages: Any, params: Any, **kw: Any) -> Completion:
        self.inputs.append("\n".join(m.content for m in messages))
        return await super().complete(model, messages, params, **kw)


async def _recorded(tmp_path: Path, *outputs: dict[str, Any] | Exception, clean: Any) -> Any:
    fake = _Recording()
    for o in outputs:
        fake.push(o if isinstance(o, Exception) else Completion(json.dumps(o, ensure_ascii=False)))
    res = await draft_interface(
        CO,
        material=mint_pseudonymized("가상 재료 블록"),
        spec=mint_pseudonymized("가상 명세 글"),
        task=TASK,
        template=DATA,
        examples=public_examples(CATALOG.interfaces),
        llm=LLMClient({"opencode": fake}, sleep=_no_sleep),
        prompts=_prompts(tmp_path),
        ontology_version="onto-test",
        clean=clean,
    )
    return res, fake


async def test_any_call_failure_keeps_the_first_answer(tmp_path: Path) -> None:
    """반박 검토 2차 1: 4xx(잘못된 요청·문맥 초과)처럼 래퍼가 다시 시도하지 않는 오류도 선택 단계를 끝낼 뿐 — 앞 답·provenance 를 남긴다."""
    task = _task("매장별 sale_count 를 기록한다")
    res, _ = await _draft(tmp_path, GOOD, RuntimeError("BadRequestError"), task=task)
    assert res.interface is not None and len(res.provenance) == 1


async def test_new_hanja_in_the_answer_is_asked_again(tmp_path: Path) -> None:
    """반박 검토 2차 2: 생성 글의 한자는 막는다 (11-30 결정, llm/hanja.call_korean) — 공개 글이 그대로 계약에 고정되기 때문."""
    hanja = json.loads(json.dumps(GOOD))
    hanja["command_summary"] = "매장별 日간 매출 요약 배치"
    res, fake = await _draft(tmp_path, hanja, GOOD)
    assert len(fake.calls) == 2 and res.interface is not None
    assert res.interface.commands[0].summary == GOOD["command_summary"]


def test_paths_stay_under_their_roots_and_do_not_collide() -> None:
    """반박 검토 2차 3: 위치도 공개 계약 글 — 위로 가기·다른 자리표시자·링크 꼴·겹친 위치를 막는다."""
    for out_path in ("{out}/../x.parquet", "{out}/a//b.parquet", "{out}/https:/x/a.parquet"):
        bad = json.loads(json.dumps(GOOD))
        bad["files"][1]["path"] = out_path
        text = " ".join(interface_problems(build_interface(_out(**bad), CO.incident_id, _same), CO))
        assert "출력 파일 f2 위치는 {out}/ 아래" in text, out_path
    bad = json.loads(json.dumps(GOOD))
    bad["files"][0]["path"] = "{raw}/{date}/../{out}/a.jsonl"
    text = " ".join(interface_problems(build_interface(_out(**bad), CO.incident_id, _same), CO))
    assert "입력 파일 f1 위치는 {raw}/{date}/ 아래" in text
    two = json.loads(json.dumps(GOOD))
    two["files"].append({**two["files"][1], "path": two["files"][1]["path"]})
    text = " ".join(interface_problems(build_interface(_out(**two), CO.incident_id, _same), CO))
    assert "파일 위치가 겹침" in text


async def test_the_retry_note_carries_no_unchecked_answer_text(tmp_path: Path) -> None:
    """반박 검토 2차 4: 검증 오류 문구는 LLM 답의 조각을 담는다 — 다음 입력 전에 다른 LLM 글처럼 검사하고, 걸리면 고정 문구만."""
    bad = json.loads(json.dumps(GOOD))
    bad["files"][0]["entity"] = (
        "ops@example.com"  # 행 엔티티가 entities 에 없음 — 오류 문구가 이 값을 되풀이한다
    )
    res, fake = await _recorded(tmp_path, bad, GOOD, clean=_reject_contacts)
    assert res.interface is not None and len(fake.inputs) == 2
    assert "ops@example.com" not in fake.inputs[1] and "내용은 싣지 않음" in fake.inputs[1]


def test_seed_block_sends_only_the_fields_the_registration_rule_checks() -> None:
    """반박 검토 2차 6: 공유 회사 재료의 인터페이스 입력(seed_block)은 등록 규칙이 LLM 입력으로 본 칸(LLM_FIELDS)에서만 —
    재료 분석의 material_block(shared=True) 고정 테스트와 같은 몫. 칸을 더하면 여기서 깨진다."""
    from task_spec.spec.company_incidents import OTHER_FIELDS
    from task_spec.spec.feature import seed_block

    marked = CO.model_copy(
        update={
            "title": "표지TITLE",
            "notes": "표지NOTES",
            "tech": ["표지TECH"],
            "avoid_terms": ["표지AVOID"],
            "hidden_terms": ["표지HIDDEN"],
            "source_literals": ["표지SOURCE"],
        }
    )
    block = seed_block(marked)
    assert set(OTHER_FIELDS) == {
        "title",
        "notes",
        "tech",
        "avoid_terms",
        "hidden_terms",
        "source_literals",
    }
    assert "표지" not in block


def test_paths_reject_dot_segments_and_shared_folders() -> None:
    """반박 검토 3차 2: '.' 마디(출력 폴더 자체)·같은 폴더의 두 파일(템플릿은 폴더의 파일을 한꺼번에 읽는다)·파일을 폴더로 쓰는 위치."""
    for out_path in ("{out}/.", "{out}/a/./b.parquet", "{out}/a.parquet\n"):
        bad = json.loads(json.dumps(GOOD))
        bad["files"][1]["path"] = out_path
        iface = build_interface(_out(**bad), CO.incident_id, _same).model_copy()
        iface.files[1] = iface.files[1].model_copy(
            update={"path": out_path}
        )  # strip 을 건너뛴 경로도
        assert any("출력 파일 f2 위치" in p for p in interface_problems(iface, CO)), out_path
    for first, second in (
        ("{out}/a/*.parquet", "{out}/a/x.parquet"),
        ("{out}/a", "{out}/a/b.parquet"),
    ):
        two = json.loads(json.dumps(GOOD))
        two["files"][1]["path"] = first
        two["files"].append({**two["files"][1], "path": second})
        text = " ".join(interface_problems(build_interface(_out(**two), CO.incident_id, _same), CO))
        assert "파일 위치가 겹침 (1쌍)" in text, (first, second)
    apart = json.loads(json.dumps(GOOD))
    apart["files"].append({**apart["files"][1], "path": "{out}/weekly_sales/*.parquet"})
    assert interface_problems(build_interface(_out(**apart), CO.incident_id, _same), CO) == []


async def test_a_failed_call_still_records_what_it_spent(tmp_path: Path) -> None:
    """반박 검토 3차 4: 한자가 두 번 섞여 실패한 호출도 쓴 토큰·비용을 provenance 로 남긴다 (llm-client 규칙)."""
    task = _task("매장별 sale_count 를 기록한다")
    hanja = json.loads(json.dumps(GOOD))
    hanja["command_summary"] = "매장별 日간 매출 요약 배치"
    res, fake = await _draft(tmp_path, GOOD, hanja, hanja, task=task)
    assert len(fake.calls) == 3 and res.interface is not None
    assert len(res.provenance) == 2 and all(
        set(CATALOG.interfaces) <= set(p.fewshot_ids) for p in res.provenance
    )
