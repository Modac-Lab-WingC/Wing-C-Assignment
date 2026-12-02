"""재료 프롬프트 v3 경로 (#351 순서 3 — 묶음 C 갈래 B). 가상 데이터·가짜 LLM 만 (불변식 1).

- 조절값 역할 (harness_roles) — 템플릿 매니페스트에서 결정적으로 (Java v6 기대값을 고정)
- v3 예시 — 같은 템플릿 공개 재료 가운데 이번 사례와 주제가 먼 것만, 칸을 늘리고 설계를 출력 꼴로 나눠 보인다
- 변환 — LLM 초안(FeatureSeedDraftV3) → 저장 모델(FeatureSeed), 설계는 README 꼴 한 줄
- 판 고르기 — 출력 모델이 v3 초안이면 v3 입력·변환, 아니면 v1·v2 그대로 (CURRENT 되돌림)
- 조절값 메모·근거 규칙 정리 — 메모 키 ⊆ harness, 알려진 단위·이름표 밖의 규칙은 뺀다
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import task_spec.interview.task as task_module
from task_spec.interview.errors import OutputRejected
from task_spec.interview.task import (
    FLAG_SEED_FIT,
    clear_public_catalog,
    coding_template,
    design_line,
    design_parts,
    fit_seed_to_template,
    prepare_coding_incident,
    public_catalog,
    seed_example_incidents_v3,
    seed_examples,
    seed_examples_v3,
    seed_from_draft,
)
from task_spec.llm import LLMClient
from task_spec.llm.backend import Completion
from task_spec.nodes.pseudonymize import mint_pseudonymized
from task_spec.prompting.schema_text import compact_schema
from task_spec.schemas import (
    DesignDraft,
    FeatureSeed,
    FeatureSeedDraftV3,
    HarnessRule,
    InterviewFeatureSeedInputV3,
    PublicIncident,
)
from task_spec.schemas.interview_case import KnownIncidentCase
from task_spec.spec.feature import _design
from task_spec.spec.incidents import IncidentCatalog, load_incidents
from task_spec.starter import contract
from task_spec.starter.material_fit import (
    FLAG_MATERIAL_FIT,
    RULE_COUNT_UNITS,
    RULE_LABELS,
    RULE_TIME_UNITS,
    harness_roles,
    param_roles,
    unknown_rule_terms,
)
from task_spec.starter.templates import load_template
from task_spec.starter.traps import design_trap
from tests.interview.conftest import REPO, CapturingBackend, prompts_with_current

CATALOG = load_incidents(REPO / "incidents" / "public_v1")
JAVA = "backend/java-spring-boot3-jpa"
LOST_UPDATE = "pub:sw.backend:read-modify-write-lost-update"
LIST_QUERY = "pub:sw.backend:list-query-per-row"
RETRY = "pub:sw.backend:retry-double-processing"
BATCH = "pub:data.eng:batch-rerun-late-partial"

# 가상 사례 블록 (가명화 모듈이 만든 글 자리) — 갱신 손실 주제. '행 잠금' 은 공개 재료 read-modify-write-lost-update 의 금지어다
JAVA_CASE = (
    "원리(유지할 심층 구조): 확인과 차감을 따로 하면 먼저 들어온 차감이 사라진다\n"
    "겉 증상: 가상 이벤트 시간에 남은 수량이 판매 건수보다 많게 남았다\n"
    "실제 원인: 두 요청이 같은 수량을 읽고 각자 줄인 값을 저장했다\n"
    "흔한 처방(함정 후보): 차감 전에 남은 수량을 다시 읽는다\n"
    "정답으로 인정할 조치: 행 잠금을 걸고 차감한다\n"
    "[성공 기준] 같은 순간 몰린 차감도 남은 수량이 맞아야 한다"
)
# 가상 데이터 사례 — 재실행·늦은 데이터 (공개 재료 batch-rerun-late-partial 과 같은 주제: '다시 계산'·'덮어쓰' 가 그 재료의 금지어)
DATA_SAME = (
    "겉 증상: 가상 정산 배치를 다시 돌리면 같은 결제가 두 번 집계됐다\n"
    "실제 원인: 늦게 들어온 결제를 날짜별로 다시 계산하지 않고 덮어쓰기만 했다"
)
DATA_FAR = (
    "겉 증상: 가상 환율 표에 그날 값이 없는 주문이 일별 매출 합계에서 빠졌다\n"
    "실제 원인: 주문 날짜와 고시 날짜를 같은 날로만 맞췄다"
)
# 가상 프런트 사례 — 늦게 온 응답 ('늦게 도착'·'이전 응답' 이 공개 재료 stale-search-response 의 금지어)
REACT_CASE = "겉 증상: 검색어를 빠르게 바꾸면 늦게 도착한 이전 응답이 최신 목록을 덮었다"


def java() -> Any:
    return load_template(JAVA, 6)


def known_incident() -> PublicIncident:
    """확인된 사례 + 기준 답안 (재료 생성 전제). 사례 칸은 공개 기본 사례를 빌린다 — 재료 생성 입력은 interview 글이다."""
    return CATALOG["sw.backend"].model_copy(
        update={
            "incident_id": "co:sw.backend:0123456789ab",
            "known_incident_cases": [
                KnownIncidentCase(
                    case_id="00000000-0000-4000-8000-000000000001",
                    interview_text="가상 인터뷰 대화",
                    answer_text="[성공 기준] 같은 순간 몰린 차감도 남은 수량이 맞아야 한다",
                    is_trap=False,
                )
            ],
        }
    )


def draft_output(**updates: Any) -> dict[str, Any]:
    """재료 v3 출력 (가상 쿠폰 재고 — 갱신 손실)."""
    data: dict[str, Any] = {
        "business_need": "가상 쿠폰 재고를 차감하는 API — 이벤트 운영자가 수량을 정해 연다",
        "naive_impl": "남은 수량을 읽어 확인한 뒤 줄인 값을 저장한다",
        "hidden_requirement": "같은 쿠폰에 차감이 한꺼번에 와도 남은 수량이 맞아야 한다",
        "trigger": "이벤트 시작 직후 수십 건이 같은 순간 몰린다 — 지난 이벤트 요청 기록에서만 보인다",
        "why_naive_breaks": "두 요청이 같은 값을 읽고 각자 써서 먼저 쓴 차감이 사라진다",
        "discoverable_by": ["지난 이벤트 요청 기록 발췌 (대상·시각, 수십 줄)", "이벤트 운영 계획"],
        "accepted_designs": [
            {
                "summary": "조건부 원자 갱신 한 문장 — 바뀐 행 수로 거절",
                "condition": "조건: 0 이면 거절 응답",
                "trap": "읽어서 확인한 뒤 따로 갱신 / 동시 요청",
            },
            {"summary": "행을 잠그고 고친다", "condition": "모든 차감 경로가 같은 잠금"},
        ],
        "stage2_symptom": "남은 수량이 판매 건수보다 많다",
        "stage2_evidence": ["같은 대상의 차감 SQL 기록", "대상별 성공 응답 집계"],
        "stage2_cause_terms": ["먼저 쓴 차감이 덮임", "같은 값을 읽음"],
        "leak_terms": [
            "갱신 손실",
            "lost update",
            "경쟁 조건",
            "race condition",
            "행 잠금",
            "FOR UPDATE",
            "원자적",
            "덮어씀",
        ],
        "trigger_terms": ["같은 순간", "동시에 몰", "몰려", "수십 건"],
        "fix_markers": [r"FOR\s+UPDATE", r"@Version"],
        "reasons": ["lost_update"],
        "harness": ["concurrency"],
        "harness_notes": {"concurrency": "지난 이벤트 요청 기록의 동시 요청 수에서 읽는다"},
        "harness_rules": {},
    }
    return data | updates


# ================================================================ 조절값 역할


def test_harness_roles_follow_the_java_v6_manifest() -> None:
    """계획서 §2.3 예를 실제 매니페스트로 확인해 고정 — pool_size·concurrency 는 보이는 값이면서 pool_acquire_timeout 의 성립 조건
    (concurrency >= pool_size) 이름이라 두 역할을 함께 단다 (계획서 예는 운영 값만 적었다)."""
    assert param_roles(java().manifest) == {
        "pool_size": ["운영 값", "성립 조건 값(pool_acquire_timeout)"],
        "connection_timeout_ms": ["빌드 실험값(pool_acquire_timeout)"],
        "server_threads": ["운영 값"],
        "concurrency": ["운영 값", "성립 조건 값(pool_acquire_timeout)"],
        "bursts": ["채점 장치 — 나열 금지"],
        "query_delay_ms": ["성립 조건 값(request_timeout)", "빌드 실험값(pool_acquire_timeout)"],
        "request_timeout_s": ["성립 조건 값(request_timeout)"],
        "await_timeout_ms": ["숨김 값"],
    }
    lines = harness_roles(java().manifest).splitlines()
    assert lines[0] == "- pool_size: 운영 값 · 성립 조건 값(pool_acquire_timeout)"
    assert "- bursts: 채점 장치 — 나열 금지" in lines and len(lines) == 8


def test_harness_roles_for_react_and_data() -> None:
    """React 는 조절값이 없고, 데이터는 숨김 값 job_timeout_s 하나 (계획서 §2.3)."""
    assert harness_roles(coding_template("sw.frontend").manifest) == "(없음)"
    assert harness_roles(coding_template("data.eng").manifest) == "- job_timeout_s: 숨김 값"
    # 입력 모델 칸을 채운다 ('(없음)' 도 빈 글이 아니다)
    InterviewFeatureSeedInputV3(
        interview=mint_pseudonymized("가상 사례"),
        template_json="{}",
        public_examples="(없음)",
        harness_roles=harness_roles(coding_template("sw.frontend").manifest),
    )


# ================================================================ v3 예시


def test_v3_examples_skip_public_materials_on_the_same_topic() -> None:
    """같은 템플릿 공개 재료 가운데 금지어·2단계 원인 개념이 이번 사례 블록에 나오는 것(같은 주제)을 빼고 id 순으로 둘."""
    picked = seed_example_incidents_v3(CATALOG, java(), JAVA_CASE)
    assert [i.incident_id for i in picked] == [LIST_QUERY, RETRY]
    # 주제가 닿지 않는 사례면 같은 템플릿 공개 재료 그대로 (정답 장치 표지까지 적은 재료, id 순 앞에서 둘)
    neutral = seed_example_incidents_v3(CATALOG, java(), "가상 사례")
    assert [i.incident_id for i in neutral] == [LIST_QUERY, LOST_UPDATE]
    # 프런트 — 늦은 응답 사례는 stale-search-response 를 뺀다
    react = seed_example_incidents_v3(CATALOG, coding_template("sw.frontend"), REACT_CASE)
    assert "pub:sw.frontend:stale-search-response" not in {i.incident_id for i in react}
    assert len(react) == 2 and all(i.feature and i.feature.fix_markers for i in react)


def test_v3_examples_split_gloss_terms() -> None:
    """괄호 풀이 꼴 금지어('멱등(idempotent)')도 나눠 대조한다 — 사례에 영어 낱말만 나와도 같은 주제."""
    retry = next(i for i in CATALOG.alternates["sw.backend"] if i.incident_id == RETRY)
    assert retry.feature is not None
    glossed = retry.model_copy(
        update={
            "feature": retry.feature.model_copy(
                update={"leak_terms": ["멱등(idempotent)"], "stage2_cause_terms": ["가상 원인"]}
            )
        }
    )
    catalog = IncidentCatalog(alternates={"sw.backend": [glossed]})
    assert seed_example_incidents_v3(catalog, java(), "같은 요청을 idempotent 하게") == []
    assert seed_example_incidents_v3(catalog, java(), "가상 사례") == [glossed]


def test_v3_example_fields_and_designs() -> None:
    """칸은 v2 의 7칸 + 자료 이름·2단계 자료·낱말 목록·조절값·메모·규칙 (출력 칸 순서), 설계는 출력 꼴로 나눈다 — 요약은 _design,
    함정은 design_trap 이 읽는 그대로."""
    rows = json.loads(seed_examples_v3(CATALOG, java(), JAVA_CASE))
    assert [r["incident_id"] for r in rows] == [LIST_QUERY, RETRY]
    assert list(rows[0]) == [
        "incident_id",
        "business_need",
        "naive_impl",
        "hidden_requirement",
        "trigger",
        "discoverable_by",
        "accepted_designs",
        "stage2_evidence",
        "leak_terms",
        "trigger_terms",
        "fix_markers",
        "reasons",
        "harness",
        "harness_notes",
        "harness_rules",
    ]
    listing = rows[0]
    assert listing["harness"] == ["query_delay_ms", "request_timeout_s"]
    assert listing["harness_rules"]["query_delay_ms"]["labels"] == ["p50", "중앙값", "평균"]
    assert set(listing["harness_notes"]) == {"query_delay_ms", "request_timeout_s"}
    first = listing["accepted_designs"][0]
    assert first == {
        "summary": "목록과 딸린 정보를 조인 조회 한 번으로 읽는다 (fetch join·필요한 칸만 고르는 DTO 조회)",
        "condition": "",
        "trap": "컬렉션을 fetch join 하면서 건수를 메모리에서 자르기",
    }
    # 요약 뒤 머리 없는 조각은 _design 이 나머지로 읽는다 — 조건으로 보인다
    retry = rows[1]["accepted_designs"][1]
    assert retry["summary"].startswith("요청 번호를 처리보다 먼저 유일 제약으로 잡아 두고")
    assert retry["condition"] == (
        "같은 번호의 동시 요청에는 처음 결과나 처리 중 응답을 준다, 처리 실패 때 그 줄을 어떻게 풀지 밝힘"
    )
    assert retry["trap"] == ""
    assert rows[1]["harness"] == [] and rows[1]["harness_rules"] == {}


def test_v3_examples_for_data_are_empty_on_the_same_topic() -> None:
    """데이터 템플릿 공개 재료는 재실행·늦은 데이터 한 건 — 같은 주제 사례면 '(없음)' (꼴 예시만), 먼 주제면 그 한 건을 보인다
    (표지 없음·harness None → 데이터 템플릿 필수 조절값 없음 = [])."""
    data = coding_template("data.eng")
    assert seed_examples_v3(CATALOG, data, DATA_SAME) == "(없음)"
    [row] = json.loads(seed_examples_v3(CATALOG, data, DATA_FAR))
    assert row["incident_id"] == BATCH and row["fix_markers"] == [] and row["harness"] == []
    assert row["reasons"] == ["late_data_missed", "duplicate_counted", "partial_output_visible"]
    traps = [d["trap"] for d in row["accepted_designs"]]
    assert traps == ["", "기존 날짜 폴더를 먼저 지우고 쓰기", ""]
    assert seed_examples_v3({}, data, DATA_FAR) == "(없음)"


def test_public_catalog_reads_the_repo_materials(monkeypatch: pytest.MonkeyPatch) -> None:
    """catalog 를 넘기지 않을 때의 폴백 — 레포 공개 재료 (컨테이너는 INCIDENTS_DIR)."""
    monkeypatch.delenv("INCIDENTS_DIR", raising=False)
    clear_public_catalog()
    try:
        catalog = public_catalog()
        pool = [*catalog.values(), *(i for v in catalog.alternates.values() for i in v)]
        assert {LIST_QUERY, LOST_UPDATE, RETRY, BATCH} <= {i.incident_id for i in pool}
    finally:
        clear_public_catalog()


@pytest.mark.parametrize("make", [False, True])
def test_public_catalog_warns_when_the_folder_is_missing_or_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, make: bool
) -> None:
    """반박 검토 M5: 폴백 폴더가 없거나 비면 경고(경로만)를 남기고 빈 카탈로그 — 예시가 조용히 사라지지 않게."""
    folder = tmp_path / "incidents"
    if make:
        folder.mkdir()
    monkeypatch.setenv("INCIDENTS_DIR", str(folder))
    clear_public_catalog()
    caplog.set_level(logging.WARNING, logger="task_spec.interview.task")
    try:
        assert seed_examples_v3(public_catalog(), java(), JAVA_CASE) == "(없음)"
    finally:
        clear_public_catalog()
    [record] = [r for r in caplog.records if r.name == "task_spec.interview.task"]
    assert record.levelno == logging.WARNING
    assert record.getMessage() == f"interview_seed_public_catalog_empty path={folder}"


def test_example_choice_is_logged_with_ids_only(caplog: pytest.LogCaptureFixture) -> None:
    """반박 검토 M4: 고른·뺀(같은 주제) 예시의 수와 공개 재료 id 만 debug 로그로 — 사례 글은 싣지 않는다."""
    caplog.set_level(logging.DEBUG, logger="task_spec.interview.task")
    seed_example_incidents_v3(CATALOG, java(), JAVA_CASE)
    [record] = [r for r in caplog.records if r.name == "task_spec.interview.task"]
    message = record.getMessage()
    assert record.levelno == logging.DEBUG
    assert message == (
        f"interview_seed_examples_v3 template={JAVA} picked=2 {LIST_QUERY},{RETRY}"
        f" same_topic=1 {LOST_UPDATE}"
    )
    assert "행 잠금" not in message


# ================================================================ 변환


def test_design_line_writes_the_readme_form() -> None:
    """칸 안의 ' — '(요약 구분)는 쉼표로, ' / '(설계 잇기)는 '·' 로 (사례 정답 조치와 같은 규칙), 되풀이한 칸 이름은 뗀다 — 생성기가
    읽는 그대로 돌아온다."""
    line = design_line(
        DesignDraft(
            summary="요청 번호를 먼저 저장 — 결과 반환 / 재사용",
            condition="조건: 같은 번호면\n저장한 결과를 돌려줌",
            trap="함정: 조회 뒤 따로 저장 / 동시 요청",
        )
    )
    assert line == (
        "[설계] 요청 번호를 먼저 저장, 결과 반환·재사용 — 조건: 같은 번호면 저장한 결과를 돌려줌"
        " — 함정: 조회 뒤 따로 저장·동시 요청"
    )
    assert line is not None
    parsed = _design(1, line)
    assert parsed.summary == "요청 번호를 먼저 저장, 결과 반환·재사용"
    assert design_trap(parsed.conditions) == "조회 뒤 따로 저장·동시 요청"
    assert design_parts(line) == {
        "summary": "요청 번호를 먼저 저장, 결과 반환·재사용",
        "condition": "같은 번호면 저장한 결과를 돌려줌",
        "trap": "조회 뒤 따로 저장·동시 요청",
    }
    assert design_line(DesignDraft(summary="행을 잠그고 고친다")) == "[설계] 행을 잠그고 고친다"
    assert design_line(DesignDraft(summary="잠금", trap="조회 뒤 저장")) == (
        "[설계] 잠금 — 함정: 조회 뒤 저장"
    )
    assert design_line(DesignDraft(summary="[설계] 잠금")) == "[설계] 잠금"
    assert design_line(DesignDraft(summary=" \n ")) is None


def _read_trap(line: str | None) -> tuple[str | None, str | None]:
    """⑪ 관문(설계 조건)과 함정 없음 점검(설계 한 줄 전체)이 읽는 함정."""
    assert line is not None
    return design_trap(_design(1, line).conditions), design_trap(line)


def test_design_line_disarms_markers_inside_fields() -> None:
    """반박 검토 M1: 칸 안의 '함정:'·'함정('·'조건:' 표지는 풀어 쓴다 — 남기면 함정 읽기(design_trap)가 칸 글에서 함정을 시작하거나
    끊는다."""
    # 함정 칸이 빈 설계 — 조건·요약 글 속 표지가 가짜 함정이 되지 않는다
    fake = design_line(
        DesignDraft(summary="행을 잠근다", condition="모든 경로, 함정: 조회 뒤 저장")
    )
    assert fake == "[설계] 행을 잠근다 — 조건: 모든 경로, 함정 조회 뒤 저장"
    assert _read_trap(fake) == (None, None)
    paren = design_line(
        DesignDraft(summary="행을 잠근다 함정(단독)", condition="함정(경로 하나만) 주의")
    )
    assert paren == "[설계] 행을 잠근다 오답(단독) — 조건: 오답(경로 하나만) 주의"
    assert _read_trap(paren) == (None, None)
    # 함정이 있는 설계 — 조건 속 표지가 진짜 함정을 가리지 않는다
    hidden = design_line(
        DesignDraft(summary="행을 잠근다", condition="경로 — 함정: 가짜", trap="읽고 따로 갱신")
    )
    assert _read_trap(hidden) == ("읽고 따로 갱신", "읽고 따로 갱신")
    # 함정 글 속 '조건:' 에서 함정이 끊기지 않는다
    cut = design_line(DesignDraft(summary="행을 잠근다", trap="조건: 확인 없이 저장"))
    assert _read_trap(cut) == ("조건 확인 없이 저장", "조건 확인 없이 저장")
    # 빈 칸 대신 쓴 '없음' 은 함정이 아니다
    assert design_line(DesignDraft(summary="행을 잠근다", condition="없음", trap="없음")) == (
        "[설계] 행을 잠근다"
    )


def test_design_line_keeps_the_trap_when_the_condition_is_long() -> None:
    """_design 은 요약 뒤를 600자로 자른다 — 끝의 함정이 잘리면 ⑪ 관문이 못 읽는다. 조건을 줄인다."""
    trap = "가" * 300
    line = design_line(DesignDraft(summary="요약", condition="나" * 400, trap=trap))
    assert line is not None
    parsed = _design(1, line)
    assert len(parsed.conditions) <= 600 and design_trap(parsed.conditions) == trap
    assert "…" in parsed.conditions


def test_seed_from_draft_fills_code_fields() -> None:
    """초안 칸은 저장 모델 칸 안이고 (저장 모델은 그대로 — 되돌리기 안전), starter·reviewed·task_shape 는 코드가 채운다."""
    assert set(FeatureSeedDraftV3.model_fields) <= set(FeatureSeed.model_fields)
    seed, notes = seed_from_draft(FeatureSeedDraftV3.model_validate(draft_output()))
    assert notes == []
    assert seed.starter is None and seed.reviewed is False and seed.task_shape == "code"
    assert seed.accepted_designs == [
        "[설계] 조건부 원자 갱신 한 문장, 바뀐 행 수로 거절 — 조건: 0 이면 거절 응답"
        " — 함정: 읽어서 확인한 뒤 따로 갱신·동시 요청",
        "[설계] 행을 잠그고 고친다 — 조건: 모든 차감 경로가 같은 잠금",
    ]
    assert seed.harness == ["concurrency"] and seed.fix_markers == [r"FOR\s+UPDATE", r"@Version"]
    FeatureSeed.model_validate(seed.model_dump())  # 저장 뒤 다시 읽을 때와 같은 검증


def test_seed_from_draft_drops_notes_and_rules_outside_harness() -> None:
    """반박 검토 M2: harness 밖 이름의 메모·규칙은 출력 검증으로 거절하지 않고(호출 전체를 다시 받지 않게) 변환이 빼고 표시한다 — 저장
    모델 검증(규칙 ⊆ harness)에 걸리기 전에."""
    draft = FeatureSeedDraftV3.model_validate(
        draft_output(
            harness_notes={"concurrency": "가상 근거", "pool_size": "가상 근거"},
            harness_rules={"concurrency": {"units": ["건"]}, "pool_size": {"pick": "max"}},
        )
    )
    seed, notes = seed_from_draft(draft)
    assert set(seed.harness_notes) == {"concurrency"} and set(seed.harness_rules) == {"concurrency"}
    assert notes == [
        f"{FLAG_SEED_FIT}harness 에 없는 조절값 'pool_size' 의 메모를 뺌",
        f"{FLAG_SEED_FIT}harness 에 없는 조절값 'pool_size' 의 근거 규칙을 뺌",
    ]
    FeatureSeed.model_validate(seed.model_dump())


def test_harness_must_be_written() -> None:
    """반박 검토 M3: harness 는 빈 목록이라도 꼭 쓴다 — 빠뜨리면 형식 재요청 (기본값이면 '필요한 조절값 없음' 으로 조용히 읽혔다).
    프롬프트에 렌더되는 칸도 필수 꼴('harness:')."""
    data = draft_output()
    del data["harness"]
    with pytest.raises(ValidationError):
        FeatureSeedDraftV3.model_validate(data)
    assert FeatureSeedDraftV3.model_validate(draft_output(harness=[])).harness == []
    rendered = compact_schema(FeatureSeedDraftV3)
    assert "\n  harness: [문자열]" in rendered and "harness?:" not in rendered


def test_seed_from_draft_asks_again_when_designs_are_blank() -> None:
    """요약이 빈 설계는 쓰지 않는다 — 남은 설계가 둘 미만이면 저장 모델을 어기므로 다시 받는다."""
    designs = [{"summary": "행을 잠그고 고친다"}, {"summary": " ", "trap": "조회 뒤 저장"}]
    blank = FeatureSeedDraftV3.model_validate(draft_output(accepted_designs=designs))
    with pytest.raises(OutputRejected):
        seed_from_draft(blank)


# ================================================================ 판 고르기


async def test_v3_prompt_gets_roles_and_far_examples_and_is_converted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """출력 모델이 v3 초안이면 — 역할 칸·주제가 먼 예시(넘겨받은 공개 재료 카탈로그에서)를 넣고, 초안을 저장 모델로 바꿔 맞춘다. 넘겨받은
    v2 예시 글은 쓰지 않는다. 보인 예시 id 는 provenance 에."""

    def unused() -> IncidentCatalog:
        raise AssertionError("catalog 를 넘기면 폴백 카탈로그를 읽지 않는다")

    monkeypatch.setattr(task_module, "public_catalog", unused)
    backend = CapturingBackend()
    output = draft_output(
        harness=["concurrency", "bursts"],
        harness_notes={"concurrency": "가상 근거", "pool_size": "가상 근거"},
        harness_rules={"concurrency": {"units": ["TPS"]}},
    )
    backend.push(Completion(json.dumps(output, ensure_ascii=False)))
    incident, provs, flags = await prepare_coding_incident(
        known_incident(),
        java(),
        interview=mint_pseudonymized(JAVA_CASE),
        llm=LLMClient({"opencode": backend}),
        prompts=prompts_with_current(tmp_path, pins={"interview_feature_seed": 3}),
        ontology_version="onto-test",
        public_examples=seed_examples(CATALOG, java()),  # v2 예시 — v3 는 쓰지 않는다
        catalog=CATALOG,
    )
    [prompt] = backend.prompts  # harness 밖 메모가 있어도 형식 재요청 없이 한 번
    assert "조절값 역할 (코드가 템플릿에서 계산):\n- pool_size: 운영 값" in prompt
    assert "- bursts: 채점 장치 — 나열 금지" in prompt and "칸의 꼴 (자리표시만" in prompt
    assert LIST_QUERY in prompt and RETRY in prompt and LOST_UPDATE not in prompt
    feature = incident.feature
    assert feature is not None and incident.templates == [JAVA]
    assert feature.accepted_designs[0].endswith("— 함정: 읽어서 확인한 뒤 따로 갱신·동시 요청")
    assert feature.reviewed is False and feature.starter is None and feature.task_shape == "code"
    # 변환 — harness 밖 메모를 빼고, 맞춤 — 채점 장치는 재료 거름이, 알려지지 않은 단위의 규칙은 맞춤이 뺀다
    assert feature.harness == ["concurrency"] and feature.harness_rules == {}
    assert set(feature.harness_notes) == {"concurrency"}
    assert flags[0] == f"{FLAG_SEED_FIT}harness 에 없는 조절값 'pool_size' 의 메모를 뺌"
    assert any(f.startswith(FLAG_MATERIAL_FIT) and "bursts" in f for f in flags), flags
    assert (
        f"{FLAG_SEED_FIT}조절값 concurrency 의 근거 규칙을 뺌 — 알려지지 않은 단위 'TPS'"
        " (계약은 규칙 없이 근거 값을 대조)" in flags
    )
    [prov] = provs
    assert prov.prompt == "interview_feature_seed@3"
    assert prov.fewshot_ids == [LIST_QUERY, RETRY]


async def test_v3_without_a_catalog_falls_back_to_the_public_catalog(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """catalog 를 넘기지 않은 호출(예전 호출부)은 폴백 카탈로그(public_catalog)에서 고른다."""
    calls: list[int] = []

    def fallback() -> IncidentCatalog:
        calls.append(1)
        return CATALOG

    monkeypatch.setattr(task_module, "public_catalog", fallback)
    backend = CapturingBackend()
    backend.push(Completion(json.dumps(draft_output(), ensure_ascii=False)))
    _, provs, _ = await prepare_coding_incident(
        known_incident(),
        java(),
        interview=mint_pseudonymized(JAVA_CASE),
        llm=LLMClient({"opencode": backend}),
        prompts=prompts_with_current(tmp_path, pins={"interview_feature_seed": 3}),
        ontology_version="onto-test",
    )
    assert calls == [1] and provs[0].fewshot_ids == [LIST_QUERY, RETRY]


async def test_v3_data_case_on_the_same_topic_gets_only_the_shape_example(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """데이터 템플릿 공개 재료가 이번 사례와 같은 주제면 실제 예시 없이 프롬프트의 칸 꼴 예시만 — provenance 예시 id 도 없다."""
    backend = CapturingBackend()
    output = draft_output(
        business_need="가상 매장 정산 요약을 날짜별로 만드는 배치 — 매일 밤 돈다",
        naive_impl="그날 받은 입력만 읽어 그날 요약을 쓴다",
        hidden_requirement="늦게 들어온 결제도 결제 날짜의 요약에 한 번만 들어가야 한다",
        trigger="통신이 끊긴 단말이 며칠 치 결제를 몰아서 보낸다 — 수신 기록에서만 보인다",
        why_naive_breaks="그날 입력만 보면 늦게 온 결제가 빠지거나 두 번 들어간다",
        discoverable_by=["지난달 수신 기록 발췌 (결제 시각·수신 시각, 수십 줄)", "배치 일정 문서"],
        accepted_designs=[
            {"summary": "받은 입력 전체로 날짜별 요약을 다시 만든다", "trap": "그날 폴더만 읽기"},
            {"summary": "새로 들어온 결제 날짜만 다시 계산한다"},
        ],
        leak_terms=[
            "재계산",
            "멱등",
            "idempotent",
            "중복 제거",
            "dedup",
            "백필",
            "backfill",
            "늦은 도착",
        ],
        trigger_terms=["몰아서", "통신이 끊", "며칠 치"],
        fix_markers=[],
        reasons=["late_data_missed", "duplicate_counted"],
        harness=[],
        harness_notes={},
    )
    backend.push(Completion(json.dumps(output, ensure_ascii=False)))
    incident, provs, _ = await prepare_coding_incident(
        known_incident(),
        coding_template("data.eng"),
        interview=mint_pseudonymized(DATA_SAME),
        llm=LLMClient({"opencode": backend}),
        prompts=prompts_with_current(tmp_path, pins={"interview_feature_seed": 3}),
        ontology_version="onto-test",
        catalog=CATALOG,
    )
    [prompt] = backend.prompts
    assert prompt.rstrip().endswith("낱말은 옮기지 않음):\n(없음)")
    assert BATCH not in prompt and "- job_timeout_s: 숨김 값" in prompt
    assert incident.feature is not None and incident.feature.accepted_designs[0].endswith(
        "— 함정: 그날 폴더만 읽기"
    )
    assert provs[0].fewshot_ids == []


@pytest.mark.parametrize("pins", [None, {"interview_feature_seed": 2}])
async def test_v2_path_is_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pins: dict[str, int] | None
) -> None:
    """출력 모델이 저장 모델이면(v1·v2 — CURRENT 를 v2 로 되돌린 경우 포함) 예전 그대로 — 넘겨받은 예시 글·역할 칸 없음·변환 없음."""

    def unused() -> IncidentCatalog:
        raise AssertionError("v2 는 공개 재료 카탈로그를 읽지 않는다")

    monkeypatch.setattr(task_module, "public_catalog", unused)
    seed = CATALOG["sw.backend"].feature
    assert seed is not None
    backend = CapturingBackend()
    output = seed.model_copy(update={"harness": [], "reasons": ["pool_acquire_timeout"]})
    backend.push(Completion(output.model_dump_json()))
    examples = seed_examples(CATALOG, java())
    incident, provs, _ = await prepare_coding_incident(
        known_incident(),
        java(),
        interview=mint_pseudonymized(JAVA_CASE),
        llm=LLMClient({"opencode": backend}),
        prompts=prompts_with_current(tmp_path, pins=pins),
        ontology_version="onto-test",
        public_examples=examples,
    )
    [prompt] = backend.prompts
    assert examples in prompt and "조절값 역할" not in prompt
    assert incident.feature is not None
    assert incident.feature.accepted_designs == seed.accepted_designs
    [prov] = provs
    assert prov.prompt == "interview_feature_seed@2"
    assert prov.fewshot_ids == [r["incident_id"] for r in json.loads(examples)]


# ================================================================ 조절값 메모·근거 규칙


def test_unknown_rule_terms() -> None:
    """단위는 조절값 종류(시간·개수)마다, 이름표는 계약 검사의 통계 이름표·백분위만 (대소문자 무시)."""
    assert unknown_rule_terms("concurrency", HarnessRule(units=["건"], pick="max")) == []
    assert unknown_rule_terms("concurrency", HarnessRule(units=["TPS", "ms", "명"])) == [
        "단위 'TPS'",
        "단위 'ms'",
        "단위 '명'",
    ]
    assert unknown_rule_terms("query_delay_ms", HarnessRule(units=["MS", "초", "건"])) == [
        "단위 '건'"
    ]
    assert (
        unknown_rule_terms(
            "query_delay_ms", HarnessRule(labels=["p50", "P95", "p99.9", "Mean", "중앙값"])
        )
        == []
    )
    assert unknown_rule_terms("concurrency", HarnessRule(labels=["피크", "p5"])) == [
        "이름표 '피크'",
        "이름표 'p5'",
    ]
    assert unknown_rule_terms("request_timeout_s", HarnessRule(units=[""])) == ["단위 ''"]


def test_public_material_rules_are_all_known() -> None:
    """공개 재료 규칙(목록의 근거)은 모두 알려진 표기다 — 맞춤이 공개 재료와 같은 꼴의 규칙을 빼지 않는다."""
    pool = [*CATALOG.values(), *(i for v in CATALOG.alternates.values() for i in v)]
    rules = [(n, r) for i in pool if i.feature for n, r in i.feature.harness_rules.items()]
    assert rules and all(unknown_rule_terms(n, r) == [] for n, r in rules)


def test_rule_term_lists_stay_inside_the_contract_checker() -> None:
    """알려진 목록은 계약 검사가 읽는 낱말 안이다 — 계약 검사(starter/contract)가 바뀌면 이 목록도 다시 본다."""
    assert set(RULE_COUNT_UNITS) <= set(contract._COUNT_UNITS)
    assert set(RULE_TIME_UNITS) <= set(contract._TIME_WORDS)
    stat = re.compile(contract._RULE_STAT, re.I)
    assert all(stat.fullmatch(label) for label in RULE_LABELS)


def test_fit_drops_stray_notes_and_unknown_rules_with_flags() -> None:
    """v2·v3 공통 맞춤 — 나열하지 않은 조절값의 메모와 알려지지 않은 표기의 규칙을 빼고 표시한다. 알려진 규칙은 그대로."""
    base = CATALOG["sw.backend"].feature
    assert base is not None
    seed = base.model_copy(
        update={
            "reasons": ["pool_acquire_timeout"],
            "harness": ["concurrency", "query_delay_ms"],
            "harness_notes": {"concurrency": "가상 근거", "pool_size": "가상 근거"},
            "harness_rules": {
                "concurrency": HarnessRule(units=["TPS"]),
                "query_delay_ms": HarnessRule(labels=["p50"], round="nearest"),
            },
        }
    )
    fitted, notes = fit_seed_to_template(seed, java().manifest)
    assert set(fitted.harness_notes) == {"concurrency"}
    assert set(fitted.harness_rules) == {"query_delay_ms"}
    assert f"{FLAG_SEED_FIT}harness 에 없는 조절값 'pool_size' 의 메모를 뺌" in notes
    assert any(f.startswith(f"{FLAG_SEED_FIT}조절값 concurrency 의 근거 규칙을 뺌") for f in notes)
    FeatureSeed.model_validate(fitted.model_dump())
    # 고칠 것이 없으면 그대로
    clean = seed.model_copy(
        update={
            "harness_notes": {"concurrency": "가상 근거"},
            "harness_rules": {"concurrency": HarnessRule(units=["건"])},
        }
    )
    kept, kept_notes = fit_seed_to_template(clean, java().manifest)
    assert kept.harness_rules == clean.harness_rules and kept.harness_notes == clean.harness_notes
    assert not any("메모" in n or "근거 규칙" in n for n in kept_notes)


def test_an_empty_fallback_catalog_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """반박 검토 2차 6: 폴더가 잠시 없었던 첫 호출의 빈 카탈로그를 담아 두지 않는다 — 다음 호출이 다시 읽는다."""
    folder = tmp_path / "incidents"
    monkeypatch.setenv("INCIDENTS_DIR", str(folder))
    clear_public_catalog()
    try:
        assert not public_catalog()
        monkeypatch.delenv("INCIDENTS_DIR")
        assert public_catalog()  # 레포 공개 재료
    finally:
        clear_public_catalog()


@pytest.mark.parametrize("none", ["없음.", "N/A", "없습니다", "해당 사항 없음", "-", "(없음)"])
def test_none_like_trap_and_condition_are_empty(none: str) -> None:
    """반박 검토 2차 2: 빈 칸 대신 쓴 말은 빈 칸 — '— 함정: 없음.' 을 design_trap 이 함정으로 읽지 않게 (사례 쪽과 같은 판정)."""
    from task_spec.schemas import DesignDraft
    from task_spec.starter.traps import design_trap

    line = design_line(DesignDraft(summary="요청 키로 한 번만 처리", condition=none, trap=none))
    assert line == "[설계] 요청 키로 한 번만 처리" and design_trap(line or "") is None


def test_v3_examples_skip_a_material_whose_operating_words_appear_in_the_case() -> None:
    """2026-12-01 dev 베끼기 표본: 담당자 사례 글은 원인·정답 낱말보다 운영 상황('수백 건'·'왕복')으로 말한다 — 금지어·원인 개념만
    보면 같은 주제 예시가 보여 v3 가 0.9 넘게 닮게 옮겼다. 단서어·숨은 용어도 같은 주제로 본다."""
    pool = {
        i.incident_id: i
        for i in [*CATALOG.values(), *(x for v in CATALOG.alternates.values() for x in v)]
    }
    listing = pool[LIST_QUERY]
    assert listing.feature is not None
    word = next(t for t in listing.feature.trigger_terms if len(t) >= 2)
    case = f"가상 사례 — 목록 화면을 열 때 {word} 문제가 보였다"
    ids = {i.incident_id for i in seed_example_incidents_v3(CATALOG, java(), case)}
    assert LIST_QUERY not in ids
