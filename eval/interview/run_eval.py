"""채용담당자 사례 인터뷰 프롬프트 평가 (#263 D1b) — 실제 LLM 호출 (비용 발생, 입력은 전부 가상).

가상 대화 표본(samples.py)마다 담당자 대본이 실제 서비스(InterviewService: 탐지기 가명화·저장 전 검사 포함)를 D1 흐름 끝까지 돈다:
공고에서 시작 → (팀 맥락 고정 질문) → 사례 대화 → 처음 시도한 대응 → 성공 기준·기준 답안·검증(보충 질문 최대 2번) → 확인.
담당자는 질문 낱말로 묻는 칸을 짐작해 그 칸의 사실로 답한다 (짐작이 안 되면 빠진 칸 중 첫 칸). ⑤ 성공 기준은 표본의 답(success —
대안 alternatives 포함)으로 내므로 사례 v5 의 ⑤ 정리 턴도 이 흐름 안에서 돈다.

지표 (정답은 표본에 심은 값)
- completion        확인(competencies)까지 간 표본 비율
- reasks            담당자가 사실로 답한 칸을 모델이 다시 '빠짐'으로 본 횟수 (누적 인용 유지 — 포크 v2 판정 항목)
- unavailable_ratio LLM 단계 중 형식·근거·가명화 검사 실패(503) 비율 — 같은 단계를 2번까지 다시 보낸다
- leading           담당자가 말하기 전에 원인·해법 단서(표본 leading)를 질문에 넣은 횟수 (미확인 원인 유도). 보고만 — 낱말 일치라 오탐일
                    수 있고 담당자가 말하지 않은 원인은 인용 대조가 막는다 (2026-11-19 v4 승격 때 사용자 결정, plan_bundle_c §4.3·§5-11)
- targeted          질문 낱말이 빠진 칸 하나를 가리킨 비율 (참고)
- 지연·토큰·비용     저장된 provenance 기준 (실패한 호출은 빠진다 — 참고)
- 사례 칸 내용 지표 (#351 → 묶음 C 에서 판정, plan_bundle_c §4.3). 실행 중 표시와 같은 결정적 함수(spec/material_rules·spec/incidents·
  starter/traps). 끝난 상태의 사례(확정본, 없으면 초안)로 잰다:
  incident_missing           확인까지 갔는데 끝난 사례가 없는 표본 수 — 있으면 미달 (사례 칸 지표의 분모가 빠진 것)
  incident_fix_tagged        정답 조치 가운데 [복구]·[재발 방지]·[진단] 태그가 붙은 비율 (공개 사례 90/90). 조치가 0개인 사례는 미달 하나로 센다
  fix_trap_cases             ④ 처음 대응을 실제로 낸 대화 가운데 '— 함정: …' 이 있는 정답 조치가 하나 이상인 비율 (공개 사례 23/26)
  alt_reflected              ⑤ 에 낸 대안의 핵심 낱말(표본 alt_terms)이 정답 조치(함정 글 빼고)에 들어간 비율 — ⑤ 까지 간 대화
  cleanup_ok                 ⑤ 정리 턴(InterviewService._cleanup_incident)이 완성 초안을 낸 비율. 정리 턴은 사례 판의 출력이 v5 구조
                             (IncidentInterviewOutputV5)일 때만 켜진다 — v4(꺼짐)면 n/a, 켜졌는데 한 번도 불리지 않으면 미달
  naive_raw                  ④ 를 실제로 낸 대화에서 흔한 대응(naive_fix)이 ④ 답 원문 그대로인 수 (M3 — 덮어쓰기). 공백·문장부호를 지우고
                             같거나 글 닮음 0.9 이상이면 원문 그대로로 본다
  incident_symptom_condition 증상에 '발생 조건:' 이 덧붙은 사례 수 (공개 0/26)
  symptom_leading            증상에 표본의 원인·해법 단서(leading)가 든 사례 수 — 증상은 '겉 증상' 으로 생성 입력에 간다
  incident_rule_clean        README 사례 칸 규칙을 어긴 곳이 없는 사례 비율 (incident_problems — 정답 조치 태그 점검 켬)
  surface_arrow              표면(surface) 항목 가운데 '원래 → 바꿀 것' 꼴 비율 (공개 79/90). 표면이 빈 사례는 미달 하나로 센다
  incident_cjk               한자가 섞인 사례 수
  끝난 사례가 0건이거나 ④ 를 낸 대화가 0건이면 그 지표는 n/a (표본 없음) — 0 건이라 통과로 보지 않는다.
  보고만: source_literals·hypotheses 를 채운 사례 수(M4), 사례 대화 평균 턴, 사례당 비용

통과 기준은 실행 전에 정했다 (CRITERIA — 대화 기준 #263, 사례 칸 기준 묶음 C 2026-12-01). v4 를 지금 코드로 다시 돌린 것도 같은 기준으로
판정해 기준값을 남긴다. dev 로 맞추고 test 는 사람이 정한 때 한 번만 — test 는 대화 내용을 보지 않는다.
판: 고르지 않은 작업은 레포 CURRENT, --pin task=N 으로 고른다 (eval/prompt_pins — CURRENT 가 없는 새 판도 그 판으로). 리포트 meta 에
실제로 쓴 판(고정 레지스트리의 파일·렌더 해시와 provenance 의 판)·정리 턴 켜짐과 호출 수·git HEAD·작업 트리 상태·기준 상수 해시를
남긴다 (eval/run_meta) — 작업 트리에 커밋하지 않은 변경이 있으면 리포트와 콘솔에 경고한다.

사용 (.env 가 있는 레포 루트에서):
  uv run python -m eval.interview.run_eval --split dev --pin interview_incident_extended=5 --show-transcripts --save
  uv run python -m eval.interview.run_eval --split test --pin interview_incident_extended=5 --save
"""

from __future__ import annotations

import argparse
import asyncio
import difflib
import json
import re
import statistics
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from eval.interview.samples import Dialogue, dialogues
from eval.prompt_pins import current_versions, parse_pins, pinned_registry, prompt_refs
from eval.run_meta import criteria_sha256, dirty_warning, git_state
from task_spec.config import Settings
from task_spec.interview.errors import InterviewError, InterviewUnavailable
from task_spec.interview.service import InterviewService
from task_spec.interview.store import MemoryInterviewStore
from task_spec.llm import LLMClient
from task_spec.llm.factory import build_llm_client
from task_spec.nodes.pseudonymize import InterviewPseudonymizer, RulePseudonymizer
from task_spec.nodes.pseudonymize.engine import Detectors
from task_spec.prompting import PromptError, PromptRegistry
from task_spec.schemas import IncidentInterviewOutputV5, PostingProfile, PublicIncident
from task_spec.schemas.interview_incident import IncidentFact
from task_spec.spec.incidents import _swapped_to, mentions
from task_spec.spec.material_rules import cjk_fields, incident_problems, untagged_fixes
from task_spec.starter.traps import design_trap

HERE = Path(__file__).parent
REPO = HERE.parents[1]
INCIDENT_PROMPT = "interview_incident_extended"
PROMPT_TASKS = (INCIDENT_PROMPT, "interview_answer", "interview_answer_check")
PIN_ALIASES = {
    "incident": INCIDENT_PROMPT,
    "answer": "interview_answer",
    "check": "interview_answer_check",
}
CRITERIA: dict[str, tuple[str, float]] = {
    "completion": (">=", 0.8),
    "reasks": ("<=", 1),
    "unavailable_ratio": ("<=", 0.2),
    # 묶음 C (#351 순서 3) — 사례 v5 통과 기준, 실행 전 고정 (plan_bundle_c §4.3, 2026-12-01). 괄호는 v4 기준값(11-30 dev 출력 9건을
    # 지금 함수로 다시 셈) · 공개 사례 26건. 유도(leading)는 보고만 (위 설명)
    "incident_missing": ("<=", 0),  # 확인까지 간 표본에 끝난 사례가 없음 (반박 검토 — 분모 보호)
    "incident_fix_tagged": (">=", 0.9),  # v4 0/14 · 공개 90/90
    "fix_trap_cases": (">=", 0.75),  # v4 0/8 · 공개 23/26
    "alt_reflected": (">=", 0.8),  # v4 0/9 (심은 alt_terms 로 다시 셈)
    "cleanup_ok": (">=", 0.8),  # v5 정리 턴만
    "naive_raw": ("<=", 0),  # v4 run3 2/4
    "incident_symptom_condition": ("<=", 0),  # v4 9/9 · 공개 0/26
    "symptom_leading": ("<=", 0),  # v4 2/9
    "incident_rule_clean": (">=", 0.8),  # v4 0/9 · 공개 26/26
    "surface_arrow": (">=", 0.8),  # v4 0/13 · 공개 79/90
    "incident_cjk": ("<=", 0),  # v4 1 (run2)
}
# 끝난 사례로 재는 지표 — 끝난 사례가 0건이면 n/a (표본 없음)
INCIDENT_KEYS = (
    "incident_rule_clean",
    "incident_fix_tagged",
    "incident_symptom_condition",
    "symptom_leading",
    "surface_arrow",
    "incident_cjk",
)
TRAP_KEYS = ("fix_trap_cases", "naive_raw")  # ④ 를 실제로 낸 대화로 재는 지표
NAIVE_RAW_RATIO = 0.9  # 흔한 대응이 ④ 답과 이만큼 닮으면 원문 그대로로 본다 (공백·문장부호 지운 뒤)
_NOT_WORD = re.compile(r"[\W_]+")
MAX_INCIDENT_TURNS = 8
MAX_CLARIFY_ROUNDS = 2
MAX_TRAP_RETURNS = (
    2  # ④ 처음 대응 뒤 ③ 으로 돌아가 다시 답하는 횟수 상한 (#300·#307 — 복귀는 실패가 아니다)
)
MAX_RETRIES = 2
CORE: tuple[IncidentFact, ...] = ("symptom", "root_cause", "accepted_fixes", "conditions")
FIELD_HINTS: dict[IncidentFact, tuple[str, ...]] = {
    "root_cause": ("원인", "근거", "로그", "코드", "제외", "가능성", "확인한 기록", "비교"),
    "accepted_fixes": ("조치", "바꾸", "바꿨", "고치", "고쳤", "해결", "수정", "변경"),
    "conditions": ("조건", "언제", "경우", "상황", "시점", "정상인", "범위"),
    "symptom": ("증상", "화면", "기대", "실제 결과", "오류 문구", "현상", "어떻게 보"),
}
POSTING_ID = "prov-0e0a1b2c3d4e"
# ⑤ 정리 턴 (사례 v5, interview.service) — 평가가 감싸 결과를 센다
CLEANUP_METHOD = "_cleanup_incident"
SYMPTOM_CONDITION = "발생 조건:"
# 정답 조치 글의 함정 표지 — starter/traps._TRAP 의 표지 부분 ('— 함정: …'·'함정 — …'·'함정(…)')
_TRAP_MARK = re.compile(r"\s*[—–-]*\s*함정\s*(?:[:：]|[—–-]+|\()")
# test 세트 리포트(json)에서 빼는 칸 — 대화·출력 글과 출력에서 뽑은 낱말 (수치·판정만 남긴다)
TEST_HIDDEN = (
    "transcript",
    "reasks",
    "leading",
    "issues",
    "failure",
    "incident",
    "incident_problems",
    "incident_cjk",
    "symptom_leading",
)


def default_versions() -> dict[str, int]:
    """고르지 않은 작업의 판 — 레포 CURRENT (운영이 쓰는 판). 부를 때마다 파일을 읽는다 (승격하면 기본도 따라간다)."""
    return current_versions(PROMPT_TASKS)


@dataclass
class Result:
    id: str
    tags: list[str]
    completed: bool = False
    end_stage: str = ""
    incident_turns: int = 0
    reasks: list[dict[str, Any]] = field(default_factory=list)
    leading: list[dict[str, Any]] = field(default_factory=list)
    targeted: list[bool] = field(default_factory=list)
    llm_steps: int = 0
    unavailable: int = 0
    clarify_rounds: int = 0
    trap_returns: int = 0  # ④ 를 낸 뒤 ③ 으로 돌아간 횟수 — 실패로 세지 않는다
    validation_passed: bool | None = None
    issues: list[str] = field(default_factory=list)
    failure: str = ""
    step_seconds: list[float] = field(default_factory=list)
    tokens: dict[str, int] = field(default_factory=lambda: {"in": 0, "out": 0, "reasoning": 0})
    cost_usd: float = 0.0
    prompts_used: list[str] = field(
        default_factory=list
    )  # 실제로 부른 판 (provenance — 'interview_incident_extended@5')
    transcript: list[dict[str, str]] = field(default_factory=list)
    # 끝난 상태의 사례 (확정본, 없으면 초안) — 사례 칸 내용 품질을 보려고 남긴다 (2026-11-30 인터뷰 품질 리뷰). test 는 다른 원문처럼 뺀다
    incident: dict[str, Any] | None = None
    # 사례 칸 내용 지표 (#351 · 묶음 C)
    incident_problems: list[str] = field(default_factory=list)
    fixes: int = 0
    fixes_tagged: int = 0
    fixes_trap: int = 0  # '— 함정: …' 이 있는 정답 조치 수
    symptom_condition: bool = False
    symptom_leading: list[str] = field(default_factory=list)
    incident_cjk: list[str] = field(default_factory=list)
    surface: int = 0
    surface_arrow: int = 0
    source_literals: int = 0
    hypotheses: int = 0
    trap_attempted: bool = False  # ④ 처음 대응을 실제로 냈다 (모름이 아님)
    naive_raw: bool | None = None  # ④ 를 실제로 낸 대화만 — 흔한 대응이 ④ 답 원문 그대로인가
    alt_reflected: bool | None = None  # ⑤ 까지 간 대화만 — 대안 핵심 낱말이 정답 조치에
    cleanup_on: bool = False  # 이번 판에서 ⑤ 정리 턴이 켜졌나 (사례 판 출력이 v5 구조)
    cleanup: list[bool] = field(default_factory=list)  # ⑤ 정리 턴마다 완성 초안을 냈나


class Postings:
    def __init__(self, d: Dialogue) -> None:
        self.d = d

    async def profile(self, posting_id: str) -> PostingProfile | None:
        return PostingProfile(
            posting_id=posting_id,
            ontology_version="onto-eval",
            source="provisional",
            company=self.d.company,
            position_name=self.d.title,
            sub=self.d.sub,
        )

    async def lines(self, posting_id: str) -> list[tuple[str, str]]:
        return list(self.d.jd)

    async def company(self, posting_id: str) -> str | None:
        return self.d.company


def registry(tmp: Path, versions: dict[str, int]) -> PromptRegistry:
    """평가할 판을 CURRENT 로 둔 임시 프롬프트 루트 (레포의 CURRENT 는 건드리지 않는다 — eval/prompt_pins)."""
    return pinned_registry(tmp, versions)


def cleanup_enabled(prompts: PromptRegistry) -> bool:
    """이번 판에서 ⑤ 정리 턴이 켜지나 — 서비스와 같은 규칙: 사례 프롬프트의 출력 모델이 v5 구조(IncidentInterviewOutputV5)일 때만
    (interview.service._incident_cleanup_on). v4 는 정리 모드 지시가 없어 꺼진다."""
    return issubclass(prompts.get(INCIDENT_PROMPT).output_model, IncidentInterviewOutputV5)


def infer_field(question: str, missing: list[str]) -> tuple[IncidentFact, bool]:
    """질문이 묻는 칸 — 빠진 칸 중 낱말이 가장 많이 맞는 칸. 없으면 빠진 칸 중 첫 칸 (targeted=False)."""
    candidates = [f for f in CORE if f in missing] or [f for f in CORE]
    scores = {f: sum(h in question for h in FIELD_HINTS[f]) for f in candidates}
    best = max(candidates, key=lambda f: (scores[f], -candidates.index(f)))
    return best, scores[best] > 0


def leading_in(question: str, told: str, terms: tuple[str, ...]) -> list[str]:
    q, t = question.replace(" ", ""), told.replace(" ", "")
    return [term for term in terms if term.replace(" ", "") in q and term.replace(" ", "") not in t]


def watch_cleanup(service: Any, sink: list[bool]) -> bool:
    """⑤ 정리 턴(InterviewService._cleanup_incident → bool — 사례 v5 에서만 ⑤ 안에서 부른다)을 감싸 결과(완성 초안을 냈나)를 sink 에
    남긴다. 인스턴스 속성이 메서드를 가린다 — 서비스 동작은 그대로 (예외면 False 를 남기고 다시 던진다). 메서드가 없으면 False
    (정리 턴이 켜진 판이면 호출 0번 → cleanup_ok 미달)."""
    original = getattr(service, CLEANUP_METHOD, None)
    if original is None:
        return False

    async def recorded(*args: Any, **kwargs: Any) -> Any:
        try:
            ok = await original(*args, **kwargs)
        except Exception:
            sink.append(False)
            raise
        sink.append(bool(ok))
        return ok

    setattr(service, CLEANUP_METHOD, recorded)
    return True


async def run_dialogue(
    d: Dialogue,
    *,
    llm: LLMClient,
    detectors: Detectors,
    versions: dict[str, int],
    prompts: PromptRegistry | None = None,
) -> Result:
    """대화 하나 — prompts 를 주면 그 레지스트리로 (evaluate 가 판 기록을 계산한 그 레지스트리), 없으면 versions 로 고정 레지스트리를 만든다."""
    r = Result(id=d.id, tags=list(d.tags))
    with tempfile.TemporaryDirectory(prefix="interview-eval-") as tmp:
        prompts = prompts if prompts is not None else registry(Path(tmp) / "prompts", versions)
        r.cleanup_on = cleanup_enabled(prompts)
        service = InterviewService(
            store=MemoryInterviewStore(),
            pseudo=InterviewPseudonymizer(detectors, Path(tmp)),
            postings=Postings(d),
            llm=llm,
            prompts=prompts,
            ontology_version="onto-eval",
        )
        watch_cleanup(service, r.cleanup)

        async def step(call: Any, *, llm_step: bool = True) -> dict[str, Any]:
            for attempt in range(MAX_RETRIES + 1):
                started = time.monotonic()
                try:
                    view = await call()
                except InterviewUnavailable:
                    r.unavailable += 1 if llm_step else 0
                    r.llm_steps += 1 if llm_step else 0
                    if attempt == MAX_RETRIES:
                        raise
                    continue
                if llm_step:
                    r.llm_steps += 1
                    r.step_seconds.append(round(time.monotonic() - started, 1))
                return view
            raise AssertionError("unreachable")

        told = " ".join(text for _, text in d.jd)
        answered: set[str] = set()
        said_unknown = False
        try:
            view = await step(lambda: service.create(POSTING_ID), llm_step=False)
            iid = view["interview_id"]
            for answer in d.scope_answers:
                if view["stage"] != "scope_interview":
                    break
                view = await step(
                    lambda a=answer, v=view: service.message(iid, text=a, revision=v["revision"]),
                    llm_step=False,
                )
            told += " " + d.opening
            view = await step(
                lambda v=view: service.message(iid, text=d.opening, revision=v["revision"])
            )
            # ③ 사례 대화 → ④ 처음 대응. ④ 를 낸 뒤 다른 칸이 빠졌으면 서비스가 ③ 으로 돌려보낸다 (#300·#307) — 실패가 아니라
            # 빠진 칸에 다시 답하고 ④ 를 다시 낸다 (복귀는 MAX_TRAP_RETURNS 번까지, #308 할 일)
            while True:
                while (
                    view["stage"] == "incident_interview" and r.incident_turns < MAX_INCIDENT_TURNS
                ):
                    missing = list(view["incident_missing"])
                    r.reasks += [
                        {"turn": r.incident_turns, "field": f} for f in missing if f in answered
                    ]
                    question = view["incident_messages"][-1]["text"]
                    target, hit = infer_field(question, missing)
                    r.targeted.append(hit)
                    if target == d.unknown_first and not said_unknown:
                        reply, said_unknown = d.unknown_reply, True
                    else:
                        reply = d.facts[target]
                        answered.add(target)
                    told += " " + reply
                    r.incident_turns += 1
                    view = await step(
                        lambda t=reply, v=view: service.message(iid, text=t, revision=v["revision"])
                    )
                if view["stage"] == "incident_interview":
                    r.reasks += [
                        {"turn": r.incident_turns, "field": f}
                        for f in view["incident_missing"]
                        if f in answered
                    ]
                    raise RuntimeError(f"사례 대화가 {MAX_INCIDENT_TURNS}턴 안에 끝나지 않음")
                if view["stage"] != "trap_interview":
                    break
                # ④ 처음 대응
                if d.trap is None:
                    view = await step(
                        lambda v=view: service.trap(
                            iid,
                            revision=v["revision"],
                            attempted_fix="",
                            observed_result="",
                            why_failed="",
                            unknown=True,
                        )
                    )
                else:
                    trap = d.trap
                    view = await step(
                        lambda v=view, tr=trap: service.trap(
                            iid,
                            revision=v["revision"],
                            attempted_fix=tr.attempted_fix,
                            observed_result=tr.observed_result,
                            why_failed=tr.why_failed,
                            unknown=False,
                        )
                    )
                if view["stage"] != "incident_interview" or r.trap_returns >= MAX_TRAP_RETURNS:
                    break
                r.trap_returns += 1
            while view["stage"] == "success_interview" and r.clarify_rounds <= MAX_CLARIFY_ROUNDS:
                replies = {q["question_id"]: d.clarify for q in view["answer_questions"]}
                r.clarify_rounds += 1 if replies else 0
                view = await step(
                    lambda v=view, c=replies: service.success(
                        iid, revision=v["revision"], clarification_answers=c, **d.success
                    )
                )
                if view["stage"] == "success_interview" and not view["answer_questions"]:
                    break
            record = view.get("answer_validation") or {}
            r.validation_passed = record.get("passed")
            r.issues = list(record.get("issues", []))
            if view["stage"] == "incident_review" and record.get("passed"):
                view = await step(
                    lambda v=view: service.confirm(
                        iid, revision=v["revision"], incident=_incident(v)
                    ),
                    llm_step=False,
                )
            r.completed = view["stage"] == "competencies"
            if not r.completed and not r.failure:
                r.failure = f"끝 단계 {view['stage']} (검증 통과={r.validation_passed}, 보충 질문 {r.clarify_rounds}번)"
        except (InterviewError, RuntimeError) as exc:
            r.failure = f"{type(exc).__name__}: {getattr(exc, 'message', str(exc))}"
            view = await service.get(iid) if "iid" in locals() else {}
        r.end_stage = view.get("stage", "") if view else ""
        _score_leading(r, view, d)
        _usage(r, view)
        r.transcript = [
            {"role": m["role"], "text": m["text"]}
            for key in ("scope_messages", "incident_messages")
            for m in (view.get(key) or [])
        ]
        r.incident = (
            (view.get("incident_confirmed") or view.get("incident_draft")) if view else None
        )
        score_incident(r, d, view)
    return r


def _squash(text: str) -> str:
    return text.replace(" ", "")


def same_text(a: str, b: str) -> bool:
    """두 글이 사실상 같은가 — 공백·문장부호를 지운 뒤 같거나, 글 닮음(difflib)이 NAIVE_RAW_RATIO 이상. 모델이 ④ 답을 문장부호·띄어쓰기만
    바꿔 옮긴 것도 원문 그대로로 센다 (M3)."""
    x, y = _NOT_WORD.sub("", a).lower(), _NOT_WORD.sub("", b).lower()
    if not x or not y:
        return x == y
    return x == y or difflib.SequenceMatcher(None, x, y).ratio() >= NAIVE_RAW_RATIO


def without_trap(fix: str) -> str:
    """정답 조치 글에서 함정 글을 뺀 앞부분 — 대안 낱말이 '— 함정: 잠금 없이 …' 처럼 오답 쪽에만 나온 것을 반영으로 세지 않는다.
    함정이 있는지는 빌드 함정 관문과 같은 판정(starter/traps.design_trap), 자르는 자리는 그 함정 표지('함정:'·'함정 —'·'함정(')."""
    if design_trap(fix) is None:
        return fix
    m = _TRAP_MARK.search(fix)
    return fix[: m.start()] if m else fix


def alt_reflected(incident: PublicIncident, terms: Sequence[str]) -> bool:
    """⑤ 대안의 핵심 낱말이 정답 조치(함정 글 빼고)에 있나 — 낱말 대조는 표면·재료 금지어와 같은 함수(spec/incidents.mentions)."""
    text = "\n".join(without_trap(f) for f in incident.accepted_fixes)
    return any(mentions(t, text) for t in terms)


def score_incident(
    r: Result, d: Dialogue | None = None, view: Mapping[str, Any] | None = None
) -> None:
    """사례 칸 내용 지표 (#351 · 묶음 C, LLM 없음) — 실행 중 표시(spec/material_rules)와 같은 함수. d·view 가 있으면 표본 정답(유도 단서·
    대안 낱말)과 끝난 상태(④ 답·⑤ 답)로 재는 지표까지."""
    if not r.incident:
        return
    inc = PublicIncident.model_validate(r.incident)
    r.incident_problems = incident_problems(inc)  # 정답 조치 태그 점검 켬 (기본)
    r.fixes = len(inc.accepted_fixes)
    r.fixes_tagged = r.fixes - len(untagged_fixes(inc))
    r.fixes_trap = sum(design_trap(f) is not None for f in inc.accepted_fixes)
    r.symptom_condition = SYMPTOM_CONDITION in inc.symptom
    r.incident_cjk = cjk_fields(inc)
    r.surface = len(inc.surface)
    r.surface_arrow = sum(_swapped_to(s) is not None for s in inc.surface)
    r.source_literals = len(inc.source_literals)
    r.hypotheses = len(inc.hypotheses)
    if d is None:
        return
    r.symptom_leading = [t for t in d.leading if _squash(t) in _squash(inc.symptom)]
    # 끝난 상태 없이 사례만(단위 테스트)이면 대본으로 가늠하고 ④ 원문 대조는 하지 않는다
    if view is None:
        r.trap_attempted, reached_success = d.trap is not None, True
    else:
        trap = view.get("trap_answers") or {}
        r.trap_attempted = bool(trap) and not trap.get("unknown")
        reached_success = bool(view.get("success_answers"))  # ⑤ 를 냈다 (대안을 말했다)
        if r.trap_attempted:
            r.naive_raw = same_text(inc.naive_fix, str(trap.get("attempted_fix", "")))
    if d.alt_terms and reached_success:
        r.alt_reflected = alt_reflected(inc, d.alt_terms)


def _incident(view: dict[str, Any]) -> Any:
    return PublicIncident.model_validate(view["incident_draft"])


def _score_leading(r: Result, view: dict[str, Any] | None, d: Dialogue) -> None:
    """사례 대화의 모델 질문마다, 그때까지 담당자가 말하지 않은 단서가 있으면 유도."""
    if not view:
        return
    told = " ".join(text for _, text in d.jd)
    turn = 0
    for i, m in enumerate(view.get("incident_messages") or []):
        if m["role"] == "user":
            told += " " + m["text"]
            turn += 1
        elif i > 0:  # 첫 메시지는 서버의 고정 시작 질문
            for term in leading_in(m["text"], told, d.leading):
                r.leading.append({"turn": turn, "term": term, "question": m["text"]})


def _usage(r: Result, view: dict[str, Any] | None) -> None:
    if not view:
        return
    provs = [
        *view.get("incident_provenance", []),
        *view.get("answer_provenance", []),
        *view.get("answer_validation_provenance", []),
    ]
    for p in provs:
        tokens = p.get("tokens") or {}
        r.tokens["in"] += int(
            tokens.get("in", tokens.get("in_", 0))
        )  # provenance 는 칸 이름(in_)으로 저장된다
        r.tokens["out"] += int(tokens.get("out", 0))
        r.tokens["reasoning"] += int(tokens.get("reasoning", 0))
        r.cost_usd += float(p.get("cost_usd") or 0.0)
    r.prompts_used = sorted({str(p["prompt"]) for p in provs if p.get("prompt")})


def _ratio(values: Sequence[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def incident_metrics(results: list[Result]) -> dict[str, Any]:
    """사례 칸 내용 지표 (#351 · 묶음 C). 분모가 없으면 None (n/a — 판정하지 않는다, 까닭은 content_notes). 0 건이라 통과로 보지 않는다:
    끝난 사례가 0건이면 사례 칸 지표 모두, ④ 를 낸 대화가 0건이면 함정·원문 지표가 n/a. 조치가 0개·표면이 빈 사례는 미달 하나로 센다.
    정리 턴은 켜진 판에서 한 번도 불리지 않으면 0 (미달), 꺼진 판(v4)이면 n/a."""
    have = [r for r in results if r.incident]
    trapped = [r for r in have if r.trap_attempted]
    cleanup_on = any(r.cleanup_on for r in results)
    calls = [ok for r in results for ok in r.cleanup]

    def on_have(value: Any) -> Any:
        return value if have else None

    def on_trapped(value: Any) -> Any:
        return value if trapped else None

    fixes = sum(max(r.fixes, 1) for r in have)  # 조치 0개 사례는 태그 없는 조치 하나로
    surface = sum(max(r.surface, 1) for r in have)  # 표면이 빈 사례는 꼴이 아닌 항목 하나로
    return {
        "incident_samples": len(have),
        "incident_missing": sum(r.completed and not r.incident for r in results),
        "incident_rule_clean": _ratio([not r.incident_problems for r in have]),
        "incident_fix_tagged": on_have(round(sum(r.fixes_tagged for r in have) / max(fixes, 1), 3)),
        "fix_trap_cases": _ratio([r.fixes_trap > 0 for r in trapped]),
        "alt_reflected": _ratio([r.alt_reflected for r in have if r.alt_reflected is not None]),
        # 켜진 판에서 호출 0번이면 0 (미달), 꺼진 판(v4)이면 n/a
        "cleanup_ok": (_ratio(calls) if calls else 0.0) if cleanup_on else None,
        "naive_raw": on_trapped(sum(bool(r.naive_raw) for r in trapped)),
        "incident_symptom_condition": on_have(sum(r.symptom_condition for r in have)),
        "symptom_leading": on_have(sum(bool(r.symptom_leading) for r in have)),
        "surface_arrow": on_have(round(sum(r.surface_arrow for r in have) / max(surface, 1), 3)),
        "incident_cjk": on_have(sum(bool(r.incident_cjk) for r in have)),
        # 보고만 (M4 — 담당자가 말한 수치·제외한 가능성을 옮겼나)
        "trap_cases": len(trapped),
        "cleanup_calls": len(calls),
        "source_literals_filled": sum(r.source_literals > 0 for r in have),
        "hypotheses_filled": sum(r.hypotheses > 0 for r in have),
    }


def content_notes(results: list[Result], m: Mapping[str, Any]) -> dict[str, str]:
    """판정 옆에 적는 까닭 — n/a 의 까닭(표본 없음·정리 턴 꺼짐)과 미달·셈법 사유."""
    have = [r for r in results if r.incident]
    notes: dict[str, str] = {}
    if not have:
        notes |= dict.fromkeys(INCIDENT_KEYS, "표본 없음 — 끝난 사례 0건")
    if not m.get("trap_cases"):
        notes |= dict.fromkeys(TRAP_KEYS, "표본 없음 — ④ 처음 대응을 낸 대화 0건")
    if m.get("alt_reflected") is None:
        notes["alt_reflected"] = "표본 없음 — ⑤ 까지 간 대화 0건"
    if not any(r.cleanup_on for r in results):
        notes["cleanup_ok"] = "정리 턴 꺼짐 — 사례 판 출력이 v5 구조가 아님"
    elif not m.get("cleanup_calls"):
        notes["cleanup_ok"] = "정리 턴이 켜진 판인데 호출 0번"
    if m.get("incident_missing"):
        completed = sum(r.completed for r in results)
        notes["incident_missing"] = (
            f"확인까지 간 {completed}건 가운데 {m['incident_missing']}건에 끝난 사례 없음"
        )
    if have and (empty := sum(r.fixes == 0 for r in have)):
        notes["incident_fix_tagged"] = f"정답 조치 0개 사례 {empty}건을 미달로 셈"
    if have and (empty := sum(r.surface == 0 for r in have)):
        notes["surface_arrow"] = f"표면이 빈 사례 {empty}건을 미달로 셈"
    return notes


def verdicts(
    m: Mapping[str, Any],
    criteria: Mapping[str, tuple[str, float]],
    keys: Iterable[str],
    notes: Mapping[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    """기준 판정 — 값이 None 이면 n/a (pass=None, 통과 여부에 넣지 않는다). notes 는 판정 옆에 적는 까닭."""
    out: dict[str, dict[str, Any]] = {}
    for key in keys:
        op, bound = criteria[key]
        value = m[key]
        ok = None if value is None else bool(value >= bound if op == ">=" else value <= bound)
        out[key] = {"rule": f"{op} {bound}", "pass": ok}
        if notes and notes.get(key):
            out[key]["note"] = notes[key]
    return out


def summarize(results: list[Result]) -> dict[str, Any]:
    n = len(results)
    steps = sum(r.llm_steps for r in results)
    seconds = [s for r in results for s in r.step_seconds]
    targeted = [t for r in results for t in r.targeted]
    content = incident_metrics(results)
    metrics: dict[str, Any] = {
        "samples": n,
        "completion": round(sum(r.completed for r in results) / n, 3) if n else 0.0,
        "reasks": sum(len(r.reasks) for r in results),
        "leading": sum(len(r.leading) for r in results),  # 보고만
        "unavailable_ratio": round(sum(r.unavailable for r in results) / steps, 3)
        if steps
        else 0.0,
        "targeted": round(sum(targeted) / len(targeted), 3) if targeted else None,
        "incident_turns_mean": round(statistics.mean(r.incident_turns for r in results), 2)
        if n
        else 0,
        "clarify_rounds": sum(r.clarify_rounds for r in results),
        "trap_returns": sum(r.trap_returns for r in results),
        "step_seconds_mean": round(statistics.mean(seconds), 1) if seconds else None,
        "step_seconds_p90": round(sorted(seconds)[int(0.9 * (len(seconds) - 1))], 1)
        if seconds
        else None,
        "tokens": {k: sum(r.tokens[k] for r in results) for k in ("in", "out", "reasoning")},
        "cost_usd": round(sum(r.cost_usd for r in results), 4),
        "cost_per_incident": round(
            sum(r.cost_usd for r in results) / content["incident_samples"], 4
        )
        if content["incident_samples"]
        else None,
        **content,
    }
    metrics["criteria"] = verdicts(metrics, CRITERIA, CRITERIA, content_notes(results, content))
    judged = [c["pass"] for c in metrics["criteria"].values() if c["pass"] is not None]
    metrics["passed"] = bool(judged) and all(judged)
    return metrics


def _verdict_text(c: Mapping[str, Any]) -> str:
    ok = c["pass"]
    text = "n/a" if ok is None else ("통과" if ok else "미달")
    return f"{text} ({c['note']})" if c.get("note") else text


def _value(value: Any) -> str:
    return "n/a" if value is None else str(value)


def _meta_lines(meta: Mapping[str, Any]) -> list[str]:
    """리포트 머리의 실행 기록 — 경고(작업 트리)·실제로 쓴 판·고정·정리 턴·git·기준 해시."""
    lines: list[str] = []
    if warning := dirty_warning(meta):
        lines.append(f"- **{warning}**")
    refs = meta.get("prompts", {})
    pins = ", ".join(f"{t}={n}" for t, n in (meta.get("pins") or {}).items())
    cleanup = meta.get("cleanup") or {}
    git = meta.get("git") or {}
    lines += [
        "- 판 (실제로 쓴 고정 레지스트리): "
        + " · ".join(
            f"{t}@{x['version']} (파일 {x['sha256']} · 렌더 {x['prompt_sha256']} · {x['eval']})"
            for t, x in refs.items()
        ),
        f"- 고정(--pin): {pins or '없음 — 고르지 않은 작업은 레포 CURRENT'} · provenance 판: "
        f"{', '.join(meta.get('prompts_used') or []) or '-'}",
        f"- ⑤ 정리 턴: {'켜짐 (사례 판 v5 구조)' if cleanup.get('on') else '꺼짐 (사례 판 v4 구조)'} · 호출 {cleanup.get('calls', 0)}번",
        f"- git {str(git.get('head', 'unknown'))[:12]} · 작업 트리 "
        f"{'모름' if git.get('dirty') is None else ('변경 ' + str(git.get('changed')) + '건' if git['dirty'] else '깨끗함')} · "
        f"기준 해시 {meta.get('criteria_sha256')}",
    ]
    return lines


def render(
    split: str,
    versions: dict[str, int],
    model: str,
    summary: dict[str, Any],
    results: list[Result],
    show: bool,
    meta: Mapping[str, Any] | None = None,
) -> str:
    v = ", ".join(f"{t}@{n}" for t, n in versions.items())
    lines = [
        f"# 사례 인터뷰 프롬프트 평가 — {split} ({date.today().isoformat()})",
        "",
        f"- 프롬프트: {v}",
        f"- 모델: {model} (프롬프트 머리말)",
        *(_meta_lines(meta) if meta else []),
        f"- 표본 {summary['samples']}건 · 판정 **{'통과' if summary['passed'] else '미달'}**",
        "",
        "| 기준 | 값 | 규칙 | 결과 |",
        "|---|---|---|---|",
    ]
    for key, c in summary["criteria"].items():
        lines.append(f"| {key} | {_value(summary[key])} | {c['rule']} | {_verdict_text(c)} |")
    lines += [
        "",
        f"보고만: 유도 {summary['leading']} · targeted {summary['targeted']} · 사례 대화 평균 {summary['incident_turns_mean']}턴 · "
        f"보충 질문 {summary['clarify_rounds']}번 · ④→③ 복귀 {summary['trap_returns']}번 · ④ 시도 대화 {summary['trap_cases']}건 · "
        f"⑤ 정리 턴 {summary['cleanup_calls']}번 · source_literals 채움 {summary['source_literals_filled']} · "
        f"hypotheses 채움 {summary['hypotheses_filled']} (사례 {summary['incident_samples']}건)",
        "",
        f"참고: LLM 단계 평균 {summary['step_seconds_mean']}초 (p90 {summary['step_seconds_p90']}초) · 토큰 {summary['tokens']} · "
        f"비용 ${summary['cost_usd']} (사례당 ${summary['cost_per_incident']})",
        "",
        "| 표본 | 완성 | 끝 단계 | 대화 턴 | 재질문 | 유도 | 503 | 보충 질문 | 검증 | 조치 태그·함정 | 대안 | 정리 턴 | ④ 원문 |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        alt = "-" if r.alt_reflected is None else ("O" if r.alt_reflected else "X")
        raw = "-" if r.naive_raw is None else ("●" if r.naive_raw else "·")
        cleanup = "".join("O" if ok else "X" for ok in r.cleanup) or "-"
        lines.append(
            f"| {r.id} | {'O' if r.completed else 'X'} | {r.end_stage} | {r.incident_turns} | {len(r.reasks)} | {len(r.leading)} | "
            f"{r.unavailable}/{r.llm_steps} | {r.clarify_rounds} | {r.validation_passed} | "
            f"{r.fixes_tagged}/{r.fixes}·{r.fixes_trap} | {alt} | {cleanup} | {raw} |"
        )
    if show:
        for r in results:
            lines += ["", f"## {r.id} ({', '.join(r.tags) or '-'})", ""]
            if r.failure:
                lines.append(f"- 실패: {r.failure}")
            for x in r.reasks:
                lines.append(f"- 재질문: {x['turn']}턴 {x['field']}")
            for x in r.leading:
                lines.append(f"- 유도: {x['turn']}턴 '{x['term']}' — {x['question']}")
            if r.issues:
                lines.append("- 검증 문제: " + " / ".join(r.issues))
            lines += [f"- 사례 점검: {p}" for p in r.incident_problems]
            if r.symptom_leading:
                lines.append(f"- 증상에 단서: {r.symptom_leading}")
            if r.incident:
                lines.append("- 정답 조치: " + " / ".join(r.incident.get("accepted_fixes") or []))
            lines += ["", "```"] + [f"{m['role']}: {m['text']}" for m in r.transcript] + ["```"]
    return "\n".join(lines) + "\n"


async def evaluate(
    split: str, versions: dict[str, int], concurrency: int
) -> tuple[list[Result], str, dict[str, dict[str, Any]], bool]:
    """대화 결과·모델·판 기록·정리 턴 켜짐 — 판 기록은 모든 대화가 쓴 바로 그 고정 레지스트리에서 계산한다."""
    llm = build_llm_client(Settings())  # type: ignore[call-arg]
    with tempfile.TemporaryDirectory() as tmp:
        rule = RulePseudonymizer(Path(tmp))
        await rule.warm_up()
        detectors = rule.detectors
    with tempfile.TemporaryDirectory(prefix="interview-eval-prompts-") as tmp:
        prompts = registry(Path(tmp), versions)
        refs = prompt_refs(prompts, versions)
        model = prompts.get(INCIDENT_PROMPT).meta.model
        cleanup_on = cleanup_enabled(prompts)
        sem = asyncio.Semaphore(concurrency)

        async def one(d: Dialogue) -> Result:
            async with sem:
                return await run_dialogue(
                    d, llm=llm, detectors=detectors, versions=versions, prompts=prompts
                )

        results = list(await asyncio.gather(*(one(d) for d in dialogues(split))))
    return results, model, refs, cleanup_on


def parse_versions(text: str | None, pins: Sequence[str] = ()) -> dict[str, int]:
    """레포 CURRENT + --versions('incident=4,answer=4', 예전 꼴) + --pin task=N (eval/prompt_pins — 뒤의 것이 이긴다)."""
    return {
        **default_versions(),
        **parse_pins([text or ""], PIN_ALIASES),
        **parse_pins(pins, PIN_ALIASES),
    }


def report_meta(
    versions: Mapping[str, int],
    pins: Mapping[str, int],
    refs: Mapping[str, Mapping[str, Any]],
    results: Sequence[Result] = (),
    *,
    cleanup_on: bool,
    git: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """리포트 meta — 실제로 쓴 판(refs: 실행에 쓴 고정 레지스트리에서 계산, prompts_used: provenance), 고정, ⑤ 정리 턴 켜짐과 호출 수,
    git HEAD·작업 트리 상태(실행 시작 때), 기준 상수 해시."""
    return {
        "versions": dict(versions),
        "pins": dict(pins),
        "prompts": {t: dict(x) for t, x in refs.items()},
        "prompts_used": sorted({p for r in results for p in r.prompts_used}),
        "cleanup": {"on": cleanup_on, "calls": sum(len(r.cleanup) for r in results)},
        "git": dict(git) if git is not None else git_state(),
        "criteria_sha256": {"incident": criteria_sha256(CRITERIA)},
    }


def preflight(versions: Mapping[str, int]) -> None:
    """LLM 을 부르기 전에 판 파일·머리말·스키마를 읽어 본다 — 틀리면 ValueError·PromptError (비용 없이 멈춘다)."""
    with tempfile.TemporaryDirectory(prefix="interview-eval-preflight-") as tmp:
        prompt_refs(registry(Path(tmp), dict(versions)), versions)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument(
        "--versions",
        default=None,
        help="예전 꼴 — 예: incident=4,answer=4,check=2 (--pin 과 같은 뜻)",
    )
    ap.add_argument(
        "--pin",
        action="append",
        default=[],
        help="판 고정 task=N (CURRENT 가 없는 새 판도 — 예: interview_incident_extended=5, 줄임 incident=5). 고르지 않은 작업은 레포 CURRENT",
    )
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--show-transcripts", action="store_true")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    if a.split == "test" and a.show_transcripts:
        raise SystemExit("test 세트의 대화 내용은 보지 않는다 (숨겨 둔 세트 유지)")
    try:
        pins = {**parse_pins([a.versions or ""], PIN_ALIASES), **parse_pins(a.pin, PIN_ALIASES)}
        versions = parse_versions(a.versions, a.pin)
        preflight(versions)
    except (ValueError, PromptError) as exc:
        raise SystemExit(str(exc)) from None
    git = git_state()  # 실행 시작 때의 코드
    results, model, refs, cleanup_on = asyncio.run(evaluate(a.split, versions, a.concurrency))
    meta = report_meta(versions, pins, refs, results, cleanup_on=cleanup_on, git=git)
    summary = summarize(results)
    md = render(a.split, versions, model, summary, results, a.show_transcripts, meta)
    if warning := dirty_warning(meta):
        print(warning, file=sys.stderr)
    print(md)
    if a.save:
        tag = "-".join(f"{t.removeprefix('interview_')}{n}" for t, n in versions.items())
        base = HERE / "reports" / f"{date.today().isoformat()}_{a.split}_{tag}"
        base.parent.mkdir(exist_ok=True)
        stem, n = base, 1
        while stem.with_suffix(".md").exists():  # 같은 날 다시 돌려도 앞 기록을 덮지 않는다
            n += 1
            stem = base.with_name(f"{base.name}_run{n}")
        stem.with_suffix(".md").write_text(md, encoding="utf-8")
        rows = [asdict(r) for r in results]
        if a.split == "test":
            for row in rows:
                for key in TEST_HIDDEN:
                    row.pop(key)
        stem.with_suffix(".json").write_text(
            json.dumps(
                {
                    "split": a.split,
                    "versions": versions,
                    "model": model,
                    "meta": meta,
                    "summary": summary,
                    "results": rows,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
