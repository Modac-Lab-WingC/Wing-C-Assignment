"""S-F14 (#332 · #352 묶음 B) — 인터뷰 공고의 과제 만들기를 끝까지 잰다. 실제 LLM 호출 (비용 발생, 입력은 가상 표본).

가상 확인 사례(재료 평가 표본 eval/interview_task/samples.py)로 인터뷰 서비스의 과제 만들기를 운영과 같은 코드로 돈다 —
재료 정리(interview_feature_seed) → 재료 재현 분석 → 함정 틀 → 기능형 명세(OntologyTaskMaker: 공통 과제·요청 글·슬롯) → 마무리(검토 표시).
③ 사례 대화·⑤ 기준 답안 검증은 표본의 확인된 사례·기준 답안으로 대신한다 (그 단계는 eval/interview/run_eval.py 가 잰다).
저장소는 메모리, 공고·온톨로지는 개발 DB (Settings 가 .env 를 읽는다 — 셸로 열지 않는다).

지표 (보고만 — 통과 기준은 프롬프트 새 판 평가 전에 정한다)
- done · failed(사유) — no_fit 표본은 '맞는 사유 없음'으로 멈춰야 맞다 (stopped_ok)
- answer_leak · token_visible · frame_leak(함정 틀 공개 중립성) · cjk_visible — 지원자에게 보이는 글의 표시
- draft_invalid · draft_failed — 명세 자동 검증 실패·서술 실패 표시
- incident_checks · material_checks · trapless — 칸 점검 표시 수 / 함정 문장 없는 허용 설계
- cost_usd · seconds

빌드 연결 (--save): data/eval/interview_generation/<날짜_태그>/ 에 표본마다 과제(<id>.task.json)와 리포트 표본 꼴 재료(materials.json —
seeds[]: 틀 적용 재료·틀)를 남긴다 (git 밖 — 공고 줄에서 온 글이 섞인다). 운영 빌더처럼 틀 적용 재료와 틀로 빌드:
  uv run python -m eval.starter.run_alpha --posting <공고> --task-json <dir>/<id>.task.json --incident-file <dir>/materials.json#<id>

사용:
  uv run python -m eval.interview_task.run_generation --split dev --save --env-file /path/to/.env
"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import tempfile
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, get_args

from langgraph.checkpoint.memory import InMemorySaver

from eval.interview_task.samples import SeedCase, Split, seed_cases
from task_spec.api.interview_generation import InterviewGenerationRunner
from task_spec.config import Settings
from task_spec.graph import make_serializer
from task_spec.graph.interview_generate import interview_generate_graph
from task_spec.interview.answers import answer_sources, digest
from task_spec.interview.frame_leaks import FLAG_FRAME_LEAK
from task_spec.interview.incident import incident_digest
from task_spec.interview.interface import INTERFACE_PROMPT
from task_spec.interview.material_analysis import TASK as MATERIAL_TASK
from task_spec.interview.postings import PostingSource
from task_spec.interview.service import InterviewService
from task_spec.interview.store import MemoryInterviewStore
from task_spec.interview.task import (
    FEATURE_SEED_PROMPT,
    FLAG_ANSWER_LEAK,
    FLAG_CJK_VISIBLE,
    FLAG_TOKEN_VISIBLE,
    NO_TEMPLATE_REASON,
    OntologyTaskMaker,
)
from task_spec.interview.trap_frame import TASK as FRAME_TASK
from task_spec.llm.factory import build_llm_client
from task_spec.nodes.pseudonymize import InterviewPseudonymizer, RulePseudonymizer
from task_spec.ontology.repository import OntologyRepository
from task_spec.prompting import PromptRegistry
from task_spec.schemas import MaterialInterface, PublicIncident
from task_spec.schemas.interview_answer import (
    AnswerCheckTopic,
    AnswerClaimCheck,
    AnswerProbeResult,
    AnswerRuleCheck,
    AnswerValidationRecord,
)
from task_spec.schemas.interview_case import KnownIncidentCase
from task_spec.schemas.interview_state import (
    IncidentConfirmation,
    InterviewState,
    ProjectTags,
    SuccessAnswers,
    TrapAnswers,
)
from task_spec.spec.analysis_request import TASK as ANALYSIS_TASK
from task_spec.spec.company_incidents import new_incident_id
from task_spec.spec.draft import FLAG_DRAFT_FAILED, FLAG_DRAFT_INVALID
from task_spec.spec.feature import TASK as FEATURE_TASK
from task_spec.spec.incidents import load_incidents
from task_spec.spec.material_rules import FLAG_INCIDENT_CHECK, FLAG_MATERIAL_CHECK, TRAPLESS_NOTE
from task_spec.spec.questions import TASK as QUESTIONS_TASK
from task_spec.spec.slots import TASK as SLOT_TASK
from task_spec.spec.store import InMemoryCommonStore


class PinnedRegistry(PromptRegistry):
    """평가에서만 판을 고정한다 — CURRENT 가 없는 새 작업(예: interview_material_interface v1)도 그 판으로 '준비됨'으로 본다.
    레포 CURRENT 는 바꾸지 않는다 (CURRENT 는 평가를 통과한 뒤 사람이 올린다)."""

    def __init__(self, root: Path, pins: dict[str, int]) -> None:
        super().__init__(root)
        self.pins = dict(pins)

    def has_current(self, task: str) -> bool:
        return task in self.pins or super().has_current(task)

    def current_version(self, task: str) -> int:
        return self.pins[task] if task in self.pins else super().current_version(task)


HERE = Path(__file__).parent
REPO = HERE.parents[1]
OUT_ROOT = REPO / "data" / "eval" / "interview_generation"
# 직군마다 개발 DB 공고 하나 — 주 역량이 둘 이상이고 업종이 있는 공고 (2026-11-30 조회). 표본 직군과 같아야 템플릿이 맞는다
POSTINGS = {
    "sw.backend": "autoever_1_both#001",
    "sw.frontend": "autoever_1_both#048",
    "data.eng": "autoever_1_both#035",
}
_SECTIONS = {
    "재현 조건": "reproduction",
    "성공 기준": "expected_result",
    "지켜야 할 조건": "invariants",
    "확인 방법": "verification",
    "인정할 해법과 조건": "alternatives",
}
_SECTION_LINE = re.compile(r"^\s*\[(?P<label>[^\]]+)\]\s*(?P<text>.*)$")
_FIXTURE = "평가 표본 — 확인된 기준 답안 (③·⑤ 대신)"


@dataclass
class GenResult:
    id: str
    sub: str
    posting: str
    no_fit: bool
    status: str = "failed"  # done · failed
    reason: str | None = None  # 실패 사유 (서비스 고정 문구)
    stopped_ok: bool | None = None  # no_fit 표본만 — '맞는 사유 없음'으로 멈췄는가
    competency_ids: list[str] = field(default_factory=list)
    answer_leak: bool = False
    token_visible: bool = False
    frame_leak: bool = False
    cjk_visible: bool = False
    draft_invalid: bool = False
    draft_failed: bool = False
    incident_checks: int = 0
    material_checks: int = 0
    trapless: bool = False
    framed: bool = False  # 함정 틀 적용 재료가 저장됐는가
    interface: bool = False  # 재료 인터페이스가 저장됐는가 (결정 6 — 데이터 회사 재료)
    flag_heads: list[str] = field(
        default_factory=list
    )  # 표시 머리말만 (본문 없음 — 리포트는 git 에 남는다)
    cost_usd: float = 0.0
    seconds: float = 0.0
    error: str | None = None  # 하네스 오류 (서비스 실패와 구별)


def success_answers(answer_text: str) -> SuccessAnswers:
    """기준 답안 글('[재현 조건] …' 다섯 줄) → ⑤ 성공 기준 답 (담당자가 ⑤ 에 쓴 답과 같은 칸)."""
    found: dict[str, str] = {}
    for line in answer_text.splitlines():
        m = _SECTION_LINE.match(line)
        if m and m.group("label") in _SECTIONS:
            found[_SECTIONS[m.group("label")]] = m.group("text").strip()
    missing = [
        k
        for k in ("reproduction", "expected_result", "invariants", "verification")
        if not found.get(k)
    ]
    if missing:
        raise ValueError(f"기준 답안에 칸이 없음: {', '.join(missing)}")
    return SuccessAnswers(**found)


def confirmed_state(
    state: InterviewState, case: SeedCase, p: Callable[[str], str], *, revision: int, at: str
) -> InterviewState:
    """③~⑥ 를 마친 상태 — 표본의 사례·처음 시도·기준 답안을 확인·검증한 것으로 둔다 (서비스의 확인·검증 기록과 같은 지문).
    원인 용어(hidden_terms)는 표본의 '업무 목적에 나오면 안 되는 말'(원인·해법 낱말)로 — ③ 출력이 적는 칸이다."""
    s = state.model_copy(deep=True)
    incident_id = s.incident_id or new_incident_id(case.sub)
    interview_case = KnownIncidentCase(
        case_id=str(uuid.uuid4()),
        interview_text=p(case.interview_text),
        answer_text=p(case.answer_text),
        is_trap=False,
    )
    trap_case = KnownIncidentCase(
        case_id=str(uuid.uuid4()),
        interview_text=p(case.trap_text),
        answer_text=p(case.trap_answer_text),
        is_trap=True,
    )
    incident = PublicIncident(
        incident_id=incident_id,
        sub=case.sub,
        title=p(case.title),
        org="[ORG_1]",
        url="",
        published="",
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
        hidden_terms=list(case.need_forbidden),
        accepted_fixes=[p(x) for x in case.accepted_fixes],
        known_incident_cases=[interview_case, trap_case],
    )
    s.stage = "competencies"
    s.project = ProjectTags(
        overview=p(case.title),
        known_problem=p("\n".join([case.symptom, case.root_cause, *case.accepted_fixes])),
    )
    s.incident_source = "known_problem"
    s.incident_id = incident_id
    s.incident_draft = incident
    s.incident_confirmed = incident
    s.incident_case_id, s.trap_case_id = interview_case.case_id, trap_case.case_id
    s.trap_answers = TrapAnswers(
        attempted_fix=p(case.naive_fix),
        observed_result=p(case.trap_text),
        why_failed=p(case.why_naive_fails),
    )
    s.success_answers = success_answers(p(case.answer_text))
    sources = answer_sources(s)
    s.answer_validation = AnswerValidationRecord(
        claims=[
            AnswerClaimCheck(
                text=interview_case.answer_text, is_trap=False, status="pass", reason=_FIXTURE
            )
        ],
        checks=[
            AnswerRuleCheck(topic=topic, status="pass", reason=_FIXTURE)
            for topic in get_args(AnswerCheckTopic)
        ],
        probes=[AnswerProbeResult(probe_id="fixture", verdict="accept", reason=_FIXTURE)],
        incident_sha256=digest(incident.model_dump(mode="json")),
        sources_sha256=digest(sources),
        passed=True,
        provenance={"source": "eval/interview_task/run_generation"},
        sources=sources,
    )
    s.incident_confirmation = IncidentConfirmation(
        reviewer="평가", at=at, revision=revision, sha256=incident_digest(incident)
    )
    return s


def score(r: GenResult, state: InterviewState, framed: bool) -> None:
    """마친 상태의 표시로 지표를 채운다 — 표시 글은 머리말만 남긴다."""
    spec = state.spec
    if spec is None:
        r.status = "failed"
        r.reason = state.generation.reason if state.generation is not None else None
        if r.no_fit:
            r.stopped_ok = r.reason == NO_TEMPLATE_REASON
        provs = state.generation.seed_provenance if state.generation is not None else []
        r.cost_usd = round(sum(p.cost_usd or 0.0 for p in provs), 4)
        return
    flags = spec.review_flags

    def has(prefix: str) -> bool:
        return any(f.startswith(prefix) for f in flags)

    r.status = "done"
    if r.no_fit:
        r.stopped_ok = False
    r.answer_leak, r.token_visible = has(FLAG_ANSWER_LEAK), has(FLAG_TOKEN_VISIBLE)
    r.frame_leak, r.cjk_visible = has(FLAG_FRAME_LEAK), has(FLAG_CJK_VISIBLE)
    r.draft_invalid, r.draft_failed = has(FLAG_DRAFT_INVALID), has(FLAG_DRAFT_FAILED)
    r.incident_checks = sum(f.startswith(FLAG_INCIDENT_CHECK) for f in flags)
    r.material_checks = sum(f.startswith(FLAG_MATERIAL_CHECK) for f in flags)
    r.trapless = FLAG_MATERIAL_CHECK + TRAPLESS_NOTE in flags
    r.framed = framed
    r.flag_heads = sorted({_head(f) for f in flags})
    r.cost_usd = round(sum(p.cost_usd or 0.0 for p in spec.generation_provenance), 4)


def _head(flag: str) -> str:
    """표시 머리 — '재료 점검: 단서어…' → '재료 점검: 단서어…'(40자), 머리말 없는 표시는 앞 30자."""
    head, sep, rest = flag.partition(": ")
    return f"{head}: {rest[:24]}" if sep and len(head) <= 12 else flag[:30]


def build_material(
    spec_incident: PublicIncident, framed: Any, interface: MaterialInterface | None = None
) -> dict[str, Any]:
    """빌드에 넣을 재료 — 운영 빌더처럼 틀 적용 재료(있으면)와 틀, 재료 인터페이스(결정 6 — 데이터 회사 재료). 기준 답안은 뺀다
    (회사 사례 등록과 같게)."""
    inc = spec_incident.model_copy(update={"known_incident_cases": []})
    if framed is not None:
        inc = inc.model_copy(update={"feature": framed.seed})
    return {
        "incident": inc.model_dump(mode="json"),
        "frame": framed.frame.model_dump(mode="json") if framed is not None else None,
        "interface": interface.model_dump(mode="json") if interface is not None else None,
    }


async def run_case(
    case: SeedCase,
    service: InterviewService,
    store: MemoryInterviewStore,
    common: InMemoryCommonStore,
    runner: InterviewGenerationRunner,
) -> tuple[GenResult, dict[str, Any] | None]:
    posting = POSTINGS[case.sub]
    r = GenResult(id=case.id, sub=case.sub, posting=posting, no_fit=case.no_fit)
    started = time.monotonic()
    try:
        created = await service.create(posting)
        iid = created["interview_id"]
        mapping = service.pseudo.load(iid)

        def p(text: str) -> str:
            return str(service.pseudo.pseudonymize(text, mapping))

        row = await store.get(iid)
        assert row is not None
        state = confirmed_state(
            row.state, case, p, revision=row.revision + 1, at=datetime.now(UTC).isoformat()
        )
        service.pseudo.save(iid, mapping)
        saved = await store.save(iid, row.revision, state)
        if saved is None:
            raise RuntimeError("확인된 상태를 저장하지 못함")
        preview = await service.competency_preview(iid)
        ids = list(preview["suggested_ids"])[:3]
        if len(ids) < 2:
            ids = [c["competency_id"] for c in preview["competencies"] if c["primary"]][:2]
        r.competency_ids = ids
        chosen = await service.select_competencies(iid, revision=saved.revision, competency_ids=ids)
        begun = await service.generate(iid, revision=chosen["revision"], competency_ids=ids)
        await runner.wait(begun["generation"]["thread_id"])
        done = await store.get(iid)
        assert done is not None
        spec = done.state.spec
        framed = await common.framed(spec.common_task.task_id) if spec is not None else None
        interface = await common.interface(spec.common_task.task_id) if spec is not None else None
        score(r, done.state, framed is not None)
        r.interface = interface is not None
        out = None
        if spec is not None:
            out = {
                "id": case.id,
                "posting": posting,
                "task": spec.common_task.model_dump(mode="json"),
                **build_material(spec.coding_incident, framed, interface),
            }
    except Exception as exc:  # noqa: BLE001 — 하네스 오류는 표본마다 적고 다음 표본으로
        r.error = f"{type(exc).__name__}: {str(exc)[:200]}"
        out = None
    r.seconds = round(time.monotonic() - started, 1)
    return r, out


def _ratio(values: Sequence[bool]) -> float | None:
    return round(sum(values) / len(values), 3) if values else None


def summarize(results: Sequence[GenResult]) -> dict[str, Any]:
    fit = [r for r in results if not r.no_fit and r.error is None]
    done = [r for r in fit if r.status == "done"]
    return {
        "n": len(results),
        "fit_done": f"{len(done)}/{len(fit)}",
        "no_fit_stopped": f"{sum(bool(r.stopped_ok) for r in results if r.no_fit)}/{sum(r.no_fit for r in results)}",
        "harness_errors": sum(r.error is not None for r in results),
        "failed_reasons": sorted({r.reason or "-" for r in fit if r.status != "done"}),
        "answer_leak": sum(r.answer_leak for r in done),
        "token_visible": sum(r.token_visible for r in done),
        "frame_leak": sum(r.frame_leak for r in done),
        "cjk_visible": sum(r.cjk_visible for r in done),
        "draft_invalid": sum(r.draft_invalid for r in done),
        "draft_failed": sum(r.draft_failed for r in done),
        "trapless": sum(r.trapless for r in done),
        "framed": sum(r.framed for r in done),
        "interface": sum(r.interface for r in done),
        "incident_checks_mean": round(sum(r.incident_checks for r in done) / len(done), 2)
        if done
        else None,
        "material_checks_mean": round(sum(r.material_checks for r in done) / len(done), 2)
        if done
        else None,
        "cost_usd": round(sum(r.cost_usd for r in results), 4),
        "seconds_max": max((r.seconds for r in results), default=0.0),
    }


def render(split: str, summary: dict[str, Any], results: Sequence[GenResult]) -> str:
    lines = [
        f"# 인터뷰 공고 과제 만들기 끝까지 (S-F14) — {split}",
        "",
        "운영과 같은 서비스 코드·생성기(CURRENT 프롬프트), ③·⑤ 는 표본의 확인된 사례·기준 답안. 표시 본문은 싣지 않는다.",
        "",
        "| 지표 | 값 |",
        "|---|---|",
        *(f"| {k} | {v} |" for k, v in summary.items()),
        "",
        "| 표본 | 공고 | 결과 | 누설·토큰·틀·한자 | 검증 실패·서술 실패 | 칸 점검 (사례·재료) | 함정 없음 | 틀 | 비용 | 초 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in results:
        status = r.error or (
            r.status if r.status == "done" else f"failed: {(r.reason or '-')[:40]}"
        )
        if r.no_fit:
            status += f" (no_fit, 멈춤 {'✓' if r.stopped_ok else '✗'})"
        marks = "".join(
            "●" if x else "·" for x in (r.answer_leak, r.token_visible, r.frame_leak, r.cjk_visible)
        )
        lines.append(
            f"| {r.id} | {r.posting} | {status} | {marks} | {'●' if r.draft_invalid else '·'}{'●' if r.draft_failed else '·'} "
            f"| {r.incident_checks}·{r.material_checks} | {'●' if r.trapless else '·'} | {'●' if r.framed else '·'} "
            f"| ${r.cost_usd:.4f} | {r.seconds} |"
        )
    lines += ["", "## 표시 머리 (표본별)", ""]
    lines += [f"- {r.id}: " + " / ".join(r.flag_heads) for r in results if r.flag_heads]
    return "\n".join(lines) + "\n"


async def evaluate(
    split: Split,
    env_file: str,
    concurrency: int,
    only: set[str] | None = None,
    pins: dict[str, int] | None = None,
) -> tuple[list[GenResult], list[dict[str, Any]], dict[str, Any]]:
    settings = Settings(_env_file=env_file)  # type: ignore[call-arg]
    llm = build_llm_client(settings)
    prompts = PinnedRegistry(REPO / "prompts", pins or {})
    repo = await OntologyRepository.open(settings.database_url.get_secret_value(), "dev")
    public = load_incidents(settings.incidents_dir)
    cases = [c for c in seed_cases(split) if only is None or c.id in only]
    try:
        with tempfile.TemporaryDirectory(prefix="interview-gen-eval-") as tmp:
            rule = RulePseudonymizer(Path(tmp) / "rule")
            await rule.warm_up()
            store = MemoryInterviewStore()
            common = InMemoryCommonStore()
            service = InterviewService(
                store=store,
                pseudo=InterviewPseudonymizer(rule.detectors, Path(tmp) / "mappings"),
                postings=PostingSource(ontology=repo, store=None, lists=None),
                llm=llm,
                prompts=prompts,
                ontology_version=repo.version.version,
                tasks=OntologyTaskMaker(
                    ontology=repo, llm=llm, prompts=prompts, interfaces=public.interfaces
                ),
                common_store=common,
                public_incidents=public,
            )
            runner = InterviewGenerationRunner(
                interview_generate_graph(service, InMemorySaver(serde=make_serializer()))
            )
            service.generation = runner
            sem = asyncio.Semaphore(concurrency)

            async def one(c: SeedCase) -> tuple[GenResult, dict[str, Any] | None]:
                async with sem:
                    return await run_case(c, service, store, common, runner)

            pairs = await asyncio.gather(*(one(c) for c in cases))
    finally:
        await repo.close()
    meta = {
        "ontology_version": repo.version.version,
        "prompts": {t: prompts.current_version(t) for t in _PROMPTS if prompts.has_current(t)},
        "postings": POSTINGS,
    }
    return [r for r, _ in pairs], [o for _, o in pairs if o is not None], meta


# 과제 만들기가 부르는 프롬프트 — 리포트에 판을 남긴다
_PROMPTS = (
    FEATURE_SEED_PROMPT,
    INTERFACE_PROMPT,
    MATERIAL_TASK,
    FRAME_TASK,
    FEATURE_TASK,
    ANALYSIS_TASK,
    SLOT_TASK,
    QUESTIONS_TASK,
)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"], required=True)
    ap.add_argument(
        "--env-file", default=".env", help="LLM·DB 설정을 읽을 .env (Settings 가 읽는다)"
    )
    ap.add_argument("--concurrency", type=int, default=2)
    ap.add_argument("--only", default=None, help="표본 id 쉼표 목록 (예: seed-dev-01,seed-dev-04)")
    ap.add_argument(
        "--pin",
        action="append",
        default=[],
        help="판 고정 task=N (CURRENT 가 없는 새 작업도 — 예: interview_material_interface=1)",
    )
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    if a.split == "test" and not a.save:
        raise SystemExit("test 세트는 출력을 보지 않고 저장만 한다 (--save)")
    only = {x.strip() for x in a.only.split(",")} if a.only else None
    pins = {k: int(v) for k, _, v in (x.partition("=") for x in a.pin)}
    results, outputs, meta = asyncio.run(evaluate(a.split, a.env_file, a.concurrency, only, pins))
    summary = summarize(results)
    md = render(a.split, summary, results)
    if a.split == "dev":
        print(md)
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    if not a.save:
        return
    stem = f"{date.today().isoformat()}_gen_{a.split}"
    reports = HERE / "reports"
    n = 1
    while (reports / f"{stem}.md").exists():
        n += 1
        stem = f"{date.today().isoformat()}_gen_{a.split}_run{n}"
    (reports / f"{stem}.md").write_text(md, encoding="utf-8")
    (reports / f"{stem}.json").write_text(
        json.dumps(
            {
                "split": a.split,
                "meta": meta,
                "summary": summary,
                "results": [asdict(r) for r in results],
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
    out = OUT_ROOT / stem
    out.mkdir(parents=True, exist_ok=True)
    for o in outputs:
        (out / f"{o['id']}.task.json").write_text(
            json.dumps(o["task"], ensure_ascii=False, indent=1), "utf-8"
        )
    # eval.starter.materials.load_material 이 읽는 리포트 표본 꼴 (seeds[].id·incident) + 틀
    seeds = [
        {k: o[k] for k in ("id", "posting", "incident", "frame", "interface")} for o in outputs
    ]
    (out / "materials.json").write_text(
        json.dumps(
            {"source": f"eval/interview_task/reports/{stem}.json", "seeds": seeds},
            ensure_ascii=False,
            indent=1,
        ),
        "utf-8",
    )
    print(f"리포트 eval/interview_task/reports/{stem}.md · 빌드 재료 {out.relative_to(REPO)}/")


if __name__ == "__main__":
    main()
