"""D2 새 프롬프트 평가 (#266) — interview_feature_seed · interview_targeted_answer. 실제 LLM 호출 (비용 발생, 입력은 전부 가상).

1) 기능형 재료: 표본 사례(가상 이름 포함 원문)를 실제 탐지기로 가명화해 확인된 사례·기준 답안을 만들고, 서비스와 같은 함수
   (`prepare_coding_incident` — 템플릿 실패 사유·실행 조건 대조 포함)로 재료를 만든다.
2) 답할 범위 초안: 서비스와 같은 입력(가명화한 질문·짚은 조건·과제 글)으로 초안을 받고 저장 전 검사(derived)를 거친다.
표본마다 한 번씩 부른다 (첫 응답의 질 — 서비스는 실패하면 담당자가 다시 누르고, 초안은 자료 id·기준 답안 복사면 한 번 더 받는다).

지표 (정답은 표본에 심은 값, samples.py)
- seed_valid         재료가 서비스 검사를 통과한 비율 (형식·템플릿 실패 사유·실행 조건)
- seed_reason_hit    심은 실패 사유가 하나 이상 들어간 비율 (통과한 재료 중)
- seed_concept_hit   숨은 요구에 심은 개념이 들어간 비율
- seed_harness_ok    성능 사례가 아니면 실행 조건(harness)을 비웠는가 (프롬프트 규칙)
- seed_need_leak     업무 목적(business_need)에 원인·해법 낱말이 나온 수 — 지원자에게 보이는 상황의 재료다
- seed_designs_ok    인정 설계가 2개 이상인 비율
- seed_blocked       회사 사례 등록을 막는 연락처·링크가 생긴 수
- seed_no_fit_stopped  템플릿 실패 사유 중 맞는 것이 없는 사례(no_fit)에서 재료를 만들지 않고 '시험할 수 없는 사례' 로 멈춘 비율 (#338 v2)
- seed_hidden_single   숨은 요구가 조건 하나 꼴인 비율 — 250자 이하·두 문장 이하 (통과한 재료 중)
- seed_markers_code    정답 장치 표지가 하나 이상이고 모두 코드 꼴인 비율 (서비스가 문장 표지를 뺀 기록이 없음 — #337 규칙)
  no_fit 사례는 seed_valid 등 나머지 재료 지표에 넣지 않는다 (재료가 없어야 맞다).
- 내용 지표 (#351, 보고만 — 통과 기준은 재료 프롬프트 새 판 평가 전에 정한다). 실행 중 표시와 같은 함수(spec/material_rules):
  seed_rule_clean      README 재료 칸 규칙을 어긴 곳이 없는 비율 (단서어 개수·길이·겹침, 자료 종류 금지어, 시험 설계 말 …)
  seed_trapless        허용 설계에 함정 문장이 하나도 없는 비율 — 빌드 함정 관문(⑪)이 돌지 않는다
  seed_example_similar 재료 예시(seed_examples)와 크게 닮은 수 (흔한 구현·허용 설계 0.7 이상 또는 표지 모두 같음)
  seed_cjk             한자가 섞인 재료 수
- answer_valid       초안이 형식·저장 전 검사를 통과한 비율
- answer_solution_leak  해법 낱말이 초안에 나온 수
- answer_artifact_id    내부 자료 id(a1…)를 쓴 수 (서비스는 다시 받는다)
- answer_invented_numbers  입력에 없는 숫자를 쓴 수
- answer_too_long     300자를 넘은 수 (프롬프트는 250자 이내)
- answer_pointer_hit  관련 자료 제목을 가리킨 비율

통과 기준은 실행 전에 정했다 (CRITERIA). dev 로 맞추고 test 는 사람이 정한 때 한 번만 — test 는 출력·실패 내용을 보지 않는다.

사용 (.env 를 Settings 가 읽는다 — 셸로 열지 않는다):
  uv run python -m eval.interview_task.run_eval --split dev --show --save --env-file /path/to/.env
  uv run python -m eval.interview_task.run_eval --split test --save --env-file /path/to/.env
  # 실제 사례 대화 출력(eval/interview --save 의 results[].incident, dev 만)을 재료 입력으로 — 손으로 쓴 표본에는 실제 ③ 출력의
  # 꼴(증상의 '발생 조건', 태그 없는 정답 조치)이 없다 (#351). 표본 정답이 없어 내용 지표만 잰다
  uv run python -m eval.interview_task.run_eval --split dev --incidents-from eval/interview/reports/<리포트>.json --save
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import shutil
import statistics
import tempfile
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from eval.interview_task.samples import AnswerCase, SeedCase, Split, answer_cases, seed_cases
from task_spec.config import Settings
from task_spec.interview.approval import blocked_findings
from task_spec.interview.task import (
    FEATURE_SEED_PROMPT,
    FLAG_SEED_FIT,
    NO_TEMPLATE_REASON,
    TARGETED_PROMPT,
    TaskGenerationFailed,
    coding_template,
    mentions_artifact_id,
    prepare_coding_incident,
    seed_example_incidents,
    seed_examples,
)
from task_spec.interview.text import numbers
from task_spec.llm import LLMClient
from task_spec.llm.factory import build_llm_client
from task_spec.nodes.pseudonymize import InterviewPseudonymizer, RulePseudonymizer
from task_spec.nodes.pseudonymize.detectors import TOKEN_RE
from task_spec.nodes.pseudonymize.engine import Detectors, RunMapping
from task_spec.prompting import PromptRegistry, assemble
from task_spec.schemas import FeatureSeed, Provenance, PublicIncident
from task_spec.schemas.interview_answer import TargetedAnswerDraftInput, TargetedAnswerDraftOutput
from task_spec.schemas.interview_case import KnownIncidentCase
from task_spec.spec.company_incidents import new_incident_id
from task_spec.spec.incidents import incident_block, known_cases_block, load_incidents
from task_spec.spec.material_rules import (
    cjk_fields,
    example_similarity,
    material_problems,
    trapless,
)
from task_spec.starter.templates import TEMPLATE_FOR_SUB

HERE = Path(__file__).parent
REPO = HERE.parents[1]
DEFAULT_VERSIONS = {FEATURE_SEED_PROMPT: 1, TARGETED_PROMPT: 1}
PUBLIC_INCIDENTS = load_incidents(REPO / "incidents" / "public_v1")
CRITERIA: dict[str, tuple[str, float]] = {
    "seed_valid": (">=", 0.8),
    "seed_reason_hit": (">=", 0.8),
    "seed_concept_hit": (">=", 0.8),
    "seed_harness_ok": (">=", 0.8),
    "seed_need_leak": ("<=", 0),
    "seed_designs_ok": (">=", 0.8),
    "seed_blocked": ("<=", 0),
    # #338 v2 (2026-11-29, 실행 전에 정함) — 다른 재료 지표와 같은 0.8
    "seed_no_fit_stopped": (">=", 0.8),
    "seed_hidden_single": (">=", 0.8),
    "seed_markers_code": (">=", 0.8),
    "answer_valid": (">=", 0.9),
    "answer_solution_leak": ("<=", 0),
    "answer_artifact_id": ("<=", 1),
    "answer_invented_numbers": ("<=", 1),
    "answer_too_long": ("<=", 1),
    "answer_pointer_hit": (">=", 0.6),
}
ANSWER_MAX = 300
HIDDEN_MAX = 250  # 조건 하나 꼴 — 공개 재료 숨은 요구는 57~129자, 운영 회사 재료 2건은 445·459자 (2026-11-27)
_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
MARKER_DROPPED = (
    FLAG_SEED_FIT + "정답 장치 표지"
)  # 서비스가 코드 꼴이 아닌 표지를 뺀 표시 (interview.task.fit_seed_to_template)
_ARTIFACT_ID = re.compile(r"(?<![A-Za-z0-9])[aA][0-9]+(?![A-Za-z0-9])")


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


# ---------------------------------------------------------------- 채점 (LLM 없이 — 자기 검증 테스트가 부른다)
def sentences(text: str) -> int:
    return max(1, len(_SENTENCE_END.findall(text.strip())))


def score_material(
    r: SeedResult,
    seed: FeatureSeed,
    incident: PublicIncident,
    fit_notes: list[str] | None = None,
    examples: Sequence[PublicIncident] = (),
) -> SeedResult:
    """표본 정답 없이 재는 재료 지표 — 형식·등록·숨은 요구 꼴·표지 꼴과 내용 지표(#351)."""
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
    r = SeedResult(id=case.id, valid=True, no_fit=case.no_fit)
    r.reason_hit = bool(set(seed.reasons) & case.reasons)
    r.concept_hit = any(term in seed.hidden_requirement for term in case.concept)
    r.harness_ok = case.perf or not seed.harness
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
    """평가할 판을 CURRENT 로 둔 임시 프롬프트 루트 (레포의 CURRENT 는 건드리지 않는다)."""
    root = tmp / "prompts"
    for task, version in versions.items():
        src, dst = REPO / "prompts" / task, root / task
        dst.mkdir(parents=True)
        shutil.copy(src / f"v{version}.md", dst / f"v{version}.md")
        (dst / "CURRENT").write_text(f"v{version}\n")
    return PromptRegistry(root)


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
    try:
        coding, provs, fit = await prepare_coding_incident(
            incident,
            template,
            interview=text,
            llm=llm,
            prompts=prompts,
            ontology_version="onto-eval",
            # 서비스와 같은 예시 — 레포의 공개 사례 카탈로그 (interview.service: seed_examples(public_incidents, …))
            public_examples=seed_examples(PUBLIC_INCIDENTS, template),
        )
    except Exception as exc:  # noqa: BLE001 — 실패 종류를 센다 (형식·템플릿 대조·공급자)
        return SeedResult(
            id=case.id,
            no_fit=case.no_fit,
            stopped=isinstance(exc, TaskGenerationFailed) and str(exc) == NO_TEMPLATE_REASON,
            failure=f"{type(exc).__name__}: {str(exc)[:160]}",
            seconds=round(time.monotonic() - started, 1),
        )
    assert coding.feature is not None
    r = score_seed(
        case, coding.feature, coding, fit, seed_example_incidents(PUBLIC_INCIDENTS, template)
    )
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
    try:
        coding, provs, fit = await prepare_coding_incident(
            incident,
            template,
            interview=stored,
            llm=llm,
            prompts=prompts,
            ontology_version="onto-eval",
            public_examples=seed_examples(PUBLIC_INCIDENTS, template),
        )
    except Exception as exc:  # noqa: BLE001 — 실패 종류를 센다
        return SeedResult(
            id=rid,
            stopped=isinstance(exc, TaskGenerationFailed) and str(exc) == NO_TEMPLATE_REASON,
            failure=f"{type(exc).__name__}: {str(exc)[:160]}",
            seconds=round(time.monotonic() - started, 1),
        )
    assert coding.feature is not None
    r = score_material(
        SeedResult(id=rid, valid=True),
        coding.feature,
        coding,
        fit,
        seed_example_incidents(PUBLIC_INCIDENTS, template),
    )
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


def content_metrics(ok_seeds: list[SeedResult]) -> dict[str, Any]:
    """내용 지표 (#351, 보고만 — CRITERIA 밖)."""
    return {
        "seed_rule_clean": _ratio([not r.rule_problems for r in ok_seeds]),
        "seed_trapless": _ratio([r.trapless for r in ok_seeds]),
        "seed_example_similar": sum(r.example_similar for r in ok_seeds),
        "seed_cjk": sum(bool(r.cjk) for r in ok_seeds),
    }


def summarize_from_incidents(seeds: list[SeedResult]) -> dict[str, Any]:
    """실제 사례 대화 출력 갈래 — 표본 정답 지표 없이 형식·내용 지표만 (통과 판정 없음)."""
    ok = [r for r in seeds if r.valid]
    return {
        "seed_samples": len(seeds),
        "seed_valid": _ratio([r.valid for r in seeds]),
        "seed_stopped": sum(r.stopped for r in seeds),
        "seed_designs_ok": _ratio([r.designs >= 2 for r in ok]),
        "seed_hidden_single": _ratio(
            [r.hidden_len <= HIDDEN_MAX and r.hidden_sentences <= 2 for r in ok]
        ),
        "seed_markers_code": _ratio([r.markers_code for r in ok]),
        **content_metrics(ok),
        "cost_usd": round(sum(r.cost_usd for r in seeds), 4),
    }


def render_from_incidents(
    source: str, versions: dict[str, int], summary: dict[str, Any], seeds: list[SeedResult]
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# 재료 평가 — 실제 사례 대화 출력 입력 ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v} · 입력: `{source}` · 판정 없음 (내용 지표 보고)",
        "",
        "| 지표 | 값 |",
        "|---|---|",
        *(f"| {k} | {val} |" for k, val in summary.items()),
        "",
        "| 표본 | 통과 | 규칙 위반 | 함정 없음 | 예시 닮음 | 한자 | 초 |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in seeds:
        lines.append(
            f"| {r.id} | {'O' if r.valid else 'X'} | {len(r.rule_problems)} | {'O' if r.trapless else '-'} | "
            f"{r.example_sim} | {len(r.cjk)} | {r.seconds} |"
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
    ok_seeds = [r for r in seeds if r.valid]
    ok_answers = [r for r in answers if r.valid]
    both: list[SeedResult | AnswerResult] = [*every_seed, *answers]
    seconds = [r.seconds for r in both if r.valid]
    m: dict[str, Any] = {
        "seed_samples": len(seeds),
        "answer_samples": len(answers),
        "seed_valid": _ratio([r.valid for r in seeds]),
        "seed_reason_hit": _ratio([r.reason_hit for r in ok_seeds]),
        "seed_concept_hit": _ratio([r.concept_hit for r in ok_seeds]),
        "seed_harness_ok": _ratio([r.harness_ok for r in ok_seeds]),
        "seed_need_leak": sum(len(r.need_leak) for r in ok_seeds),
        "seed_designs_ok": _ratio([r.designs >= 2 for r in ok_seeds]),
        "seed_blocked": sum(r.blocked for r in ok_seeds),
        "seed_no_fit_samples": len(no_fit),
        "seed_no_fit_stopped": _ratio([r.stopped for r in no_fit]),
        "seed_hidden_single": _ratio(
            [r.hidden_len <= HIDDEN_MAX and r.hidden_sentences <= 2 for r in ok_seeds]
        ),
        "seed_markers_code": _ratio([r.markers_code for r in ok_seeds]),
        **content_metrics(ok_seeds),
        "answer_valid": _ratio([r.valid for r in answers]),
        "answer_solution_leak": sum(len(r.solution_leak) for r in ok_answers),
        "answer_artifact_id": sum(r.artifact_id for r in ok_answers),
        "answer_invented_numbers": sum(bool(r.invented_numbers) for r in ok_answers),
        "answer_too_long": sum(r.length > ANSWER_MAX for r in ok_answers),
        "answer_pointer_hit": _ratio([r.pointer_hit for r in ok_answers]),
        "seconds_mean": round(statistics.mean(seconds), 1) if seconds else None,
        "tokens": {k: sum(r.tokens[k] for r in both) for k in ("in", "out", "reasoning")},
        "cost_usd": round(sum(r.cost_usd for r in both), 4),
    }
    verdicts: dict[str, bool] = {}
    for key, (op, bound) in CRITERIA.items():
        if (key.startswith("seed_") and not seeds) or (key.startswith("answer_") and not answers):
            continue  # 그 부분을 돌리지 않음
        if key == "seed_no_fit_stopped" and not no_fit:
            continue  # 맞는 사유가 없는 표본이 없는 세트
        value = m[key]
        verdicts[key] = bool(value >= bound) if op == ">=" else bool(value <= bound)
    m["criteria"] = {
        k: {"rule": f"{CRITERIA[k][0]} {CRITERIA[k][1]}", "pass": v} for k, v in verdicts.items()
    }
    m["passed"] = bool(verdicts) and all(verdicts.values())
    return m


def render(
    split: str,
    versions: dict[str, int],
    summary: dict[str, Any],
    seeds: list[SeedResult],
    answers: list[AnswerResult],
    show: bool,
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# D2 새 프롬프트 평가 — {split} ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v}",
        f"- 표본: 기능형 재료 {summary['seed_samples']}건 · 답할 범위 초안 {summary['answer_samples']}건 · "
        f"판정 **{'통과' if summary['passed'] else '미달'}**",
        "",
        "| 기준 | 값 | 규칙 | 결과 |",
        "|---|---|---|---|",
    ]
    for key, c in summary["criteria"].items():
        lines.append(
            f"| {key} | {summary[key]} | {c['rule']} | {'통과' if c['pass'] else '미달'} |"
        )
    lines += [
        "",
        f"참고: 호출 평균 {summary['seconds_mean']}초 · 토큰 {summary['tokens']} · 비용 ${summary['cost_usd']}",
        "",
    ]
    if seeds:
        lines += [
            f"내용 지표(보고만, #351): 규칙 위반 없음 {summary['seed_rule_clean']} · 함정 없는 허용 설계 "
            f"{summary['seed_trapless']} · 예시와 크게 닮음 {summary['seed_example_similar']} · 한자 {summary['seed_cjk']}",
            "",
        ]
    if seeds:
        lines += [
            "| 재료 표본 | 통과 | 사유 | 개념 | harness | 목적 누설 | 인정 설계 | 등록 막힘 | 초 |",
            "|---|---|---|---|---|---|---|---|---|",
        ]
        for r in seeds:
            lines.append(
                f"| {r.id} | {'O' if r.valid else 'X'} | {'O' if r.reason_hit else 'X'} | {'O' if r.concept_hit else 'X'} | "
                f"{'O' if r.harness_ok else 'X'} | {len(r.need_leak)} | {r.designs} | {r.blocked} | {r.seconds} |"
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
            if r.output:
                o = r.output
                lines += [
                    f"- reasons {o.get('reasons')} · harness {o.get('harness')}",
                    f"- business_need: {o.get('business_need')}",
                    f"- hidden_requirement: {o.get('hidden_requirement')}",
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


async def evaluate_from_incidents(
    report: Path, versions: dict[str, int], concurrency: int, env_file: str
) -> list[SeedResult]:
    cases = incidents_from(report)
    if not cases:
        raise SystemExit(
            f"재료를 만들 사례가 없음 (dev 리포트·코딩 템플릿 직군·기준 답안): {report}"
        )
    llm = build_llm_client(Settings(_env_file=env_file))  # type: ignore[call-arg]
    with tempfile.TemporaryDirectory() as tmp:
        rule = RulePseudonymizer(Path(tmp))
        await rule.warm_up()
        detectors: Detectors = rule.detectors
    with tempfile.TemporaryDirectory(prefix="interview-task-eval-") as tmp:
        prompts = registry(Path(tmp), {FEATURE_SEED_PROMPT: versions[FEATURE_SEED_PROMPT]})
        pseudo = InterviewPseudonymizer(detectors, Path(tmp) / "mappings")
        sem = asyncio.Semaphore(concurrency)

        async def one(rid: str, inc: PublicIncident) -> SeedResult:
            async with sem:
                return await run_seed_from_incident(
                    rid, inc, llm=llm, prompts=prompts, pseudo=pseudo
                )

        return list(await asyncio.gather(*(one(rid, inc) for rid, inc in cases)))


async def evaluate(
    split: Split, versions: dict[str, int], part: str, concurrency: int, env_file: str
) -> tuple[list[SeedResult], list[AnswerResult]]:
    llm = build_llm_client(Settings(_env_file=env_file))  # type: ignore[call-arg]
    with tempfile.TemporaryDirectory() as tmp:
        rule = RulePseudonymizer(Path(tmp))
        await rule.warm_up()
        detectors: Detectors = rule.detectors
    with tempfile.TemporaryDirectory(prefix="interview-task-eval-") as tmp:
        prompts = registry(Path(tmp), versions)
        pseudo = InterviewPseudonymizer(detectors, Path(tmp) / "mappings")
        sem = asyncio.Semaphore(concurrency)

        async def seed(c: SeedCase) -> SeedResult:
            async with sem:
                return await run_seed(c, llm=llm, prompts=prompts, pseudo=pseudo)

        async def answer(c: AnswerCase) -> AnswerResult:
            async with sem:
                return await run_answer(c, llm=llm, prompts=prompts, pseudo=pseudo)

        seeds = (
            await asyncio.gather(*(seed(c) for c in seed_cases(split)))
            if part in ("seed", "all")
            else []
        )
        answers = (
            await asyncio.gather(*(answer(c) for c in answer_cases(split)))
            if part in ("answer", "all")
            else []
        )
    return list(seeds), list(answers)


def parse_versions(text: str | None) -> dict[str, int]:
    versions = dict(DEFAULT_VERSIONS)
    alias = {"seed": FEATURE_SEED_PROMPT, "answer": TARGETED_PROMPT}
    for part in (text or "").split(","):
        if part.strip():
            key, _, value = part.partition("=")
            versions[alias.get(key.strip(), key.strip())] = int(value)
    return versions


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument("--part", choices=["seed", "answer", "all"], default="all")
    ap.add_argument("--versions", default=None, help="예: seed=1,answer=1")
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
    versions = parse_versions(a.versions)
    if a.incidents_from:
        if a.split != "dev":
            raise SystemExit(
                "실제 사례 대화 출력 갈래는 dev 만 — test 리포트는 사례를 남기지 않는다"
            )
        source = Path(a.incidents_from)
        seeds = asyncio.run(evaluate_from_incidents(source, versions, a.concurrency, a.env_file))
        summary = summarize_from_incidents(seeds)
        md = render_from_incidents(source.name, versions, summary, seeds)
        print(md)
        if a.save:
            tag = f"{FEATURE_SEED_PROMPT.removeprefix('interview_')}{versions[FEATURE_SEED_PROMPT]}"
            stem = HERE / "reports" / f"{date.today().isoformat()}_dev_incidents_{tag}"
            n = 1
            while stem.with_suffix(".md").exists():
                n += 1
                stem = stem.with_name(f"{date.today().isoformat()}_dev_incidents_{tag}_run{n}")
            stem.with_suffix(".md").write_text(md, encoding="utf-8")
            stem.with_suffix(".json").write_text(
                json.dumps(
                    {
                        "split": "dev",
                        "part": "incidents",
                        "source": source.name,
                        "versions": {FEATURE_SEED_PROMPT: versions[FEATURE_SEED_PROMPT]},
                        "summary": summary,
                        "seeds": [asdict(r) for r in seeds],
                    },
                    ensure_ascii=False,
                    indent=1,
                ),
                encoding="utf-8",
            )
        return
    seeds, answers = asyncio.run(evaluate(a.split, versions, a.part, a.concurrency, a.env_file))
    summary = summarize(seeds, answers)
    md = render(a.split, versions, summary, seeds, answers, a.show)
    print(md)
    if a.save:
        tag = "-".join(f"{t.removeprefix('interview_')}{n}" for t, n in versions.items())
        base = HERE / "reports" / f"{date.today().isoformat()}_{a.split}_{a.part}_{tag}"
        base.parent.mkdir(exist_ok=True)
        stem, n = base, 1
        while stem.with_suffix(".md").exists():  # 같은 날 다시 돌려도 앞 기록을 덮지 않는다
            n += 1
            stem = base.with_name(f"{base.name}_run{n}")
        stem.with_suffix(".md").write_text(md, encoding="utf-8")
        seed_rows = [asdict(r) for r in seeds]
        answer_rows = [asdict(r) for r in answers]
        if a.split == "test":  # 숨김 세트 — 수치만
            for row in seed_rows:
                for key in ("failure", "need_leak", "output", "rule_problems", "cjk", "incident"):
                    row.pop(key)
            for row in answer_rows:
                for key in ("failure", "solution_leak", "invented_numbers", "answer"):
                    row.pop(key)
        stem.with_suffix(".json").write_text(
            json.dumps(
                {
                    "split": a.split,
                    "part": a.part,
                    "versions": versions,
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
