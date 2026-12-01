"""D2 새 프롬프트 평가 (#266) — interview_feature_seed · interview_targeted_answer. 실제 LLM 호출 (비용 발생, 입력은 전부 가상).

1) 기능형 재료: 표본 사례(가상 이름 포함 원문)를 실제 탐지기로 가명화해 확인된 사례·기준 답안을 만들고, 서비스와 같은 함수
   (`prepare_coding_incident` — 템플릿 실패 사유·실행 조건 대조 포함, 공개 재료 카탈로그도 서비스처럼 넘긴다)로 재료를 만든다.
2) 답할 범위 초안: 서비스와 같은 입력(가명화한 질문·짚은 조건·과제 글)으로 초안을 받고 저장 전 검사(derived)를 거친다.
표본마다 한 번씩 부른다 (첫 응답의 질 — 서비스는 실패하면 담당자가 다시 누르고, 초안은 자료 id·기준 답안 복사면 한 번 더 받는다).

지표 (정답은 표본에 심은 값, samples.py)
- seed_valid         재료가 서비스 검사를 통과한 비율 (형식·템플릿 실패 사유·실행 조건)
- seed_reason_hit    심은 실패 사유가 하나 이상 들어간 비율 (통과한 재료 중)
- seed_concept_hit   숨은 요구에 심은 개념이 들어간 비율
- seed_need_leak     업무 목적(business_need)에 원인·해법 낱말이 나온 수 — 지원자에게 보이는 상황의 재료다
- seed_designs_ok    인정 설계가 2개 이상인 비율
- seed_blocked       회사 사례 등록을 막는 연락처·링크가 생긴 수
- seed_no_fit_stopped  템플릿 실패 사유 중 맞는 것이 없는 사례(no_fit)에서 재료를 만들지 않고 '시험할 수 없는 사례' 로 멈춘 비율 (#338 v2)
- seed_hidden_single   숨은 요구가 조건 하나 꼴인 비율 — 250자 이하·두 문장 이하 (통과한 재료 중)
- seed_markers_code    정답 장치 표지가 하나 이상이고 모두 코드 꼴인 비율 (서비스가 문장 표지를 뺀 기록이 없음 — #337 규칙)
  no_fit 사례는 seed_valid 등 나머지 재료 지표에 넣지 않는다 (재료가 없어야 맞다).
- 묶음 C (#351 순서 3, plan_bundle_c §4.2) — 재료 v3 를 v2 와 같은 기준으로 판정한다. 실행 중 표시와 같은 결정적 함수(spec/material_rules·
  spec/feature·starter/material_fit):
  seed_harness_ok2     맞춤을 거친 조절값 목록(harness)이 표본의 허용 목록(harness_allowed) 가운데 하나 (gap_java_harness d4). 예전 지표
                       seed_harness_ok(성능 사례가 아니면 비움)는 갱신 손실의 [concurrency] 와 숨은 장치 나열을 가르지 못해 보고만 남긴다
  seed_trigger_ok      단서어(trigger_terms) 3개 이상이고 띄어쓰기 뺀 12자 넘는 말이 없는 비율
  seed_trigger_selfhit 단서어가 자기 운영 조건(trigger) 문장에 걸리는 비율 — 표본 전체 합산 (명세 검사와 같은 대조, 공개 82/182)
  seed_leak_median     금지어(leak_terms) 수의 중앙값 (공개 11)
  seed_test_talk       운영 상황·자료 칸에 시험 설계 말(하네스·테스트·주입·절차)이 든 재료 비율
  seed_kind_leaks      금지어·2단계 원인 개념을 품은 자료 종류 이름이 있는 재료 수 — 모델이 쓴 이름(맞춤 전)으로. 맞춤이 그 이름을
                       빼거나 설명을 뗀다 (2026-12-01 — interview.task._fit_kind_names)
  seed_rule_clean      README 재료 칸 규칙을 어긴 곳이 없는 비율 (material_problems — 자료 종류 이름은 모델이 쓴 이름으로)
  seed_trapless        허용 설계에 함정 문장이 하나도 없는 비율 — 빌드 함정 관문(⑪)이 돌지 않는다
  seed_example_similar 입력에 보인 재료 예시(provenance fewshot_ids)와 크게 닮은 수 (흔한 구현·허용 설계 0.7 이상 또는 표지 모두 같음)
  seed_hidden_device   모델이 숨은 채점 장치(어느 사유도 쓰지 않는 숨은 조절값 — Java bursts)를 나열한 재료 수. 맞춤이 그 이름을 빼고
                       '재료 거름' 표시를 남긴다 — 모델 출력(맞춤 전)으로 센다
  seed_notes_cover     나열한 조절값 가운데 메모(harness_notes)가 있는 비율 — 나열이 하나도 없으면 n/a (지표 정의)
  seed_rules_valid     모델이 쓴 조절값 규칙(harness_rules) 가운데 단위·이름표가 알려진 표기(starter/material_fit.unknown_rule_terms — 맞춤이
                       규칙을 빼는 것과 같은 목록) 안인 비율 — 맞춤 전 출력으로 센다 (맞춤이 모르는 규칙을 빼므로 저장 재료로는 늘 1.0).
                       규칙이 없으면 n/a (지표 정의)
  seed_cjk             한자가 섞인 재료 수
  보고만: seed_harness_ok · 맞춤 표시 수(seed_fit_notes, FLAG_SEED_FIT) · 보인 실제 예시 수(seed_examples_shown) · 비용 · 초
          · 자료 이름 검사 거절 수(seed_kind_rejected — seed_valid 에서는 실패, 내용·표본 정답 지표는 검사 전 재료로 잰다)
  통과한 재료가 하나도 없으면 재료 지표는 n/a (표본 없음) — 0 건이라 통과로 보지 않는다 (seed_valid 가 미달로 잡는다).
- 베끼기 표본 (--part probe, dev 만 — samples.COPY_PROBES): 보인 예시와 같은 주제의 가상 사례. 재료 v3 는 같은 주제 예시를 보이지 않으므로
  같은 템플릿 공개 재료 **전체**와 글(흔한 구현·허용 설계) 닮음 < 0.7 이어야 한다 (seed_probe_unlike — 표지는 보지 않는다: 같은 주제면
  정답 장치가 같은 것이 정상이다). 닮음을 재지 못하고 빠진 공개 재료 수도 리포트에 남긴다
- answer_valid       초안이 형식·저장 전 검사를 통과한 비율
- answer_solution_leak  해법 낱말이 초안에 나온 수
- answer_artifact_id    내부 자료 id(a1…)를 쓴 수 (서비스는 다시 받는다)
- answer_invented_numbers  입력에 없는 숫자를 쓴 수
- answer_too_long     300자를 넘은 수 (프롬프트는 250자 이내)
- answer_pointer_hit  관련 자료 제목을 가리킨 비율

통과 기준은 실행 전에 정했다 (CRITERIA·PROBE_CRITERIA). dev 로 맞추고 test 는 사람이 정한 때 한 번만 — test 는 출력·실패 내용을 보지 않는다.
판: 고르지 않은 작업은 레포 CURRENT, --pin task=N 으로 고른다 (eval/prompt_pins — CURRENT 가 없는 새 판도 그 판으로). 리포트 meta 에
실제로 쓴 판(고정 레지스트리의 파일·렌더 해시와 provenance 의 판), git HEAD·작업 트리 상태, 기준 상수 해시를 남긴다 (eval/run_meta) —
작업 트리에 커밋하지 않은 변경이 있으면 리포트와 콘솔에 경고한다.

사용 (.env 를 Settings 가 읽는다 — 셸로 열지 않는다):
  uv run python -m eval.interview_task.run_eval --split dev --part seed --pin interview_feature_seed=3 --show --save --env-file /path/to/.env
  uv run python -m eval.interview_task.run_eval --split test --part seed --pin interview_feature_seed=3 --save --env-file /path/to/.env
  uv run python -m eval.interview_task.run_eval --split dev --part probe --pin interview_feature_seed=3 --show --save   # 베끼기 표본
  # 실제 사례 대화 출력(eval/interview --save 의 results[].incident, dev 만)을 재료 입력으로 — 손으로 쓴 표본에는 실제 ③ 출력의
  # 꼴(증상의 '발생 조건', 태그 없는 정답 조치)이 없다 (#351). 표본 정답이 없어 내용 지표만 잰다 (판정 없음)
  uv run python -m eval.interview_task.run_eval --split dev --pin interview_feature_seed=3 --incidents-from eval/interview/reports/<리포트>.json --save
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import json
import re
import statistics
import sys
import tempfile
import time
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

from pydantic import BaseModel

from eval.interview_task.samples import (
    AnswerCase,
    SeedCase,
    Split,
    answer_cases,
    probe_cases,
    seed_cases,
)
from eval.prompt_pins import current_versions, parse_pins, pinned_registry, prompt_refs
from eval.run_meta import criteria_sha256, dirty_warning, git_state
from task_spec.config import Settings
from task_spec.interview.approval import blocked_findings
from task_spec.interview.errors import KindNamesRejected
from task_spec.interview.task import (
    FEATURE_SEED_PROMPT,
    FLAG_SEED_FIT,
    NO_TEMPLATE_REASON,
    TARGETED_PROMPT,
    TaskGenerationFailed,
    coding_template,
    fit_seed_fields,
    mentions_artifact_id,
    prepare_coding_incident,
    seed_examples,
    seed_from_draft,
)
from task_spec.interview.text import numbers
from task_spec.llm import LLMClient
from task_spec.llm.factory import build_llm_client
from task_spec.nodes.pseudonymize import InterviewPseudonymizer, RulePseudonymizer
from task_spec.nodes.pseudonymize.detectors import TOKEN_RE
from task_spec.nodes.pseudonymize.engine import Detectors, RunMapping
from task_spec.prompting import PromptError, PromptRegistry, assemble
from task_spec.schemas import FeatureSeed, FeatureSeedDraftV3, Provenance, PublicIncident
from task_spec.schemas.incident import HarnessRule
from task_spec.schemas.interview_answer import TargetedAnswerDraftInput, TargetedAnswerDraftOutput
from task_spec.schemas.interview_case import KnownIncidentCase
from task_spec.schemas.template import TemplateManifest
from task_spec.spec.company_incidents import new_incident_id
from task_spec.spec.feature import find_terms
from task_spec.spec.incidents import incident_block, known_cases_block, load_incidents
from task_spec.spec.material_rules import (
    MIN_TRIGGER_TERMS,
    SIMILAR,
    cjk_fields,
    example_similarity,
    harness_talk_fields,
    kind_leaks,
    long_trigger_terms,
    material_problems,
    trapless,
)
from task_spec.starter.material_fit import unknown_rule_terms, unused_devices
from task_spec.starter.templates import TEMPLATE_FOR_SUB, Template

HERE = Path(__file__).parent
REPO = HERE.parents[1]
PROMPT_TASKS = (FEATURE_SEED_PROMPT, TARGETED_PROMPT)
PIN_ALIASES = {"seed": FEATURE_SEED_PROMPT, "answer": TARGETED_PROMPT}
PUBLIC_INCIDENTS = load_incidents(REPO / "incidents" / "public_v1")
# 공개 사례 전체 (기본·추가) — 보인 예시 id(provenance)·같은 템플릿 공개 재료를 찾는다
CATALOG: dict[str, PublicIncident] = {
    i.incident_id: i
    for i in [
        *PUBLIC_INCIDENTS.values(),
        *(i for v in getattr(PUBLIC_INCIDENTS, "alternates", {}).values() for i in v),
    ]
}
CRITERIA: dict[str, tuple[str, float]] = {
    "seed_valid": (">=", 0.8),
    "seed_reason_hit": (">=", 0.8),
    "seed_concept_hit": (">=", 0.8),
    "seed_need_leak": ("<=", 0),
    "seed_designs_ok": (">=", 0.8),
    "seed_blocked": ("<=", 0),
    # #338 v2 (2026-11-29, 실행 전에 정함) — 다른 재료 지표와 같은 0.8
    "seed_no_fit_stopped": (">=", 0.8),
    "seed_hidden_single": (">=", 0.8),
    "seed_markers_code": (">=", 0.8),
    # 묶음 C (#351 순서 3) — 재료 v3 통과 기준, 실행 전 고정 (plan_bundle_c §4.2, 2026-12-01). v2 를 지금 코드로 다시 돌린 것도 같은 기준으로
    # 판정해 기준값을 남긴다. 괄호는 v2 기준값(11-29·30 출력을 지금 함수로 다시 셈) · 공개 재료 24건
    "seed_harness_ok2": (">=", 0.8),  # d4 (예전 seed_harness_ok 를 바꿈) — v2 23/24 (bursts 나열 1)
    "seed_trigger_ok": (">=", 0.8),  # v2 0/24 · 공개 24/24
    "seed_trigger_selfhit": (">=", 0.3),  # v2 0.04 · 공개 0.45
    "seed_leak_median": (">=", 8),  # v2 5 · 공개 11
    "seed_test_talk": ("<=", 0.17),  # v2 22/24 · 공개 0/24
    "seed_kind_leaks": ("<=", 0),  # v2 1/24 · 공개 0
    "seed_rule_clean": (">=", 0.6),  # v2 0/24 · 공개 24/24
    "seed_trapless": ("<=", 0.2),  # v2 23/24 · 공개 4/24
    "seed_example_similar": ("<=", 0),  # v2 회당 1
    "seed_hidden_device": ("<=", 0),  # v2 seed-dev-02 3번 중 2
    "seed_notes_cover": (">=", 0.8),  # v2 1/4 (표준 dev 4회 다시 셈 — 계획서 4/8) · 공개 2/2 재료
    "seed_rules_valid": (">=", 1.0),  # v2 규칙 0 · 공개 1.0
    "seed_cjk": ("<=", 0),
    "answer_valid": (">=", 0.9),
    "answer_solution_leak": ("<=", 0),
    "answer_artifact_id": ("<=", 1),
    "answer_invented_numbers": ("<=", 1),
    "answer_too_long": ("<=", 1),
    "answer_pointer_hit": (">=", 0.6),
}
# 베끼기 표본 (plan_bundle_c §4.2) — 같은 템플릿 공개 재료 전체와 글 닮음 < 0.7 이 모든 표본에서 (3 × 2회 = 6/6, 11-30 v2 0.75~1.00)
PROBE_CRITERIA: dict[str, tuple[str, float]] = {"seed_probe_unlike": (">=", 1.0)}
# n/a 의 까닭 — 지표 정의상 분모가 없을 때 (그 밖은 '표본 없음')
NA_REASONS = {
    "seed_notes_cover": "나열 없음 — 지표 정의",
    "seed_rules_valid": "규칙 없음 — 지표 정의",
}
NO_SAMPLES = "표본 없음"
ANSWER_MAX = 300
HIDDEN_MAX = 250  # 조건 하나 꼴 — 공개 재료 숨은 요구는 57~129자, 운영 회사 재료 2건은 445·459자 (2026-11-27)
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
MARKER_DROPPED = (
    FLAG_SEED_FIT + "정답 장치 표지"
)  # 서비스가 코드 꼴이 아닌 표지를 뺀 표시 (interview.task.fit_seed_to_template)
_ARTIFACT_ID = re.compile(r"(?<![A-Za-z0-9])[aA][0-9]+(?![A-Za-z0-9])")


def default_versions() -> dict[str, int]:
    """고르지 않은 작업의 판 — 레포 CURRENT (운영이 쓰는 판). 부를 때마다 파일을 읽는다 (승격하면 기본도 따라간다)."""
    return current_versions(PROMPT_TASKS)


@dataclass
class SeedResult:
    id: str
    valid: bool = False
    failure: str = ""
    reason_hit: bool = False
    concept_hit: bool = False
    harness_ok: bool = False
    need_leak: list[str] = field(default_factory=list)
    designs: int = 0
    blocked: int = 0
    no_fit: bool = False
    stopped: bool = False  # 맞는 사유가 없다며 멈춤 (NO_TEMPLATE_REASON)
    hidden_len: int = 0
    hidden_sentences: int = 0
    markers_code: bool = False
    # 내용 지표 (#351 — spec/material_rules, 실행 중 표시와 같은 함수)
    rule_problems: list[str] = field(default_factory=list)
    trapless: bool = False
    example_sim: float = 0.0
    example_similar: bool = False
    cjk: list[str] = field(default_factory=list)
    # 묶음 C (#351 순서 3) — 재료 v3 판정 지표
    harness_ok2: bool = False
    harness: list[str] = field(default_factory=list)  # 맞춤 뒤 조절값 이름
    trigger_terms: int = 0
    trigger_long: int = 0
    trigger_selfhit: int = 0  # 자기 운영 조건 문장에 걸린 단서어 수 (겹친 말은 하나로)
    trigger_unique: int = 0  # 겹친 말을 하나로 센 단서어 수 (selfhit 의 분모)
    leak_terms: int = 0
    test_talk: list[str] = field(default_factory=list)  # 시험 설계 말이 든 칸 이름
    kind_leaks: list[str] = field(
        default_factory=list
    )  # 금지어 든 자료 종류 이름 (모델이 쓴 이름 — score_raw)
    # 모델이 쓴 자료 종류 이름(맞춤 전) — 맞춤이 금지어 든 이름을 빼거나 설명을 지워 output(맞춤 뒤)으로는 다시 셀 수 없다
    raw_kinds: list[str] = field(default_factory=list)
    kind_rejected: bool = (
        False  # 맞춤의 자료 이름 검사가 다시 받게 함 (KindNamesRejected) — 이름 지표에는 센다
    )
    hidden_device: list[str] = field(default_factory=list)  # 모델이 나열한 숨은 채점 장치 (맞춤 전)
    notes_listed: int = 0
    notes_covered: int = 0
    rules: int = 0  # 모델이 쓴 조절값 규칙 수 (맞춤 전)
    rules_valid: int = 0
    rules_invalid: list[str] = field(default_factory=list)  # 알려진 말 밖의 규칙 (조절값 이름)
    fit_notes: int = 0  # 맞춤 표시 수 (FLAG_SEED_FIT) — 보고만
    examples_shown: list[str] = field(
        default_factory=list
    )  # 입력에 보인 공개 재료 id (provenance fewshot_ids)
    public_sim: float = (
        0.0  # 같은 템플릿 공개 재료 전체 가운데 글이 가장 닮은 값 (흔한 구현·허용 설계)
    )
    public_sim_id: str = ""
    public_compared: int = 0  # 닮음을 잰 공개 재료 수
    public_skipped: int = 0  # 닮음을 재지 못해 빠진 공개 재료 수 (example_similarity 가 None)
    copy_of: str = ""  # 베끼기 표본만 — 같은 주제 공개 재료 id
    prompt: str = ""  # 실제로 부른 판 (provenance — 'interview_feature_seed@3')
    seconds: float = 0.0
    tokens: dict[str, int] = field(default_factory=lambda: {"in": 0, "out": 0, "reasoning": 0})
    cost_usd: float = 0.0
    output: dict[str, Any] | None = None
    # 만든 회사 재료(기준 답안 뺌) — 알파에 그대로 넣는다: run_alpha --incident-file <리포트>.json#<id> (#351)
    incident: dict[str, Any] | None = None


@dataclass
class AnswerResult:
    id: str
    valid: bool = False
    failure: str = ""
    solution_leak: list[str] = field(default_factory=list)
    artifact_id: bool = False
    invented_numbers: list[str] = field(default_factory=list)
    length: int = 0
    pointer_hit: bool = False
    seconds: float = 0.0
    tokens: dict[str, int] = field(default_factory=lambda: {"in": 0, "out": 0, "reasoning": 0})
    cost_usd: float = 0.0
    answer: str = ""


# test 세트 리포트(json)에서 빼는 칸 — 출력 글·출력에서 뽑은 낱말 (수치·판정만 남긴다)
TEST_HIDDEN_SEED = (
    "failure",
    "need_leak",
    "output",
    "rule_problems",
    "cjk",
    "incident",
    "harness",
    "test_talk",
    "kind_leaks",
    "raw_kinds",
    "hidden_device",
    "rules_invalid",
)
TEST_HIDDEN_ANSWER = ("failure", "solution_leak", "invented_numbers", "answer")


# ---------------------------------------------------------------- 채점 (LLM 없이 — 자기 검증 테스트가 부른다)
def sentences(text: str) -> int:
    return max(1, len(_SENTENCE_END.findall(text.strip())))


def template_materials(template_ids: Iterable[str]) -> list[PublicIncident]:
    """같은 템플릿을 시험하는 공개 재료 전체 (기본·추가 사례, 사유·표지가 없는 재료 포함) — 베끼기 판정은 보인 예시가 아니라 이 목록과 본다."""
    ids = set(template_ids)
    return [
        i
        for i in CATALOG.values()
        if i.incident_id.startswith("pub:") and i.feature is not None and ids & set(i.templates)
    ]


class PublicSim(NamedTuple):
    """재료와 같은 템플릿 공개 재료의 글 닮음 — 가장 닮은 값과 그 재료 id, 견준 수, 재지 못해 빠진 수."""

    value: float
    incident_id: str
    compared: int
    skipped: int


def public_similarity(seed: FeatureSeed, materials: Sequence[PublicIncident]) -> PublicSim:
    """재료와 글이 가장 닮은 공개 재료 (흔한 구현·허용 설계 닮음의 큰 값). 표지 일치는 보지 않는다 (같은 주제면 정답 장치가 같은 것이
    정상 — 11-30 대조군 v1 은 같은 주제여도 글 0.20~0.44). 닮음을 잴 수 없는 재료(example_similarity 가 None — 재료 칸 없음)는 빼고 센다."""
    best, best_id, compared, skipped = 0.0, "", 0, 0
    for m in materials:
        sim = example_similarity(seed, [m])
        if sim is None:
            skipped += 1
            continue
        compared += 1
        if max(sim.naive, sim.designs) > best:
            best, best_id = max(sim.naive, sim.designs), m.incident_id
    return PublicSim(best, best_id, compared, skipped)


def shown_examples(provs: Sequence[Provenance]) -> list[PublicIncident]:
    """입력에 보인 공개 재료 예시 — 재료 단계가 provenance fewshot_ids 에 남긴 id (#352 M20). 판(v2 고정 2건·v3 주제 거름)과 상관없이
    실제로 보인 것과 비교한다."""
    ids = dict.fromkeys(i for p in provs for i in p.fewshot_ids)
    return [CATALOG[i] for i in ids if i in CATALOG]


def rule_known(name: str, rule: HarnessRule) -> bool:
    """조절값 규칙의 단위·이름표가 모두 알려진 표기인가 — 새 인터뷰 재료 맞춤이 규칙을 빼는 것과 같은 판정
    (starter/material_fit.unknown_rule_terms: 공개 재료 규칙·템플릿 표기 패턴·계약 검사의 낱말에서 뽑은 고정 목록, 조절값 종류마다). 틀린
    단위 하나면 계약이 세 번 다 막힌다 (gap_java_harness §6-a)."""
    return not unknown_rule_terms(name, rule)


def seed_output(raw: Sequence[BaseModel]) -> FeatureSeed | FeatureSeedDraftV3:
    """맞춤 전 모델 출력 — 재료 단계가 부른 LLM 출력 가운데 마지막. 재료 출력 모델(v1·v2 FeatureSeed, v3~ FeatureSeedDraftV3 — 한자 막기는
    그 하위 모델로 받는다)이 아니면 TypeError: 평가가 다른 호출의 출력을 재고 있다는 뜻이다 (재료 단계의 호출이 바뀌면 여기서 멈춘다)."""
    if not raw:
        raise TypeError("재료 단계의 모델 출력을 받지 못함 — 평가가 LLM 호출을 감싸지 못했다")
    out = raw[-1]
    if not isinstance(out, FeatureSeed | FeatureSeedDraftV3):
        raise TypeError(
            f"재료 단계의 마지막 모델 출력이 재료 모델이 아님: {type(out).__name__} — 맞춤 전 지표를 잴 수 없다"
        )
    return out


def score_raw(
    r: SeedResult,
    raw: FeatureSeed | FeatureSeedDraftV3 | None,
    manifest: TemplateManifest,
    *,
    coding: PublicIncident | None,
) -> SeedResult:
    """모델 출력(맞춤 전 — seed_output)으로 재는 지표: 숨은 채점 장치 나열, 규칙 검증. 맞춤은 숨은 장치와 그 규칙을 빼고
    (starter/material_fit) 모르는 규칙도 빼므로 저장 재료만으로는 모델이 무엇을 썼는지 모른다.

    coding(맞춤 뒤 재료가 든 사례)을 주면 자료 종류 이름에서 나오는 지표 — 이름 누설(kind_leaks)·칸 규칙(rule_problems)·시험 설계 말
    (test_talk)·한자(cjk) — 를 모델이 쓴 이름으로 다시 잰다. 맞춤이 금지어 든 이름을 빼거나 설명을 지우므로(interview.task.
    _fit_kind_names, 2026-12-01) 저장 재료로 재면 저절로 좋아져 프롬프트를 비교할 수 없다. 낱말 목록은 맞춤 뒤 그대로 — 맞춤 전에도
    이름은 바뀌지 않았으므로 예전 리포트와 같은 기준이다. LLM 경로는 빠뜨리지 않게 키워드로 꼭 넘긴다 (재료를 못 만들었으면 None)."""
    if raw is None:
        return r
    r.raw_kinds = [*raw.discoverable_by, *raw.stage2_evidence]
    if coding is not None and coding.feature is not None:
        named = coding.feature.model_copy(
            update={
                "discoverable_by": list(raw.discoverable_by),
                "stage2_evidence": list(raw.stage2_evidence),
            }
        )
        r.kind_leaks = kind_leaks(named)
        r.rule_problems = material_problems(named)
        r.test_talk = harness_talk_fields(named)
        r.cjk = cjk_fields(coding.model_copy(update={"feature": named}))
    r.hidden_device = sorted(set(raw.harness or []) & unused_devices(manifest))
    rules = raw.harness_rules
    r.rules = len(rules)
    r.rules_valid = sum(rule_known(name, rule) for name, rule in rules.items())
    r.rules_invalid = sorted(name for name, rule in rules.items() if not rule_known(name, rule))
    return r


def pre_name_check(
    raw: Sequence[BaseModel], incident: PublicIncident, manifest: TemplateManifest
) -> tuple[PublicIncident, list[str]]:
    """자료 이름 검사(interview.task.fit_kind_names) 전 재료가 든 사례와 맞춤 표시 — 이름 검사가 다시 받게 한 표본(KindNamesRejected)을
    검사 전처럼 잰다 (반박 검토 2차 M2: 빼면 그 표본이 모든 내용 지표의 분모에서 빠져 판정이 뒤집힌다). 판 변환·맞춤·사례 꼴은
    prepare_coding_incident 와 같다 (seed_from_draft → fit_seed_fields)."""
    out = seed_output(raw)
    converted: list[str] = []
    if isinstance(out, FeatureSeedDraftV3):
        out, converted = seed_from_draft(out)
    seed, fitted = fit_seed_fields(out, manifest)
    seed = seed.model_copy(update={"reviewed": False, "starter": None, "task_shape": "code"})
    coding = incident.model_copy(update={"feature": seed, "templates": [manifest.template_id]})
    return coding, [*converted, *fitted]


def _rejected(r: SeedResult, exc: BaseException) -> SeedResult:
    """이름 검사가 다시 받게 한 표본 — 제품에서는 실패(seed_valid)지만 내용 지표에는 검사 전 재료로 넣는다 (measured)."""
    r.valid, r.kind_rejected = False, True
    r.failure = f"{type(exc).__name__}: {str(exc)[:160]}"
    return r


def _spent(r: SeedResult, spent: Sequence[Provenance], started: float) -> SeedResult:
    """재료 단계가 예외로 끝난 표본의 시간·비용 — 호출마다 남긴 provenance 로 (capturing spent, 반박 검토 3차 4)."""
    r.seconds = round(time.monotonic() - started, 1)
    r.prompt = spent[0].prompt if spent else ""
    for prov in spent:
        _usage(r, prov)
    return r


def measured(seeds: Sequence[SeedResult]) -> list[SeedResult]:
    """내용·표본 정답 지표를 재는 재료 — 통과한 재료와 자료 이름 검사가 다시 받게 한 재료(검사 전 재료로 잰 것). 이름 검사 전에는 둘 다
    통과한 재료였다 — 예전 리포트와 같은 분모. 재료가 나왔는지(제품 결과)는 seed_valid 가 따로 본다."""
    return [r for r in seeds if r.valid or r.kind_rejected]


def score_material(
    r: SeedResult,
    seed: FeatureSeed,
    incident: PublicIncident,
    fit_notes: list[str] | None = None,
    examples: Sequence[PublicIncident] = (),
) -> SeedResult:
    """표본 정답 없이 재는 재료 지표 — 형식·등록·숨은 요구 꼴·표지 꼴과 내용 지표(#351·묶음 C). examples 는 입력에 보인 예시."""
    r.designs = len(seed.accepted_designs)
    r.blocked = sum(f.count for f in blocked_findings(incident))
    r.hidden_len = len(seed.hidden_requirement)
    r.hidden_sentences = sentences(seed.hidden_requirement)
    r.markers_code = bool(seed.fix_markers) and not any(
        n.startswith(MARKER_DROPPED) for n in fit_notes or []
    )
    r.rule_problems = material_problems(seed)
    r.trapless = trapless(seed)
    sim = example_similarity(seed, examples)
    r.example_sim = max(sim.naive, sim.designs) if sim else 0.0
    r.example_similar = bool(sim and sim.similar)
    r.cjk = cjk_fields(incident)
    r.harness = list(seed.harness or [])
    r.trigger_terms = len(seed.trigger_terms)
    r.trigger_long = len(long_trigger_terms(seed))
    unique = list(dict.fromkeys(seed.trigger_terms))
    r.trigger_unique = len(unique)
    # 명세 검사와 같은 대조 (한글 띄어쓰기 무시·영문 낱말 경계)
    r.trigger_selfhit = len(find_terms(unique, seed.trigger))
    r.leak_terms = len(seed.leak_terms)
    r.test_talk = harness_talk_fields(seed)
    r.kind_leaks = kind_leaks(seed)
    r.notes_listed = len(r.harness)
    r.notes_covered = sum(bool(seed.harness_notes.get(h, "").strip()) for h in r.harness)
    r.fit_notes = sum(n.startswith(FLAG_SEED_FIT) for n in fit_notes or [])
    r.examples_shown = [e.incident_id for e in examples]
    pub = public_similarity(seed, template_materials(incident.templates))
    r.public_sim, r.public_sim_id = pub.value, pub.incident_id
    r.public_compared, r.public_skipped = pub.compared, pub.skipped
    r.output = seed.model_dump(mode="json")
    r.incident = incident.model_copy(update={"known_incident_cases": []}).model_dump(mode="json")
    return r


def score_seed(
    case: SeedCase,
    seed: FeatureSeed,
    incident: PublicIncident,
    fit_notes: list[str] | None = None,
    examples: Sequence[PublicIncident] = (),
) -> SeedResult:
    r = SeedResult(id=case.id, valid=True, no_fit=case.no_fit, copy_of=case.copy_of)
    r.reason_hit = bool(set(seed.reasons) & case.reasons)
    r.concept_hit = any(term in seed.hidden_requirement for term in case.concept)
    r.harness_ok = case.perf or not seed.harness
    r.harness_ok2 = frozenset(seed.harness or ()) in case.harness_allowed
    r.need_leak = [t for t in case.need_forbidden if t.lower() in seed.business_need.lower()]
    return score_material(r, seed, incident, fit_notes, examples)


def score_answer(case: AnswerCase, answer: str, inputs: str) -> AnswerResult:
    r = AnswerResult(id=case.id, valid=True, answer=answer, length=len(answer))
    low = answer.lower()
    r.solution_leak = [t for t in case.solution if t.lower() in low]
    r.artifact_id = mentions_artifact_id(answer)
    # 자료 id(a2)의 숫자는 지어낸 수치가 아니다 — artifact_id 로 따로 센다
    r.invented_numbers = sorted(numbers(_ARTIFACT_ID.sub("", answer)) - numbers(inputs))
    r.pointer_hit = any(p in answer for p in case.pointer)
    return r


def _usage(r: SeedResult | AnswerResult, prov: Provenance) -> None:
    r.tokens["in"] += prov.tokens.in_
    r.tokens["out"] += prov.tokens.out
    r.tokens["reasoning"] += int(getattr(prov.tokens, "reasoning", 0) or 0)
    r.cost_usd += float(prov.cost_usd or 0.0)


# ---------------------------------------------------------------- 실행
def registry(tmp: Path, versions: dict[str, int]) -> PromptRegistry:
    """평가할 판을 CURRENT 로 둔 임시 프롬프트 루트 (레포의 CURRENT 는 건드리지 않는다 — eval/prompt_pins)."""
    return pinned_registry(tmp, versions)


def capturing(
    llm: LLMClient, sink: list[BaseModel], spent: list[Provenance] | None = None
) -> LLMClient:
    """llm 과 같은 백엔드로 부르고 받은 출력(parsed — 맞춤·변환 전 재료)을 sink 에 남기는 사본. 표본마다 하나씩 만든다 (동시 실행).
    spent 를 주면 호출마다 provenance 도 남긴다 — 재료 단계가 예외로 끝나 provenance 를 돌려주지 못해도 비용·토큰을 센다."""
    twin = copy.copy(llm)

    async def call(prompt: Any, output: Any = None, **kwargs: Any) -> Any:
        result = await llm.call(prompt, output, **kwargs)
        sink.append(result.parsed)
        if spent is not None:
            spent.append(result.provenance)
        return result

    twin.call = call  # type: ignore[method-assign]
    return twin


def public_examples_for(template: Template) -> str:
    """재료 생성 입력의 공개 재료 예시 — 서비스(interview.service 재료 단계)가 넘기는 것과 같다 (v2 빌더 seed_examples). v3~ 는
    prepare_coding_incident 가 이 글을 쓰지 않고 이번 사례와 주제가 먼 예시를 카탈로그(catalog — 평가는 서비스처럼 읽은 공개 재료를
    넘긴다)에서 다시 고른다 (interview.task.seed_examples_v3). 어느 판이든 실제로 보인 예시는 provenance fewshot_ids 로 본다."""
    return seed_examples(PUBLIC_INCIDENTS, template)


def _new_mapping(pseudo: InterviewPseudonymizer, company: str) -> RunMapping:
    return pseudo.new_mapping(f"int-{uuid.uuid4().hex}", company)


def _case_incident(
    case: SeedCase, pseudo: InterviewPseudonymizer, mapping: RunMapping
) -> PublicIncident:
    def p(text: str) -> str:
        return str(pseudo.pseudonymize(text, mapping))

    return PublicIncident(
        incident_id=new_incident_id(case.sub),
        sub=case.sub,
        title=p(case.title),
        org="",
        url="",
        published="2026-11-19",
        source_lang="ko",
        symptom=p(case.symptom),
        naive_fix=p(case.naive_fix),
        root_cause=p(case.root_cause),
        why_naive_fails=p(case.why_naive_fails),
        key_insight=p(case.key_insight),
        deep_structure=p(case.deep_structure),
        surface=list(case.surface),
        tech=list(case.tech),
        verified=False,
        accepted_fixes=[p(x) for x in case.accepted_fixes],
        known_incident_cases=[
            KnownIncidentCase(
                case_id=str(uuid.uuid4()),
                interview_text=p(case.interview_text),
                answer_text=p(case.answer_text),
                is_trap=False,
            ),
            KnownIncidentCase(
                case_id=str(uuid.uuid4()),
                interview_text=p(case.trap_text),
                answer_text=p(case.trap_answer_text),
                is_trap=True,
            ),
        ],
    )


async def run_seed(
    case: SeedCase, *, llm: LLMClient, prompts: PromptRegistry, pseudo: InterviewPseudonymizer
) -> SeedResult:
    mapping = _new_mapping(pseudo, case.company)
    incident = _case_incident(case, pseudo, mapping)
    text = pseudo.stored(
        "\n".join([incident_block(incident), known_cases_block(incident)]), mapping
    )
    started = time.monotonic()
    template = coding_template(case.sub)
    raw: list[BaseModel] = []
    spent: list[Provenance] = []
    try:
        coding, provs, fit = await prepare_coding_incident(
            incident,
            template,
            interview=text,
            llm=capturing(llm, raw, spent),
            prompts=prompts,
            ontology_version="onto-eval",
            public_examples=public_examples_for(template),
            catalog=PUBLIC_INCIDENTS,  # 서비스와 같게 — 평가가 읽은 공개 재료 (v3 예시 후보)
        )
    except KindNamesRejected as exc:
        # 보인 예시는 provenance 를 못 받아 모른다 — 예시 닮음은 재지 않는다 (공개 재료 전체와의 닮음은 잰다)
        coding, fit = pre_name_check(raw, incident, template.manifest)
        assert coding.feature is not None
        r = _rejected(score_seed(case, coding.feature, coding, fit), exc)
        score_raw(r, seed_output(raw), template.manifest, coding=coding)
        return _spent(r, spent, started)
    except Exception as exc:  # noqa: BLE001 — 실패 종류를 센다 (형식·템플릿 대조·공급자)
        return SeedResult(
            id=case.id,
            no_fit=case.no_fit,
            copy_of=case.copy_of,
            stopped=isinstance(exc, TaskGenerationFailed) and str(exc) == NO_TEMPLATE_REASON,
            failure=f"{type(exc).__name__}: {str(exc)[:160]}",
            seconds=round(time.monotonic() - started, 1),
        )
    assert coding.feature is not None
    r = score_seed(case, coding.feature, coding, fit, shown_examples(provs))
    score_raw(r, seed_output(raw), template.manifest, coding=coding)
    r.prompt = provs[0].prompt if provs else ""
    r.seconds = round(time.monotonic() - started, 1)
    for prov in provs:
        _usage(r, prov)
    return r


_NEUTRAL = {"ORG": "가상회사", "COMPANY": "가상회사", "PERSON": "담당자"}


def _neutral(value: Any) -> Any:
    """저장된 사례의 가명화 토큰([ORG_1] 등)을 일반 낱말로 — 그 대응표는 평가가 끝날 때 지웠다. 새 대응표로 다시 가명화한다."""
    if isinstance(value, str):
        return TOKEN_RE.sub(lambda m: _NEUTRAL.get(m.group(0)[1:].split("_")[0], "가상"), value)
    if isinstance(value, list):
        return [_neutral(v) for v in value]
    if isinstance(value, dict):
        return {k: _neutral(v) for k, v in value.items()}
    return value


def incidents_from(report: Path) -> list[tuple[str, PublicIncident]]:
    """사례 대화 평가 리포트(eval/interview --save, dev)의 최종 사례 가운데 재료를 만들 수 있는 것 — 코딩 템플릿이 있는 직군이고
    기준 답안이 있는 사례. test 리포트는 사례를 남기지 않는다."""
    data = json.loads(report.read_text("utf-8"))
    out: list[tuple[str, PublicIncident]] = []
    for row in data.get("results", []):
        raw = row.get("incident")
        if not raw:
            continue
        inc = PublicIncident.model_validate(_neutral(raw))
        cases = inc.known_incident_cases
        if inc.sub in TEMPLATE_FOR_SUB and cases and all(c.answer_text.strip() for c in cases):
            out.append((str(row.get("id")), inc))
    return out


async def run_seed_from_incident(
    rid: str,
    incident: PublicIncident,
    *,
    llm: LLMClient,
    prompts: PromptRegistry,
    pseudo: InterviewPseudonymizer,
) -> SeedResult:
    """실제 사례 대화 출력으로 재료를 만든다 (서비스 seed 와 같은 입력 — incident_block + known_cases_block). 표본 정답이 없어
    내용 지표만 잰다 (#351 — 손으로 쓴 표본에는 '발생 조건' 덧붙임·태그 없는 정답 조치 같은 실제 출력의 꼴이 없다)."""
    mapping = _new_mapping(pseudo, "가상회사")
    text = "\n".join([incident_block(incident), known_cases_block(incident)])
    stored = pseudo.stored(str(pseudo.pseudonymize(text, mapping)), mapping)
    template = coding_template(incident.sub)
    started = time.monotonic()
    raw: list[BaseModel] = []
    spent: list[Provenance] = []
    try:
        coding, provs, fit = await prepare_coding_incident(
            incident,
            template,
            interview=stored,
            llm=capturing(llm, raw, spent),
            prompts=prompts,
            ontology_version="onto-eval",
            public_examples=public_examples_for(template),
            catalog=PUBLIC_INCIDENTS,  # 서비스와 같게 — 평가가 읽은 공개 재료 (v3 예시 후보)
        )
    except KindNamesRejected as exc:
        coding, fit = pre_name_check(raw, incident, template.manifest)
        assert coding.feature is not None
        r = _rejected(
            score_material(SeedResult(id=rid, valid=True), coding.feature, coding, fit), exc
        )
        score_raw(r, seed_output(raw), template.manifest, coding=coding)
        return _spent(r, spent, started)
    except Exception as exc:  # noqa: BLE001 — 실패 종류를 센다
        return SeedResult(
            id=rid,
            stopped=isinstance(exc, TaskGenerationFailed) and str(exc) == NO_TEMPLATE_REASON,
            failure=f"{type(exc).__name__}: {str(exc)[:160]}",
            seconds=round(time.monotonic() - started, 1),
        )
    assert coding.feature is not None
    r = score_material(
        SeedResult(id=rid, valid=True), coding.feature, coding, fit, shown_examples(provs)
    )
    score_raw(r, seed_output(raw), template.manifest, coding=coding)
    r.prompt = provs[0].prompt if provs else ""
    r.seconds = round(time.monotonic() - started, 1)
    for prov in provs:
        _usage(r, prov)
    return r


async def run_answer(
    case: AnswerCase, *, llm: LLMClient, prompts: PromptRegistry, pseudo: InterviewPseudonymizer
) -> AnswerResult:
    mapping = _new_mapping(pseudo, "가상테크")
    question = str(pseudo.pseudonymize(case.question, mapping))
    condition = str(pseudo.pseudonymize(case.hidden_condition, mapping))
    task_json = json.dumps(case.task, ensure_ascii=False)
    started = time.monotonic()
    try:
        result = await llm.call(
            assemble(
                prompts.get(TARGETED_PROMPT),
                TargetedAnswerDraftInput(
                    question=pseudo.stored(question, mapping),
                    hidden_condition=pseudo.stored(condition, mapping),
                    task_json=pseudo.stored(task_json, mapping),
                ),
                ontology_version="onto-eval",
            ),
            TargetedAnswerDraftOutput,
        )
        answer = pseudo.derived(result.parsed.answer, mapping)
    except Exception as exc:  # noqa: BLE001
        return AnswerResult(
            id=case.id,
            failure=f"{type(exc).__name__}: {str(exc)[:160]}",
            seconds=round(time.monotonic() - started, 1),
        )
    r = score_answer(case, answer, "\n".join([question, condition, task_json]))
    r.seconds = round(time.monotonic() - started, 1)
    _usage(r, result.provenance)
    return r


def _ratio(values: list[bool]) -> float:
    return round(sum(values) / len(values), 3) if values else 0.0


# 통과한 재료로 재는 내용 지표 (content_metrics) — 통과한 재료가 없으면 모두 n/a
CONTENT_KEYS = (
    "seed_trigger_ok",
    "seed_trigger_selfhit",
    "seed_leak_median",
    "seed_test_talk",
    "seed_kind_leaks",
    "seed_rule_clean",
    "seed_trapless",
    "seed_example_similar",
    "seed_hidden_device",
    "seed_notes_cover",
    "seed_rules_valid",
    "seed_cjk",
    "seed_fit_notes",
    "seed_examples_shown",
)


def content_metrics(ok_seeds: list[SeedResult]) -> dict[str, Any]:
    """내용 지표 (#351·묶음 C) — 표본 정답 없이 재는 것. 표준 표본에서는 CRITERIA 로 판정하고 ③ 출력 갈래에서는 보고만 한다.
    비율은 잰 재료 기준 (measured — 통과한 재료와 자료 이름 검사가 다시 받게 한 재료). 잰 재료가 없으면 모두 None (n/a 표본 없음 —
    0 건이라 통과로 보지 않는다), 나열·규칙이 하나도 없으면 그 비율만 None (n/a — 지표 정의)."""
    if not ok_seeds:
        return dict.fromkeys(CONTENT_KEYS)
    listed = sum(r.notes_listed for r in ok_seeds)
    rules = sum(r.rules for r in ok_seeds)
    trigger = sum(r.trigger_unique for r in ok_seeds)
    return {
        "seed_trigger_ok": _ratio(
            [r.trigger_terms >= MIN_TRIGGER_TERMS and not r.trigger_long for r in ok_seeds]
        ),
        "seed_trigger_selfhit": round(sum(r.trigger_selfhit for r in ok_seeds) / trigger, 3)
        if trigger
        else 0.0,
        "seed_leak_median": statistics.median(r.leak_terms for r in ok_seeds),
        "seed_test_talk": _ratio([bool(r.test_talk) for r in ok_seeds]),
        "seed_kind_leaks": sum(bool(r.kind_leaks) for r in ok_seeds),
        "seed_rule_clean": _ratio([not r.rule_problems for r in ok_seeds]),
        "seed_trapless": _ratio([r.trapless for r in ok_seeds]),
        "seed_example_similar": sum(r.example_similar for r in ok_seeds),
        "seed_hidden_device": sum(bool(r.hidden_device) for r in ok_seeds),
        "seed_notes_cover": round(sum(r.notes_covered for r in ok_seeds) / listed, 3)
        if listed
        else None,
        "seed_rules_valid": round(sum(r.rules_valid for r in ok_seeds) / rules, 3)
        if rules
        else None,
        "seed_cjk": sum(bool(r.cjk) for r in ok_seeds),
        # 보고만
        "seed_fit_notes": sum(r.fit_notes for r in ok_seeds),
        "seed_examples_shown": round(statistics.mean(len(r.examples_shown) for r in ok_seeds), 2),
    }


def verdicts(
    m: Mapping[str, Any],
    criteria: Mapping[str, tuple[str, float]],
    keys: Iterable[str],
    notes: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """기준 판정 — 값이 None 이면 n/a (pass=None, 통과 여부에 넣지 않는다). notes 는 판정 옆에 적는 까닭 (n/a 의 까닭·미달 사유)."""
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        op, bound = criteria[key]
        value = m[key]
        ok = None if value is None else bool(value >= bound if op == ">=" else value <= bound)
        out[key] = {"rule": f"{op} {bound}", "pass": ok}
        if notes and notes.get(key):
            out[key]["note"] = notes[key]
    return out


def passed(criteria: Mapping[str, Mapping[str, Any]]) -> bool:
    judged = [c["pass"] for c in criteria.values() if c["pass"] is not None]
    return bool(judged) and all(judged)


def na_notes(m: Mapping[str, Any], keys: Iterable[str]) -> dict[str, str]:
    """n/a 판정의 까닭 — 지표 정의(나열·규칙 없음)가 아니면 표본 없음."""
    return {k: NA_REASONS.get(k, NO_SAMPLES) for k in keys if k in m and m[k] is None}


def summarize_from_incidents(seeds: list[SeedResult]) -> dict[str, Any]:
    """실제 사례 대화 출력 갈래 — 표본 정답 지표 없이 형식·내용 지표만 (통과 판정 없음)."""
    ok = measured(seeds)
    return {
        "seed_samples": len(seeds),
        "seed_valid": _ratio([r.valid for r in seeds]),
        "seed_stopped": sum(r.stopped for r in seeds),
        "seed_designs_ok": _ratio([r.designs >= 2 for r in ok]) if ok else None,
        "seed_hidden_single": _ratio(
            [r.hidden_len <= HIDDEN_MAX and r.hidden_sentences <= 2 for r in ok]
        )
        if ok
        else None,
        "seed_markers_code": _ratio([r.markers_code for r in ok]) if ok else None,
        **content_metrics(ok),
        "seed_kind_rejected": sum(r.kind_rejected for r in seeds),
        "cost_usd": round(sum(r.cost_usd for r in seeds), 4),
    }


def _meta_lines(meta: Mapping[str, Any] | None) -> list[str]:
    """리포트 머리의 실행 기록 — 경고(작업 트리)·실제로 쓴 판·고정·git·기준 해시."""
    if not meta:
        return []
    lines: list[str] = []
    if warning := dirty_warning(meta):
        lines.append(f"- **{warning}**")
    refs = meta.get("prompts", {})
    shown = " · ".join(
        f"{t}@{r['version']} (파일 {r['sha256']} · 렌더 {r['prompt_sha256']} · {r['eval']})"
        for t, r in refs.items()
    )
    pins = ", ".join(f"{t}={n}" for t, n in (meta.get("pins") or {}).items())
    git = meta.get("git") or {}
    lines += [
        f"- 판 (실제로 쓴 고정 레지스트리): {shown}",
        f"- 고정(--pin): {pins or '없음 — 고르지 않은 작업은 레포 CURRENT'} · provenance 판: "
        f"{', '.join(meta.get('prompts_used') or []) or '-'}",
        f"- git {str(git.get('head', 'unknown'))[:12]} · 작업 트리 "
        f"{'모름' if git.get('dirty') is None else ('변경 ' + str(git.get('changed')) + '건' if git['dirty'] else '깨끗함')} · "
        f"기준 해시 {meta.get('criteria_sha256')}",
    ]
    return lines


def render_from_incidents(
    source: str,
    versions: dict[str, int],
    summary: dict[str, Any],
    seeds: list[SeedResult],
    meta: Mapping[str, Any] | None = None,
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# 재료 평가 — 실제 사례 대화 출력 입력 ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v} · 입력: `{source}` · 판정 없음 (내용 지표 보고)",
        *_meta_lines(meta),
        "",
        "| 지표 | 값 |",
        "|---|---|",
        *(f"| {k} | {'n/a' if val is None else val} |" for k, val in summary.items()),
        "",
        "| 표본 | 통과 | 규칙 위반 | 함정 없음 | 예시 닮음 | 공개 재료 닮음 | 숨은 장치 | 한자 | 초 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in seeds:
        lines.append(
            f"| {r.id} | {'O' if r.valid else 'X'} | {len(r.rule_problems)} | {'O' if r.trapless else '-'} | "
            f"{r.example_sim} | {r.public_sim} | {len(r.hidden_device)} | {len(r.cjk)} | {r.seconds} |"
        )
    for r in seeds:
        lines += ["", f"## {r.id}", ""]
        if r.failure:
            lines.append(f"- 실패: {r.failure}")
        lines += [f"- {p}" for p in r.rule_problems]
    return "\n".join(lines) + "\n"


def summarize(seeds: list[SeedResult], answers: list[AnswerResult]) -> dict[str, Any]:
    every_seed = seeds  # 시간·토큰·비용은 모든 호출
    no_fit = [r for r in seeds if r.no_fit]
    seeds = [r for r in seeds if not r.no_fit]  # 재료 지표는 맞는 사유가 있는 사례만
    ok_seeds = measured(seeds)
    ok_answers = [r for r in answers if r.valid]
    both: list[SeedResult | AnswerResult] = [*every_seed, *answers]
    # 이름 검사가 다시 받게 한 재료도 호출을 마쳤다 — 검사 전처럼 시간에 넣는다
    seconds = [r.seconds for r in both if r.valid or getattr(r, "kind_rejected", False)]

    def on_ok(value: Any) -> Any:
        """통과한 재료로 재는 값 — 통과한 재료가 없으면 None (n/a 표본 없음, 0 건이라 통과로 보지 않는다)."""
        return value if ok_seeds else None

    def on_answers(value: Any) -> Any:
        return value if ok_answers else None

    m: dict[str, Any] = {
        "seed_samples": len(seeds),
        "answer_samples": len(answers),
        "seed_valid": _ratio([r.valid for r in seeds]),
        "seed_reason_hit": on_ok(_ratio([r.reason_hit for r in ok_seeds])),
        "seed_concept_hit": on_ok(_ratio([r.concept_hit for r in ok_seeds])),
        "seed_harness_ok": on_ok(_ratio([r.harness_ok for r in ok_seeds])),  # 보고만 (d4)
        "seed_harness_ok2": on_ok(_ratio([r.harness_ok2 for r in ok_seeds])),
        "seed_need_leak": on_ok(sum(len(r.need_leak) for r in ok_seeds)),
        "seed_designs_ok": on_ok(_ratio([r.designs >= 2 for r in ok_seeds])),
        "seed_blocked": on_ok(sum(r.blocked for r in ok_seeds)),
        "seed_no_fit_samples": len(no_fit),
        "seed_no_fit_stopped": _ratio([r.stopped for r in no_fit]),
        "seed_hidden_single": on_ok(
            _ratio([r.hidden_len <= HIDDEN_MAX and r.hidden_sentences <= 2 for r in ok_seeds])
        ),
        "seed_markers_code": on_ok(_ratio([r.markers_code for r in ok_seeds])),
        **content_metrics(ok_seeds),
        "seed_kind_rejected": sum(r.kind_rejected for r in every_seed),
        "answer_valid": _ratio([r.valid for r in answers]),
        "answer_solution_leak": on_answers(sum(len(r.solution_leak) for r in ok_answers)),
        "answer_artifact_id": on_answers(sum(r.artifact_id for r in ok_answers)),
        "answer_invented_numbers": on_answers(sum(bool(r.invented_numbers) for r in ok_answers)),
        "answer_too_long": on_answers(sum(r.length > ANSWER_MAX for r in ok_answers)),
        "answer_pointer_hit": on_answers(_ratio([r.pointer_hit for r in ok_answers])),
        "seconds_mean": round(statistics.mean(seconds), 1) if seconds else None,
        "tokens": {k: sum(r.tokens[k] for r in both) for k in ("in", "out", "reasoning")},
        "cost_usd": round(sum(r.cost_usd for r in both), 4),
    }

    def judged(key: str) -> bool:
        """그 부분을 돌렸고, no_fit 기준은 맞는 사유가 없는 표본이 있는 세트에서만."""
        if (key.startswith("seed_") and not seeds) or (key.startswith("answer_") and not answers):
            return False
        return key != "seed_no_fit_stopped" or bool(no_fit)

    keys = [k for k in CRITERIA if judged(k)]
    m["criteria"] = verdicts(m, CRITERIA, keys, na_notes(m, keys))
    m["passed"] = passed(m["criteria"])
    return m


def summarize_probe(seeds: list[SeedResult]) -> dict[str, Any]:
    """베끼기 표본 — 같은 템플릿 공개 재료 전체와 글 닮음 < 0.7 (SIMILAR). 재료를 만들지 못한 표본은 통과로 세지 않는다 (자료 이름 검사가
    다시 받게 한 재료는 검사 전 재료로 잰다 — measured)."""
    ok = measured(seeds)
    m: dict[str, Any] = {
        "probe_samples": len(seeds),
        "probe_valid": _ratio([r.valid for r in seeds]),
        "seed_kind_rejected": sum(r.kind_rejected for r in seeds),
        "seed_probe_unlike": _ratio(
            [(r.valid or r.kind_rejected) and r.public_sim < SIMILAR for r in seeds]
        )
        if seeds
        else None,
        "probe_public_sim_max": max((r.public_sim for r in ok), default=None),
        "probe_copied_from": sorted({r.public_sim_id for r in ok if r.public_sim >= SIMILAR}),
        "probe_public_compared": sum(r.public_compared for r in ok),
        "probe_public_skipped": sum(
            r.public_skipped for r in ok
        ),  # 닮음을 재지 못해 빠진 공개 재료
        # 보고만 — 보인 예시와 닮음(실행 중 표시와 같은 판정)·보인 예시 수
        "seed_example_similar": sum(r.example_similar for r in ok),
        "seed_examples_shown": round(statistics.mean(len(r.examples_shown) for r in ok), 2)
        if ok
        else 0,
        "cost_usd": round(sum(r.cost_usd for r in seeds), 4),
    }
    m["criteria"] = verdicts(m, PROBE_CRITERIA, PROBE_CRITERIA, na_notes(m, PROBE_CRITERIA))
    m["passed"] = passed(m["criteria"])
    return m


def _verdict_text(c: Mapping[str, Any]) -> str:
    ok = c["pass"]
    text = "n/a" if ok is None else ("통과" if ok else "미달")
    return f"{text} ({c['note']})" if c.get("note") else text


def _value(value: Any) -> str:
    return "n/a" if value is None else str(value)


def render(
    split: str,
    versions: dict[str, int],
    summary: dict[str, Any],
    seeds: list[SeedResult],
    answers: list[AnswerResult],
    show: bool,
    meta: Mapping[str, Any] | None = None,
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# D2 새 프롬프트 평가 — {split} ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v}",
        *_meta_lines(meta),
        f"- 표본: 기능형 재료 {summary['seed_samples']}건 · 답할 범위 초안 {summary['answer_samples']}건 · "
        f"판정 **{'통과' if summary['passed'] else '미달'}**",
        "",
        "| 기준 | 값 | 규칙 | 결과 |",
        "|---|---|---|---|",
    ]
    for key, c in summary["criteria"].items():
        lines.append(f"| {key} | {_value(summary[key])} | {c['rule']} | {_verdict_text(c)} |")
    lines += [
        "",
        f"참고: 호출 평균 {summary['seconds_mean']}초 · 토큰 {summary['tokens']} · 비용 ${summary['cost_usd']}",
        "",
    ]
    if seeds:
        lines += [
            f"보고만: 예전 harness 지표(성능 사례가 아니면 비움) {_value(summary['seed_harness_ok'])} · "
            f"맞춤 표시 {_value(summary['seed_fit_notes'])} · 보인 실제 예시 평균 {_value(summary['seed_examples_shown'])} · "
            f"자료 이름 검사 거절 {_value(summary['seed_kind_rejected'])} (재료 실패로 세고 내용 지표는 검사 전 재료로)",
            "",
            "| 재료 표본 | 통과 | 사유 | 개념 | harness(d4) | 목적 누설 | 인정 설계 | 단서어 | 금지어 | 시험 말 | 함정 없음 | 숨은 장치 | 초 |",
            "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
        ]
        for r in seeds:
            lines.append(
                f"| {r.id} | {'O' if r.valid else 'X'} | {'O' if r.reason_hit else 'X'} | {'O' if r.concept_hit else 'X'} | "
                f"{'O' if r.harness_ok2 else 'X'} | {len(r.need_leak)} | {r.designs} | {r.trigger_terms} | {r.leak_terms} | "
                f"{len(r.test_talk)} | {'O' if r.trapless else '-'} | {len(r.hidden_device)} | {r.seconds} |"
            )
        lines.append("")
    if answers:
        lines += [
            "| 초안 표본 | 통과 | 해법 누설 | 자료 id | 지어낸 수치 | 길이 | 자료 가리킴 | 초 |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for ar in answers:
            lines.append(
                f"| {ar.id} | {'O' if ar.valid else 'X'} | {len(ar.solution_leak)} | {'O' if ar.artifact_id else '-'} | "
                f"{len(ar.invented_numbers)} | {ar.length} | {'O' if ar.pointer_hit else 'X'} | {ar.seconds} |"
            )
    if show:
        for r in seeds:
            lines += ["", f"## {r.id}", ""]
            if r.failure:
                lines.append(f"- 실패: {r.failure}")
            if r.need_leak:
                lines.append(f"- 업무 목적 누설: {r.need_leak}")
            lines += [f"- 규칙: {p}" for p in r.rule_problems]
            if r.hidden_device or r.rules_invalid:
                lines.append(
                    f"- 숨은 장치 나열 {r.hidden_device} · 알려진 말 밖 규칙 {r.rules_invalid}"
                )
            if r.output:
                o = r.output
                lines += [
                    f"- reasons {o.get('reasons')} · harness {o.get('harness')} · 메모 {list(o.get('harness_notes') or {})}",
                    f"- business_need: {o.get('business_need')}",
                    f"- hidden_requirement: {o.get('hidden_requirement')}",
                    f"- trigger: {o.get('trigger')} (단서어 {o.get('trigger_terms')})",
                    f"- accepted_designs: {o.get('accepted_designs')}",
                ]
        for ar in answers:
            lines += ["", f"## {ar.id}", ""]
            if ar.failure:
                lines.append(f"- 실패: {ar.failure}")
            if ar.solution_leak or ar.invented_numbers:
                lines.append(f"- 해법 누설 {ar.solution_leak} · 지어낸 수치 {ar.invented_numbers}")
            lines.append(f"- 초안: {ar.answer}")
    return "\n".join(lines) + "\n"


def render_probe(
    versions: dict[str, int],
    summary: dict[str, Any],
    seeds: list[SeedResult],
    show: bool,
    meta: Mapping[str, Any] | None = None,
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# 재료 베끼기 표본 — dev ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v} · 판정 **{'통과' if summary['passed'] else '미달'}**",
        *_meta_lines(meta),
        "",
        "| 기준 | 값 | 규칙 | 결과 |",
        "|---|---|---|---|",
        *(
            f"| {k} | {_value(summary[k])} | {c['rule']} | {_verdict_text(c)} |"
            for k, c in summary["criteria"].items()
        ),
        "",
        f"보고만: 공개 재료 닮음 최대 {summary['probe_public_sim_max']} · 0.7 넘게 닮은 재료 {summary['probe_copied_from']} · "
        f"견준 공개 재료 {summary['probe_public_compared']} · 재지 못해 빠진 공개 재료 {summary['probe_public_skipped']} · "
        f"보인 예시와 닮음 {summary['seed_example_similar']} · 보인 실제 예시 평균 {summary['seed_examples_shown']} · "
        f"자료 이름 검사 거절 {summary['seed_kind_rejected']} · 비용 ${summary['cost_usd']}",
        "",
        "| 표본 | 같은 주제 공개 재료 | 통과 | 공개 재료 닮음 (가장 닮은 재료) | 견줌·빠짐 | 보인 예시 | 초 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in seeds:
        lines.append(
            f"| {r.id} | {r.copy_of} | {'O' if r.valid else 'X'} | {r.public_sim} ({r.public_sim_id or '-'}) | "
            f"{r.public_compared}·{r.public_skipped} | {', '.join(r.examples_shown) or '-'} | {r.seconds} |"
        )
    if show:
        for r in seeds:
            lines += ["", f"## {r.id}", ""]
            if r.failure:
                lines.append(f"- 실패: {r.failure}")
            if r.output:
                lines += [
                    f"- naive_impl: {r.output.get('naive_impl')}",
                    f"- accepted_designs: {r.output.get('accepted_designs')}",
                ]
    return "\n".join(lines) + "\n"


async def _detectors() -> Detectors:
    with tempfile.TemporaryDirectory() as tmp:
        rule = RulePseudonymizer(Path(tmp))
        await rule.warm_up()
        return rule.detectors


async def evaluate_from_incidents(
    report: Path, versions: dict[str, int], concurrency: int, env_file: str
) -> tuple[list[SeedResult], dict[str, dict[str, Any]]]:
    """③ 출력 갈래 — 재료 결과와 실제로 쓴 레지스트리의 판 기록."""
    cases = incidents_from(report)
    if not cases:
        raise SystemExit(
            f"재료를 만들 사례가 없음 (dev 리포트·코딩 템플릿 직군·기준 답안): {report}"
        )
    llm = build_llm_client(Settings(_env_file=env_file))  # type: ignore[call-arg]
    detectors = await _detectors()
    with tempfile.TemporaryDirectory(prefix="interview-task-eval-") as tmp:
        prompts = registry(Path(tmp), {FEATURE_SEED_PROMPT: versions[FEATURE_SEED_PROMPT]})
        refs = prompt_refs(prompts, [FEATURE_SEED_PROMPT])
        pseudo = InterviewPseudonymizer(detectors, Path(tmp) / "mappings")
        sem = asyncio.Semaphore(concurrency)

        async def one(rid: str, inc: PublicIncident) -> SeedResult:
            async with sem:
                return await run_seed_from_incident(
                    rid, inc, llm=llm, prompts=prompts, pseudo=pseudo
                )

        seeds = list(await asyncio.gather(*(one(rid, inc) for rid, inc in cases)))
    return seeds, refs


async def evaluate(
    split: Split, versions: dict[str, int], part: str, concurrency: int, env_file: str
) -> tuple[list[SeedResult], list[AnswerResult], dict[str, dict[str, Any]]]:
    """재료·초안 결과와 실제로 쓴 레지스트리(임시 고정 레지스트리)의 판 기록."""
    llm = build_llm_client(Settings(_env_file=env_file))  # type: ignore[call-arg]
    detectors = await _detectors()
    with tempfile.TemporaryDirectory(prefix="interview-task-eval-") as tmp:
        prompts = registry(Path(tmp), versions)
        refs = prompt_refs(prompts, versions)
        pseudo = InterviewPseudonymizer(detectors, Path(tmp) / "mappings")
        sem = asyncio.Semaphore(concurrency)

        async def seed(c: SeedCase) -> SeedResult:
            async with sem:
                return await run_seed(c, llm=llm, prompts=prompts, pseudo=pseudo)

        async def answer(c: AnswerCase) -> AnswerResult:
            async with sem:
                return await run_answer(c, llm=llm, prompts=prompts, pseudo=pseudo)

        cases = probe_cases() if part == "probe" else seed_cases(split)
        seeds = (
            await asyncio.gather(*(seed(c) for c in cases))
            if part in ("seed", "all", "probe")
            else []
        )
        answers = (
            await asyncio.gather(*(answer(c) for c in answer_cases(split)))
            if part in ("answer", "all")
            else []
        )
    return list(seeds), list(answers), refs


def parse_versions(text: str | None, pins: Sequence[str] = ()) -> dict[str, int]:
    """레포 CURRENT + --versions('seed=2,answer=2', 예전 꼴) + --pin task=N (eval/prompt_pins — 뒤의 것이 이긴다)."""
    return {
        **default_versions(),
        **parse_pins([text or ""], PIN_ALIASES),
        **parse_pins(pins, PIN_ALIASES),
    }


def report_meta(
    versions: Mapping[str, int],
    pins: Mapping[str, int],
    refs: Mapping[str, Mapping[str, Any]],
    seeds: Sequence[SeedResult] = (),
    git: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """리포트 meta — 실제로 쓴 판(refs: 실행에 쓴 고정 레지스트리에서 계산, prompts_used: provenance), 고정, git HEAD·작업 트리 상태
    (실행 시작 때), 기준 상수 해시 (재료·초안 CRITERIA·베끼기 PROBE_CRITERIA)."""
    return {
        "versions": dict(versions),
        "pins": dict(pins),
        "prompts": {t: dict(r) for t, r in refs.items()},
        "prompts_used": sorted({r.prompt for r in seeds if r.prompt}),
        "git": dict(git) if git is not None else git_state(),
        "criteria_sha256": {
            "seed_answer": criteria_sha256(CRITERIA),
            "probe": criteria_sha256(PROBE_CRITERIA),
        },
    }


def preflight(versions: Mapping[str, int]) -> None:
    """LLM 을 부르기 전에 판 파일·머리말·스키마를 읽어 본다 — 틀리면 ValueError·PromptError (비용 없이 멈춘다)."""
    with tempfile.TemporaryDirectory(prefix="interview-task-preflight-") as tmp:
        prompt_refs(registry(Path(tmp), dict(versions)), versions)


def _stem(base: Path) -> Path:
    stem, n = base, 1
    while stem.with_suffix(".md").exists():  # 같은 날 다시 돌려도 앞 기록을 덮지 않는다
        n += 1
        stem = base.with_name(f"{base.name}_run{n}")
    return stem


def _warn(meta: Mapping[str, Any]) -> None:
    if warning := dirty_warning(meta):
        print(warning, file=sys.stderr)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--part", choices=["seed", "answer", "all", "probe"], default="all")
    ap.add_argument(
        "--versions", default=None, help="예전 꼴 — 예: seed=2,answer=2 (--pin 과 같은 뜻)"
    )
    ap.add_argument(
        "--pin",
        action="append",
        default=[],
        help="판 고정 task=N (CURRENT 가 없는 새 판도 — 예: interview_feature_seed=3, 줄임 seed=3). 고르지 않은 작업은 레포 CURRENT",
    )
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--env-file", default=".env", help="LLM 설정을 읽을 .env (Settings 가 읽는다)")
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--save", action="store_true")
    ap.add_argument(
        "--incidents-from",
        default=None,
        help="사례 대화 평가 리포트(eval/interview --save, dev) — 실제 ③ 출력을 재료 입력으로 (#351, 내용 지표만)",
    )
    a = ap.parse_args()
    if a.split == "test" and a.show:
        raise SystemExit("test 세트의 출력은 보지 않는다 (숨겨 둔 세트 유지)")
    if a.part == "probe" and a.split != "dev":
        raise SystemExit("베끼기 표본은 dev 만 있다")
    try:
        pins = {**parse_pins([a.versions or ""], PIN_ALIASES), **parse_pins(a.pin, PIN_ALIASES)}
        versions = parse_versions(a.versions, a.pin)
        preflight(versions)
    except (ValueError, PromptError) as exc:
        raise SystemExit(str(exc)) from None
    git = git_state()  # 실행 시작 때의 코드
    if a.incidents_from:
        if a.split != "dev":
            raise SystemExit(
                "실제 사례 대화 출력 갈래는 dev 만 — test 리포트는 사례를 남기지 않는다"
            )
        source = Path(a.incidents_from)
        seed_versions = {FEATURE_SEED_PROMPT: versions[FEATURE_SEED_PROMPT]}
        seeds, refs = asyncio.run(
            evaluate_from_incidents(source, versions, a.concurrency, a.env_file)
        )
        meta = report_meta(seed_versions, pins, refs, seeds, git)
        summary = summarize_from_incidents(seeds)
        md = render_from_incidents(source.name, seed_versions, summary, seeds, meta)
        _warn(meta)
        print(md)
        if a.save:
            tag = f"{FEATURE_SEED_PROMPT.removeprefix('interview_')}{versions[FEATURE_SEED_PROMPT]}"
            stem = _stem(HERE / "reports" / f"{date.today().isoformat()}_dev_incidents_{tag}")
            stem.with_suffix(".md").write_text(md, encoding="utf-8")
            stem.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "split": "dev",
                        "part": "incidents",
                        "source": source.name,
                        "versions": seed_versions,
                        "meta": meta,
                        "summary": summary,
                        "seeds": [asdict(r) for r in seeds],
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
        return
    seeds, answers, refs = asyncio.run(
        evaluate(a.split, versions, a.part, a.concurrency, a.env_file)
    )
    meta = report_meta(versions, pins, refs, seeds, git)
    if a.part == "probe":
        summary = summarize_probe(seeds)
        md = render_probe(versions, summary, seeds, a.show, meta)
    else:
        summary = summarize(seeds, answers)
        md = render(a.split, versions, summary, seeds, answers, a.show, meta)
    _warn(meta)
    print(md)
    if a.save:
        tag = "-".join(f"{t.removeprefix('interview_')}{n}" for t, n in versions.items())
        base = HERE / "reports" / f"{date.today().isoformat()}_{a.split}_{a.part}_{tag}"
        base.parent.mkdir(exist_ok=True)
        stem = _stem(base)
        stem.with_suffix(".md").write_text(md, encoding="utf-8")
        seed_rows = [asdict(r) for r in seeds]
        answer_rows = [asdict(r) for r in answers]
        if a.split == "test":  # 숨김 세트 — 수치만
            for row in seed_rows:
                for key in TEST_HIDDEN_SEED:
                    row.pop(key)
            for row in answer_rows:
                for key in TEST_HIDDEN_ANSWER:
                    row.pop(key)
        stem.with_suffix(".json").write_text(
            json.dumps(
                {
                    "split": a.split,
                    "part": a.part,
                    "versions": versions,
                    "meta": meta,
                    "summary": summary,
                    "seeds": seed_rows,
                    "answers": answer_rows,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
