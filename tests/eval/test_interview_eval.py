"""사례 인터뷰 평가 실행기 자기 검증 (#263 · #351 순서 3 묶음 C) — 가짜 LLM 으로 지표 계산이 맞는지. 가상 데이터만.

묶음 C: 사례 v5 통과 기준(실행 전 고정)의 지표마다 통과 꼴·미달 꼴을 하나씩, ⑤ 정리 턴 감싸기(cleanup_ok — 켜진 판에서 호출 0번이면
미달, 꺼진 판이면 n/a), 분모(표본 없음은 n/a, 조치 0개·표면 빈 사례는 미달로 셈), 판 고정(--pin)·기본 판(레포 CURRENT)·meta, 심은 값
(alt_terms). v4 꼴 출력은 대화 기준을 통과해도 사례 칸 기준에서 미달이고, v5 꼴(태그·함정 있는 조치, ⑤ 대안 반영)은 통과한다.
"""

from __future__ import annotations

from dataclasses import fields
from pathlib import Path
from typing import Any

import pytest

from eval.interview.run_eval import (
    CLEANUP_METHOD,
    CRITERIA,
    TEST_HIDDEN,
    Result,
    alt_reflected,
    cleanup_enabled,
    incident_metrics,
    infer_field,
    leading_in,
    parse_versions,
    registry,
    report_meta,
    run_dialogue,
    same_text,
    score_incident,
    summarize,
    watch_cleanup,
    without_trap,
)
from eval.interview.samples import DIALOGUES, TEAM, Dialogue, Trap, dialogues
from eval.prompt_pins import current_versions, prompt_refs
from eval.run_meta import criteria_sha256
from task_spec.interview.service import InterviewService
from task_spec.llm import LLMClient
from task_spec.llm.backend import Completion
from task_spec.nodes.pseudonymize.engine import Detectors
from task_spec.schemas import FixDraft, IncidentDraftV5, IncidentInterviewOutputV5, PublicIncident
from task_spec.schemas.interview_incident import IncidentInterviewOutput
from task_spec.spec.incidents import mentions
from tests.interview.conftest import (
    FACTS,
    SUCCESS,
    CapturingBackend,
    answer_output,
    case,
    check_output,
    complete_output,
)
from tests.interview.conftest import detectors as detectors  # noqa: F401 — pytest 픽스처

SELF = Dialogue(
    id="self-check",
    split="dev",
    sub="sw.backend",
    company="(주)가상테크",
    title="백엔드 개발자",
    jd=(("담당업무", "가상 배송 서비스의 상태 기록 API 개발"), *TEAM),
    opening=FACTS["symptom"] + " " + FACTS["conditions"],
    facts={k: FACTS[k] for k in ("symptom", "root_cause", "accepted_fixes", "conditions")},
    trap=Trap(FACTS["naive_fix"], "복구가 막힘", FACTS["why_naive_fails"]),
    success=SUCCESS,
    clarify="그 밖의 조건은 위와 같습니다.",
    leading=("식별자",),
    # SUCCESS["alternatives"] — '중복 저장을 막고 복구를 유지하는 방법을 인정한다'
    alt_terms=("복구를 유지",),
)
# 판을 고정한다 — 레포 CURRENT 가 올라가도 v4 꼴 가짜 응답 테스트가 v4 로 돈다
V4 = {"interview_incident_extended": 4, "interview_answer": 4, "interview_answer_check": 2}
V5 = {**V4, "interview_incident_extended": 5}
REWRITTEN = (
    "근거 없이 재시도를 끄기만 함"  # ④ 답(FACTS naive_fix '재시도 금지')을 옮기지 않은 흔한 대응
)


def incident(**update: Any) -> PublicIncident:
    """끝난 상태의 사례 (가상) — 회사 사례 id, 태그·함정 있는 조치, '원래 → 바꿀 것' 표면."""
    return case().model_copy(
        update={
            "incident_id": "co:sw.backend:0123456789ab",
            "org": "[ORG_1]",
            "verified": False,
            "accepted_fixes": [
                "[복구] 요청 식별자를 검증해 같은 요청이면 처음 결과를 돌려준다 — 조건: 식별자는 주문 번호로",
                "[재발 방지] 중복 저장을 막으면서 복구를 유지하는 처리 — 함정: 재시도를 막기만 함",
            ],
            "surface": ["배송 상태 기록 → 결제 승인 기록"],
            **update,
        }
    )


def scored(
    inc: PublicIncident,
    d: Dialogue = SELF,
    view: dict[str, Any] | None = None,
    *,
    completed: bool = False,
) -> Result:
    r = Result(id=d.id, tags=[], incident=inc.model_dump(mode="json"), completed=completed)
    score_incident(r, d, view)
    return r


def ended(trap: dict[str, Any] | None = None, success: bool = True) -> dict[str, Any]:
    """끝난 상태의 칸 가운데 지표가 읽는 것 (서비스 view 의 state 칸)."""
    return {
        "trap_answers": trap
        if trap is not None
        else {
            "attempted_fix": FACTS["naive_fix"],
            "observed_result": "복구가 막힘",
            "why_failed": FACTS["why_naive_fails"],
            "unknown": False,
        },
        "success_answers": SUCCESS if success else None,
    }


def good(**update: Any) -> Result:
    """기준을 모두 채우는 끝난 대화 — 정리 턴이 켜진 판에서 한 번 성공."""
    r = scored(incident(naive_fix=REWRITTEN, **update), view=ended(), completed=True)
    r.cleanup_on, r.cleanup = True, [True]
    return r


# ================================================================ 표본·심은 값


def test_samples_are_fictional_and_split() -> None:
    assert len(dialogues("dev")) == 5 and len(dialogues("test")) == 5
    assert len({d.id for d in DIALOGUES}) == len(DIALOGUES)
    for d in DIALOGUES:
        assert d.company.startswith("(주)가상") and set(d.facts) == {
            "symptom",
            "root_cause",
            "accepted_fixes",
            "conditions",
        }
        text = d.opening + " ".join(d.facts.values())
        assert "@" not in text or "example.com" in text


def test_alt_terms_are_specific_and_planted_on_every_dialogue() -> None:
    """심은 대안 말 — 담당자가 ⑤ 에 내는 대안 글에는 있고, ③·④ 에서 한 말(조치·증상·원인·조건·처음 대응)에는 없다. 짧은 일반어('미리'·
    '취소'·'복사')는 다른 조치 글에도 걸리므로 4자 이상이거나 두 낱말 이상만 (반박 검토)."""
    for d in DIALOGUES:
        assert d.alt_terms, d.id
        assert any(mentions(t, d.success["alternatives"]) for t in d.alt_terms), d.id
        told = " ".join(
            [
                d.opening,
                *d.facts.values(),
                *(
                    (d.trap.attempted_fix, d.trap.observed_result, d.trap.why_failed)
                    if d.trap
                    else ()
                ),
            ]
        )
        assert not [t for t in d.alt_terms if mentions(t, told)], d.id
        short = [t for t in d.alt_terms if len(t.split()) < 2 and len(t.replace(" ", "")) < 4]
        assert not short, (d.id, short)


def test_infer_field_and_leading() -> None:
    assert infer_field(
        "원인을 좁힐 때 확인한 로그는 무엇이었나요?", ["root_cause", "conditions"]
    ) == (
        "root_cause",
        True,
    )
    assert infer_field("더 알려 주세요", ["conditions", "accepted_fixes"]) == (
        "accepted_fixes",
        False,
    )
    assert leading_in("요청 식별 키가 없었나요?", "중복 결제", ("식별 키",)) == ["식별 키"]
    assert leading_in("요청 식별 키가 없었나요?", "요청 식별 키 가 없어서", ("식별 키",)) == []


# ================================================================ 기준


def test_criteria_are_fixed_before_the_run() -> None:
    """사례 v5 통과 기준 — plan_bundle_c §4.3 을 실행 전에 코드 상수로 고정 (+ 끝난 사례가 빠진 표본 보호). 유도(leading)는 보고만 (§5-11)."""
    assert CRITERIA == {
        "completion": (">=", 0.8),
        "reasks": ("<=", 1),
        "unavailable_ratio": ("<=", 0.2),
        "incident_missing": ("<=", 0),
        "incident_fix_tagged": (">=", 0.9),
        "fix_trap_cases": (">=", 0.75),
        "alt_reflected": (">=", 0.8),
        "cleanup_ok": (">=", 0.8),
        "naive_raw": ("<=", 0),
        "incident_symptom_condition": ("<=", 0),
        "symptom_leading": ("<=", 0),
        "incident_rule_clean": (">=", 0.8),
        "surface_arrow": (">=", 0.8),
        "incident_cjk": ("<=", 0),
    }
    assert "leading" not in CRITERIA


def test_summary_passes_a_good_v5_dialogue() -> None:
    ok = summarize([good()])
    assert ok["passed"], {k: c for k, c in ok["criteria"].items() if c["pass"] is False}
    assert ok["cleanup_ok"] == 1.0 and ok["incident_missing"] == 0
    raw = scored(
        case().model_copy(
            update={"symptom": "재시도 때 중복 저장\n발생 조건: 응답 유실 뒤 재시도 시"}
        ),
        completed=True,
    )
    bad = summarize([raw])
    assert not bad["passed"] and not bad["criteria"]["incident_fix_tagged"]["pass"]
    assert not bad["criteria"]["incident_symptom_condition"]["pass"]


# ================================================================ ⑤ 정리 턴


def test_cleanup_ok_is_not_applicable_only_when_the_turn_is_off() -> None:
    """v4(정리 턴 꺼짐)만 n/a. v5 구조 판에서 한 번도 불리지 않으면 미달(사유 적기), 불렸으면 성공 비율."""
    v4 = good()
    v4.cleanup_on, v4.cleanup = False, []
    off = summarize([v4])
    assert off["cleanup_ok"] is None and off["criteria"]["cleanup_ok"]["pass"] is None
    assert "꺼짐" in off["criteria"]["cleanup_ok"]["note"] and off["passed"]
    silent = good()
    silent.cleanup = []
    m = summarize([silent])
    assert m["cleanup_ok"] == 0.0 and m["criteria"]["cleanup_ok"]["pass"] is False
    assert (
        m["criteria"]["cleanup_ok"]["note"] == "정리 턴이 켜진 판인데 호출 0번" and not m["passed"]
    )
    half = good()
    half.cleanup = [True, False]
    assert summarize([half])["cleanup_ok"] == 0.5


def test_cleanup_switch_follows_the_service_rule(tmp_path: Path) -> None:
    """정리 턴 켜짐은 서비스와 같은 규칙 — 사례 판 출력이 v5 구조일 때만 (interview.service._incident_cleanup_on)."""
    for versions, on in ((V4, False), (V5, True)):
        prompts = registry(tmp_path / str(on), versions)
        service = InterviewService.__new__(InterviewService)  # 판 규칙만 본다 — 저장소·LLM 없이
        assert cleanup_enabled(prompts) is on
        assert service._incident_cleanup_on(prompts) is on


async def test_watch_cleanup_records_each_turn_and_keeps_behaviour() -> None:
    class Service:
        def __init__(self, *results: Any) -> None:
            self.results = list(results)

        async def _cleanup_incident(self, state: Any, mapping: Any) -> bool:
            item = self.results.pop(0)
            if isinstance(item, Exception):
                raise item
            return bool(item)

    sink: list[bool] = []
    service = Service(True, False, RuntimeError("가상"))
    assert watch_cleanup(service, sink)
    assert await service._cleanup_incident("s", "m") is True
    assert await service._cleanup_incident("s", "m") is False
    with pytest.raises(RuntimeError):
        await service._cleanup_incident("s", "m")
    assert sink == [True, False, False]
    assert not watch_cleanup(
        object(), []
    )  # 메서드가 없으면 감싸지 않는다 (켜진 판이면 호출 0번 → 미달)
    assert hasattr(InterviewService, CLEANUP_METHOD)  # 서비스가 이 이름을 지킨다


# ================================================================ 분모


def test_no_finished_case_or_trap_dialogue_is_not_a_pass() -> None:
    """끝난 사례가 0건이면 사례 칸 지표, ④ 를 낸 대화가 0건이면 함정·원문 지표가 n/a (표본 없음) — 0 건이라 통과로 보지 않는다."""
    m = summarize([Result(id="x", tags=[], completed=False)])
    for key in ("incident_symptom_condition", "symptom_leading", "incident_cjk", "surface_arrow"):
        assert m[key] is None and m["criteria"][key]["pass"] is None, key
        assert m["criteria"][key]["note"] == "표본 없음 — 끝난 사례 0건"
    assert m["criteria"]["naive_raw"]["note"] == "표본 없음 — ④ 처음 대응을 낸 대화 0건"
    assert not m["passed"]  # 완성률 미달
    unknown = scored(
        incident(naive_fix=REWRITTEN),
        view=ended(trap={"unknown": True, "attempted_fix": ""}),
        completed=True,
    )
    t = summarize([unknown])
    assert t["naive_raw"] is None and t["fix_trap_cases"] is None
    assert t["criteria"]["fix_trap_cases"]["note"].startswith("표본 없음")


def test_a_completed_dialogue_without_a_case_fails() -> None:
    """확인까지 갔는데 끝난 사례가 없으면 사례 칸 지표의 분모가 빠진 것 — 미달로 표시."""
    lost = Result(id="y", tags=[], completed=True)
    m = summarize([good(), lost])
    assert m["incident_missing"] == 1 and m["incident_samples"] == 1
    assert m["criteria"]["incident_missing"]["pass"] is False and not m["passed"]
    assert "2건 가운데 1건" in m["criteria"]["incident_missing"]["note"]


def test_empty_fixes_and_surface_count_as_failures() -> None:
    """정답 조치가 0개·표면이 빈 사례를 분모에서 빼지 않고 미달 하나로 센다."""
    no_fix = scored(incident(accepted_fixes=[]), completed=True)
    no_surface = scored(incident(surface=[]), completed=True)
    full = scored(incident(), completed=True)
    m = incident_metrics([no_fix, no_surface, full])
    assert m["incident_fix_tagged"] == round((0 + 2 + 2) / (1 + 2 + 2), 3)
    assert m["surface_arrow"] == round((1 + 0 + 1) / (1 + 1 + 1), 3)
    s = summarize([no_surface])
    assert s["surface_arrow"] == 0.0 and s["criteria"]["surface_arrow"]["pass"] is False
    assert s["criteria"]["surface_arrow"]["note"] == "표면이 빈 사례 1건을 미달로 셈"
    f = summarize([no_fix])
    assert f["incident_fix_tagged"] == 0.0
    assert f["criteria"]["incident_fix_tagged"]["note"] == "정답 조치 0개 사례 1건을 미달로 셈"


# ================================================================ 사례 칸 지표 — 통과 꼴·미달 꼴


def test_fix_tags_and_traps() -> None:
    first = scored(incident(), view=ended())
    assert (first.fixes, first.fixes_tagged, first.fixes_trap) == (2, 2, 1) and first.trap_attempted
    plain = scored(case(), view=ended())  # v4 꼴 — 태그·함정 없음
    assert (plain.fixes, plain.fixes_tagged, plain.fixes_trap) == (1, 0, 0)
    m = incident_metrics([first, plain])
    assert m["incident_fix_tagged"] == round(2 / 3, 3)
    assert m["fix_trap_cases"] == 0.5 and m["trap_cases"] == 2
    # ④ 를 모른다고 한 대화는 함정 지표 분모에 넣지 않는다
    unknown = scored(case(), view=ended(trap={"unknown": True, "attempted_fix": ""}))
    assert not unknown.trap_attempted and unknown.naive_raw is None
    assert incident_metrics([first, unknown])["fix_trap_cases"] == 1.0


def test_alt_reflected_reads_fixes_without_the_trap_text() -> None:
    reflected = scored(incident(), view=ended())
    assert reflected.alt_reflected is True
    only_in_trap = incident(
        accepted_fixes=["[복구] 요청 식별자를 검증한다 — 함정: 복구를 유지하지 않고 재시도를 막음"]
    )
    assert without_trap(only_in_trap.accepted_fixes[0]) == "[복구] 요청 식별자를 검증한다"
    assert alt_reflected(only_in_trap, SELF.alt_terms) is False
    assert scored(only_in_trap, view=ended()).alt_reflected is False
    # ⑤ 를 내지 않은 대화는 분모에 넣지 않는다
    assert scored(incident(), view=ended(success=False)).alt_reflected is None
    m = incident_metrics([reflected, scored(only_in_trap, view=ended())])
    assert m["alt_reflected"] == 0.5


def test_naive_raw_counts_near_copies_of_the_trap_answer() -> None:
    """④ 답 원문 그대로 — 공백·문장부호만 다르거나 글 닮음 0.9 이상이면 그대로로 센다 (완전 일치만 보면 마침표 하나로 빠진다)."""
    assert same_text("재시도 금지", "재시도  금지.") and same_text(
        "재시도를 껐다", "재시도를, 껐다!"
    )
    assert same_text("앱의 자동 재시도를 껐습니다", "앱의 자동 재시도를 껐습니다요")  # 닮음 ≥ 0.9
    assert not same_text("재시도 금지", REWRITTEN) and not same_text("", "가")
    raw = scored(incident(naive_fix=FACTS["naive_fix"] + "."), view=ended())
    rewritten = scored(incident(naive_fix=REWRITTEN), view=ended())
    assert raw.naive_raw is True and rewritten.naive_raw is False
    assert incident_metrics([raw, rewritten])["naive_raw"] == 1
    assert scored(incident()).naive_raw is None  # 끝난 상태 없이는 대조하지 않는다


def test_symptom_condition_and_leading() -> None:
    tail = scored(incident(symptom=FACTS["symptom"] + "\n발생 조건: 응답 유실 뒤 재시도 시"))
    leading = scored(incident(symptom="요청 식별자 없이 재시도 때 중복 저장"))
    clean = scored(incident())
    assert tail.symptom_condition and not clean.symptom_condition
    assert leading.symptom_leading == ["식별자"] and clean.symptom_leading == []
    m = incident_metrics([tail, leading, clean])
    assert m["incident_symptom_condition"] == 1 and m["symptom_leading"] == 1


def test_rule_clean_surface_and_cjk() -> None:
    clean = scored(incident())
    assert clean.incident_problems == [] and (clean.surface, clean.surface_arrow) == (1, 1)
    messy = scored(
        incident(
            surface=["결제 서버", "요청 식별자 → 다른 업종 키"],
            hidden_terms=["요청 식별자"],
            title="중복 저장 事例",
        )
    )
    assert messy.incident_problems and (messy.surface, messy.surface_arrow) == (2, 1)
    assert messy.incident_cjk == ["title"]
    m = incident_metrics([clean, messy])
    assert m["incident_rule_clean"] == 0.5 and m["surface_arrow"] == round(2 / 3, 3)
    assert m["incident_cjk"] == 1


def test_m4_fields_are_reported() -> None:
    filled = scored(
        incident(source_literals=["timeout 3s"], hypotheses=["네트워크 장비 고장 — 제외"])
    )
    empty = scored(incident())
    m = incident_metrics([filled, empty])
    assert m["source_literals_filled"] == 1 and m["hypotheses_filled"] == 1
    assert not {"source_literals_filled", "hypotheses_filled", "trap_cases"} & set(CRITERIA)


def test_incident_content_metrics_on_the_v4_form() -> None:
    """#351 기준값 꼴: v4 사례(태그 없는 조치·증상 꼬리)는 사례 칸 기준에서 미달."""
    raw = case().model_copy(
        update={"symptom": "재시도 때 중복 저장\n발생 조건: 응답 유실 뒤 재시도 시"}
    )
    r = Result(id="x", tags=[], incident=raw.model_dump(mode="json"))
    score_incident(r)
    assert r.fixes == 1 and r.fixes_tagged == 0 and r.symptom_condition
    assert any("태그 없음" in p for p in r.incident_problems)
    m = incident_metrics([r, Result(id="y", tags=[])])
    assert m["incident_samples"] == 1 and m["incident_fix_tagged"] == 0.0
    assert m["incident_rule_clean"] == 0.0 and m["incident_symptom_condition"] == 1


# ================================================================ 판 고정·meta·리포트


def test_parse_versions_default_to_the_repo_current() -> None:
    current = current_versions(V4)
    assert parse_versions(None) == current
    assert parse_versions("incident=4", ["incident=5", "check=2"]) == {
        **current,
        "interview_incident_extended": 5,
        "interview_answer_check": 2,
    }
    with pytest.raises(ValueError, match="task=N"):
        parse_versions(None, ["incident"])


def meta_for(tmp: Path, versions: dict[str, int], results: Any = (), **git: Any) -> dict[str, Any]:
    """실행처럼 — 고정 레지스트리를 만들고 그 레지스트리에서 판 기록·정리 턴 켜짐을 계산해 meta 를 만든다."""
    prompts = registry(tmp, versions)
    state = {"head": "e" * 40, "dirty": False, "changed": 0, "changed_paths": []} | git
    return report_meta(
        versions,
        {"interview_incident_extended": versions["interview_incident_extended"]},
        prompt_refs(prompts, versions),
        results,
        cleanup_on=cleanup_enabled(prompts),
        git=state,
    )


def test_report_meta_records_what_the_run_used(tmp_path: Path) -> None:
    r = good()
    r.prompts_used = ["interview_answer@4", "interview_incident_extended@5"]
    meta = meta_for(tmp_path, V5, [r, Result(id="z", tags=[], cleanup=[False])])
    assert meta["versions"] == V5 and meta["pins"] == {"interview_incident_extended": 5}
    assert meta["prompts"]["interview_incident_extended"]["version"] == 5
    assert meta["prompts_used"] == ["interview_answer@4", "interview_incident_extended@5"]
    assert meta["cleanup"] == {"on": True, "calls": 2}
    assert meta["criteria_sha256"] == {"incident": criteria_sha256(CRITERIA)}
    assert meta_for(tmp_path / "v4", V4)["cleanup"] == {"on": False, "calls": 0}


def test_report_shows_verdicts_pins_cleanup_and_warnings(tmp_path: Path) -> None:
    from eval.interview.run_eval import render

    r = good()
    r.cleanup = [True, False]
    meta = meta_for(tmp_path, V5, [r])
    md = render("dev", V5, "opencode:qwen3.8-flash", summarize([r]), [r], show=True, meta=meta)
    assert (
        "| cleanup_ok | 0.5 | >= 0.8 | 미달 |" in md
        and "| alt_reflected | 1.0 | >= 0.8 | 통과 |" in md
    )
    assert "- 고정(--pin): interview_incident_extended=5" in md
    assert "- ⑤ 정리 턴: 켜짐 (사례 판 v5 구조) · 호출 2번" in md and "경고" not in md
    assert "보고만: 유도 0" in md and "| self-check | O |" in md and "- 정답 조치: [복구]" in md
    empty = summarize([Result(id="x", tags=[])])
    dirty = meta_for(tmp_path / "d", V4, head="f" * 40, dirty=True, changed=2)
    md = render("dev", V4, "opencode:qwen3.8-flash", empty, [], show=False, meta=dirty)
    assert "**경고: 작업 트리에 커밋하지 않은 변경 2건" in md
    assert "| naive_raw | n/a | <= 0 | n/a (표본 없음 — ④ 처음 대응을 낸 대화 0건) |" in md
    assert "| cleanup_ok | n/a | >= 0.8 | n/a (정리 턴 꺼짐" in md


def test_test_split_hides_dialogue_and_output_fields() -> None:
    names = {f.name for f in fields(Result)}
    assert set(TEST_HIDDEN) <= names
    assert {"transcript", "incident", "symptom_leading", "failure"} <= set(TEST_HIDDEN)


def test_registry_pins_a_version_without_current(tmp_path: Path) -> None:
    """CURRENT 가 아닌 판(사례 v4 — 2026-12-01 CURRENT 는 v5)도 고정한 판으로 — 레포 CURRENT 는 그대로."""
    repo_current = (Path("prompts") / "interview_incident_extended" / "CURRENT").read_text().strip()
    assert repo_current == "v5"
    for versions, ref in (
        (V4, "interview_incident_extended@4"),
        (V5, "interview_incident_extended@5"),
    ):
        prompts = registry(tmp_path / ref, versions)
        assert prompts.get("interview_incident_extended").ref == ref
    assert (
        Path("prompts") / "interview_incident_extended" / "CURRENT"
    ).read_text().strip() == repo_current


# ================================================================ 실행 경로 (가짜 LLM)


async def test_v4_flow_passes_the_dialogue_criteria_but_not_the_content_ones(
    tmp_path, detectors: Detectors
) -> None:
    backend = CapturingBackend()
    ask = IncidentInterviewOutput(
        missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
    )
    # 질문 → 초안(해결 조치 인용이 아직 없어 다시 물음) → 초안(처음 대응만 빠짐) → 처음 대응 반영 → 기준 답안 → 검증
    outputs = (
        ask,
        complete_output(),
        complete_output(),
        complete_output(),
        answer_output(),
        check_output(),
    )
    for output in outputs:
        backend.push(Completion(output.model_dump_json()))
    result = await run_dialogue(
        SELF, llm=LLMClient({"opencode": backend}), detectors=detectors, versions=V4
    )
    assert result.failure == "" and result.completed and result.end_stage == "competencies"
    assert result.reasks == [] and result.leading == [] and result.unavailable == 0
    assert result.validation_passed is True and result.incident_turns == 2
    assert len(backend.prompts) == len(outputs)
    # v4 는 ⑤ 정리 턴이 꺼진 판 — 불리지 않고 n/a
    assert not result.cleanup_on and result.cleanup == []
    assert result.prompts_used == [
        "interview_answer@4",
        "interview_answer_check@2",
        "interview_incident_extended@4",
    ]
    summary = summarize([result])
    judged = summary["criteria"]
    assert all(judged[k]["pass"] for k in ("completion", "reasks", "unavailable_ratio"))
    assert summary["completion"] == 1.0 and summary["cleanup_ok"] is None
    assert judged["incident_fix_tagged"]["pass"] is False and not summary["passed"]
    assert (
        summary["incident_symptom_condition"] == 0
    )  # 발생 조건은 증상이 아니라 사례 인터뷰 글에 (H1)


def _v5_case(**update: Any) -> IncidentDraftV5:
    return IncidentDraftV5(
        **{
            "title": "중복 저장 사례",
            "symptom": FACTS["symptom"],
            "root_cause": FACTS["root_cause"],
            "naive_fix": REWRITTEN,
            "why_naive_fails": FACTS["why_naive_fails"],
            "key_insight": "요청 식별자의 검증 여부",
            "deep_structure": "동일 요청을 다시 처리하지 않는다",
            "surface": ["배송 상태 기록 → 결제 승인 기록"],
            "accepted_fixes": [FixDraft(tag="복구", action=FACTS["accepted_fixes"])],
            **update,
        }
    )


def _v5(**update: Any) -> IncidentInterviewOutputV5:
    return IncidentInterviewOutputV5(
        **{
            "incident": _v5_case(),
            "conditions": FACTS["conditions"],
            "evidence": {k: [v] for k, v in FACTS.items()},
            **update,
        }
    )


async def test_v5_flow_counts_the_cleanup_turn_and_passes(tmp_path, detectors: Detectors) -> None:
    """사례 v5 판 고정 — ③ 초안·④·⑤ 정리 턴(대안을 함정 있는 조치로)·기준 답안·검증까지 서비스 그대로. 감싼 정리 턴이 한 번 성공으로
    세지고, 대안 반영·태그·함정·④ 원문 대조가 모두 통과한다."""
    backend = CapturingBackend()
    ask = IncidentInterviewOutputV5(
        missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
    )
    cleaned = _v5(
        incident=_v5_case(
            accepted_fixes=[
                FixDraft(
                    tag="복구", action=FACTS["accepted_fixes"], condition=SUCCESS["invariants"]
                ),
                FixDraft(
                    tag="재발 방지",
                    action="중복 저장을 막으면서 복구를 유지하는 처리",
                    trap="재시도를 막기만 함",
                ),
            ]
        ),
        evidence={k: [v] for k, v in FACTS.items()}
        | {"accepted_fixes": [FACTS["accepted_fixes"], "중복 저장을 막고 복구를"]},
    )
    outputs = (ask, _v5(), _v5(), _v5(), cleaned, answer_output(), check_output())
    for output in outputs:
        backend.push(Completion(output.model_dump_json()))
    result = await run_dialogue(
        SELF, llm=LLMClient({"opencode": backend}), detectors=detectors, versions=V5
    )
    assert result.failure == "" and result.completed, result.failure
    assert len(backend.prompts) == len(outputs)
    assert result.cleanup_on and result.cleanup == [True]
    assert result.alt_reflected is True and result.naive_raw is False and result.trap_attempted
    assert (result.fixes, result.fixes_tagged, result.fixes_trap) == (2, 2, 1)
    assert "interview_incident_extended@5" in result.prompts_used
    summary = summarize([result])
    assert summary["passed"], {k: c for k, c in summary["criteria"].items() if c["pass"] is False}
    assert summary["cleanup_ok"] == 1.0 and summary["alt_reflected"] == 1.0


async def test_retries_and_failures_are_counted(tmp_path, detectors: Detectors) -> None:
    backend = CapturingBackend()
    for _ in range(3):  # 같은 단계를 2번까지 다시 보낸 뒤 포기
        backend.push(Completion("broken"), Completion("broken"))
    result = await run_dialogue(
        SELF, llm=LLMClient({"opencode": backend}), detectors=detectors, versions=V4
    )
    assert not result.completed and result.unavailable == 3 and result.llm_steps == 3
    assert "InterviewUnavailable" in result.failure
    summary = summarize([result, Result(id="x", tags=[], completed=True, llm_steps=1)])
    assert summary["completion"] == 0.5 and not summary["passed"]
    assert summary["criteria"]["unavailable_ratio"]["pass"] is False


async def test_a_return_from_trap_to_incident_is_not_a_failure(
    tmp_path, detectors: Detectors
) -> None:
    """#308 할 일 (#300·#307): ④ 처음 대응을 낸 뒤 다른 칸이 빠졌으면 서비스가 ③ 으로 돌려보낸다. 평가 실행기는 ⑤ 만 기다려
    '끝 단계 incident_interview' 실패로 셌다 — 빠진 칸에 다시 답하고 이어 가며 복귀 횟수를 남긴다."""
    backend = CapturingBackend()
    ask = IncidentInterviewOutput(
        missing_fields=["root_cause"], question="원인은 어떻게 확인했나요?"
    )
    # 질문 → 초안(다시 물음) → 초안(처음 대응만 빠짐 → ④) → ④ 뒤 다시 질문(→ ③) → 초안 → 기준 답안 → 검증
    outputs = (
        ask,
        complete_output(),
        complete_output(),
        ask,
        complete_output(),
        answer_output(),
        check_output(),
    )
    for output in outputs:
        backend.push(Completion(output.model_dump_json()))
    result = await run_dialogue(
        SELF, llm=LLMClient({"opencode": backend}), detectors=detectors, versions=V4
    )
    assert result.failure == "" and result.completed and result.end_stage == "competencies"
    assert result.trap_returns == 1
    assert summarize([result])["trap_returns"] == 1
