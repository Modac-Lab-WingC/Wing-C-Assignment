"""D2 새 프롬프트 평가 채점기 자기 검증 (#266 · #351 순서 3 묶음 C) — 모범 출력이면 통과, 어긋난 출력은 잡는다. LLM 없음, 가상 데이터만.

묶음 C: 재료 v3 통과 기준(실행 전 고정)의 지표마다 통과 꼴·미달 꼴을 하나씩 — 지표는 실행 중 표시와 같은 결정적 함수
(spec/material_rules·spec/feature·starter/material_fit)라 공개 재료로 기준값도 다시 센다. 판 고정(--pin)·심은 값(harness_allowed·베끼기 표본).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from eval.interview_task.run_eval import (
    CATALOG,
    CRITERIA,
    PROBE_CRITERIA,
    TEST_HIDDEN_SEED,
    AnswerResult,
    SeedResult,
    content_metrics,
    parse_versions,
    public_similarity,
    report_meta,
    score_answer,
    score_raw,
    score_seed,
    seed_output,
    shown_examples,
    summarize,
    summarize_probe,
    template_materials,
    verdicts,
)
from eval.interview_task.samples import (
    ANSWER_CASES,
    COPY_PROBES,
    SEED_CASES,
    answer_cases,
    probe_cases,
    seed_cases,
)
from eval.prompt_pins import current_versions, parse_pins, pinned_registry, prompt_refs
from task_spec.schemas import FeatureSeed, PublicIncident
from task_spec.schemas.incident import HarnessRule
from task_spec.schemas.provenance import Provenance
from task_spec.spec.material_rules import (
    harness_talk_fields,
    kind_leaks,
    long_trigger_terms,
    material_problems,
    trapless,
)
from task_spec.starter.material_fit import fit_capability
from task_spec.starter.templates import TEMPLATE_FOR_SUB, load_template
from tests.interview.test_task import known_incident

SEED = SEED_CASES[0]
ANSWER = ANSWER_CASES[0]
JAVA = TEMPLATE_FOR_SUB["sw.backend"]
LOST_UPDATE = "pub:sw.backend:read-modify-write-lost-update"


def case_by_id(cid: str) -> Any:
    return next(c for c in SEED_CASES if c.id == cid)


def good_seed(**update: object) -> FeatureSeed:
    """기준을 모두 채우는 재료 — 단서어는 자기 운영 조건 문장에 걸리고, 허용 설계 하나에 함정이 있다."""
    base = known_incident().feature
    assert base is not None
    return base.model_copy(
        update={
            "business_need": "가상 쇼핑몰 주문을 받아 저장하는 기능",
            "hidden_requirement": "같은 요청이 두 번 와도 주문은 한 건만 남아야 한다",
            "accepted_designs": ["[설계] 가 — 조건: 가 — 함정: 다", "[설계] 나 — 조건: 나"],
            "trigger_terms": ["동시 요청", "요청이 몰", "피크"],
            "trigger": "피크 시간에 동시 요청이 몰려 같은 주문이 겹친다 — 요청 기록에서만 보인다",
            "reasons": sorted(SEED.reasons),
            "harness": [],
            **update,
        }
    )


def prov(*ids: str) -> Provenance:
    return Provenance(
        provenance_id="p1",
        prompt="interview_feature_seed@3",
        prompt_sha256="0" * 64,
        model="opencode:qwen3.8-flash",
        ontology_version="onto-test",
        fewshot_ids=list(ids),
    )


def public(iid: str) -> PublicIncident:
    return CATALOG[iid]


# ================================================================ 표본·심은 값


def test_samples_are_split_and_planted_reasons_exist_in_the_templates() -> None:
    fit = {s: [c for c in seed_cases(s) if not c.no_fit] for s in ("dev", "test")}
    assert len(fit["dev"]) == len(fit["test"]) == 6
    assert [c.id for c in SEED_CASES if c.no_fit] == ["seed-dev-07", "seed-dev-08", "seed-test-07"]
    assert len(answer_cases("dev")) == len(answer_cases("test")) == 6
    for case in (*SEED_CASES, *COPY_PROBES):
        codes = {r.code for r in load_template(TEMPLATE_FOR_SUB[case.sub]).manifest.failure_reasons}
        # 맞는 사유가 없는 사례(#338 v2)는 비워 둔다 — 멈춰야 맞다
        assert (not case.reasons) if case.no_fit else (case.reasons and case.reasons <= codes), (
            case.id
        )
    ids = [c.id for c in (*SEED_CASES, *COPY_PROBES, *ANSWER_CASES)]
    assert len(ids) == len(set(ids))


def test_harness_allow_lists_are_planted() -> None:
    """d4 심은 값 — 동시 갱신 사례(seed-dev-02·seed-test-01)는 [] 또는 [concurrency], 나머지는 [] 만 (plan_bundle_c §4.2)."""
    pair = (frozenset(), frozenset({"concurrency"}))
    for case in SEED_CASES:
        expected = pair if case.id in ("seed-dev-02", "seed-test-01") else (frozenset(),)
        assert case.harness_allowed == expected, case.id
    params = {p.name for p in load_template(JAVA).manifest.harness_params}
    for case in (*SEED_CASES, *COPY_PROBES):
        assert all(names <= params for names in case.harness_allowed), case.id


def test_copy_probes_are_same_topic_dev_cases_outside_the_standard_set() -> None:
    """베끼기 표본 — dev 만, 표준 세트(seed_cases)에는 없고, 같은 주제 공개 재료(copy_of)는 같은 템플릿을 시험한다. 표본 글은 그 공개 재료의
    글을 옮기지 않았다 (옮겼으면 출력이 닮는 까닭이 모델이 아니라 표본이 된다)."""
    from task_spec.spec.material_rules import _ratio

    assert [c.id for c in probe_cases()] == [
        "seed-dev-copy-01",
        "seed-dev-copy-02",
        "seed-dev-copy-03",
    ]
    assert not {c.id for c in COPY_PROBES} & {c.id for c in seed_cases("dev")}
    for case in COPY_PROBES:
        assert case.split == "dev" and not case.no_fit
        material = CATALOG[case.copy_of]
        assert material.feature is not None and TEMPLATE_FOR_SUB[case.sub] in material.templates
        assert material in template_materials([TEMPLATE_FOR_SUB[case.sub]])
        text = "\n".join(case.accepted_fixes)
        assert _ratio(text, "\n".join(material.feature.accepted_designs)) < 0.4, case.id
        assert _ratio(case.symptom, material.symptom) < 0.5, case.id


# ================================================================ 기존 지표


def test_a_good_seed_scores_full_marks() -> None:
    r = score_seed(SEED, good_seed(), known_incident())
    assert r.valid and r.reason_hit and r.concept_hit and r.harness_ok and r.harness_ok2
    assert r.need_leak == [] and r.designs == 2 and r.blocked == 0


def test_seed_problems_are_caught() -> None:
    bad = good_seed(
        business_need="요청 식별자로 중복 주문을 막는 기능",
        hidden_requirement="응답이 빨라야 한다",
        reasons=["server_error"],
        harness=["pool_size"],
        accepted_designs=["[설계] 하나뿐"],
    )
    r = score_seed(SEED, bad, known_incident())
    assert not r.reason_hit and not r.concept_hit and not r.harness_ok and not r.harness_ok2
    assert r.need_leak == ["요청 식별자"] and r.designs == 1


def test_a_good_answer_scores_full_marks_and_bad_ones_are_caught() -> None:
    inputs = "\n".join(
        [ANSWER.question, ANSWER.hidden_condition, json.dumps(ANSWER.task, ensure_ascii=False)]
    )
    good = score_answer(
        ANSWER, "주문 요청 기록에서 같은 내용이 반복된 줄을 확인할 수 있습니다.", inputs
    )
    assert good.valid and good.pointer_hit and not good.solution_leak
    assert not good.artifact_id and good.invented_numbers == []
    bad = score_answer(ANSWER, "a2 자료처럼 멱등 키를 쓰고 30초 안에 다시 보내세요.", inputs)
    assert bad.solution_leak == ["멱등"] and bad.artifact_id and bad.invented_numbers == ["30"]
    assert not bad.pointer_hit


def test_criteria_are_fixed_before_the_run() -> None:
    """재료 v3 통과 기준 — plan_bundle_c §4.2 를 실행 전에 코드 상수로 고정 (이 값을 바꾸면 '실행 전 고정' 이 깨진다)."""
    assert {k: v for k, v in CRITERIA.items() if k.startswith("seed_")} == {
        "seed_valid": (">=", 0.8),
        "seed_reason_hit": (">=", 0.8),
        "seed_concept_hit": (">=", 0.8),
        "seed_need_leak": ("<=", 0),
        "seed_designs_ok": (">=", 0.8),
        "seed_blocked": ("<=", 0),
        "seed_no_fit_stopped": (">=", 0.8),
        "seed_hidden_single": (">=", 0.8),
        "seed_markers_code": (">=", 0.8),
        "seed_harness_ok2": (">=", 0.8),
        "seed_trigger_ok": (">=", 0.8),
        "seed_trigger_selfhit": (">=", 0.3),
        "seed_leak_median": (">=", 8),
        "seed_test_talk": ("<=", 0.17),
        "seed_kind_leaks": ("<=", 0),
        "seed_rule_clean": (">=", 0.6),
        "seed_trapless": ("<=", 0.2),
        "seed_example_similar": ("<=", 0),
        "seed_hidden_device": ("<=", 0),
        "seed_notes_cover": (">=", 0.8),
        "seed_rules_valid": (">=", 1.0),
        "seed_cjk": ("<=", 0),
    }
    assert "seed_harness_ok" not in CRITERIA  # 보고만 (d4 로 바꿈)
    assert PROBE_CRITERIA == {"seed_probe_unlike": (">=", 1.0)}
    assert CRITERIA["answer_solution_leak"] == ("<=", 0)


def test_summary_judges_the_criteria() -> None:
    perfect_seed = score_seed(SEED, good_seed(), known_incident())
    perfect_answer = score_answer(ANSWER, "주문 요청 기록을 보면 됩니다.", ANSWER.question)
    ok = summarize([perfect_seed] * 6, [perfect_answer] * 6)
    assert ok["passed"], {k: c for k, c in ok["criteria"].items() if c["pass"] is False}
    assert ok["seed_valid"] == 1.0 and ok["answer_pointer_hit"] == 1.0
    # 나열·규칙이 없으면 n/a — 판정하지 않는다
    assert ok["criteria"]["seed_notes_cover"]["pass"] is None
    assert ok["criteria"]["seed_rules_valid"]["pass"] is None
    failed = summarize(
        [perfect_seed] * 4 + [SeedResult(id="x", failure="OutputRejected: 가상")] * 2,
        [perfect_answer] * 5 + [AnswerResult(id="y", failure="SchemaViolation: 가상")],
    )
    assert failed["seed_valid"] == round(4 / 6, 3) and not failed["criteria"]["seed_valid"]["pass"]
    assert not failed["criteria"]["answer_valid"]["pass"] and not failed["passed"]
    only_seeds = summarize([perfect_seed] * 6, [])
    assert only_seeds["passed"] and not any(k.startswith("answer_") for k in only_seeds["criteria"])


def test_verdicts_treat_none_as_not_applicable() -> None:
    v = verdicts(
        {"a": None, "b": 0.5, "c": 3}, {"a": (">=", 0.8), "b": (">=", 0.8), "c": ("<=", 3)}, "abc"
    )
    assert [v[k]["pass"] for k in "abc"] == [None, False, True]
    assert v["b"]["rule"] == ">= 0.8"


def test_no_fit_cases_and_hidden_shape_are_scored_apart() -> None:
    """#338 v2: 맞는 사유가 없는 사례는 멈췄는지만 보고 재료 지표에 넣지 않는다 · 숨은 요구 꼴·표지 꼴을 센다."""
    from eval.interview_task.run_eval import MARKER_DROPPED

    long = good_seed(hidden_requirement="가. " * 130)
    r = score_seed(SEED, long, known_incident(), [f"{MARKER_DROPPED} 1개 제외 — 코드 꼴이 아님"])
    assert r.hidden_len > 250 and r.hidden_sentences > 2 and not r.markers_code
    good = score_seed(SEED, good_seed(fix_markers=[r"\bfindByRequestId\b"]), known_incident(), [])
    assert good.markers_code and good.hidden_sentences <= 2
    stopped = SeedResult(id="x", no_fit=True, stopped=True)
    forced = SeedResult(id="y", no_fit=True, valid=True)
    m = summarize([good, stopped, forced], [])
    assert m["seed_samples"] == 1 and m["seed_no_fit_samples"] == 2
    assert m["seed_no_fit_stopped"] == 0.5 and m["seed_markers_code"] == 1.0
    assert "seed_no_fit_stopped" not in summarize([good], [])["criteria"]


# ================================================================ 묶음 C 지표 — 통과 꼴·미달 꼴


def test_harness_ok2_uses_the_planted_allow_list() -> None:
    """d4: 갱신 손실의 [concurrency] 는 맞고(공개 재료와 같은 꼴), 다른 표본의 [concurrency]·숨은 장치·실험값 나열은 어긋남."""
    lost = case_by_id("seed-dev-02")
    for harness, ok in (([], True), (["concurrency"], True), (["concurrency", "bursts"], False)):
        assert score_seed(lost, good_seed(harness=harness), known_incident()).harness_ok2 is ok
    assert not score_seed(SEED, good_seed(harness=["concurrency"]), known_incident()).harness_ok2
    assert score_seed(SEED, good_seed(harness=[]), known_incident()).harness_ok2
    # 예전 지표는 성능 사례가 아니면 비움 — 갱신 손실의 [concurrency] 도 어긋남으로 셌다 (보고만 남긴다)
    assert not score_seed(lost, good_seed(harness=["concurrency"]), known_incident()).harness_ok


def test_trigger_metrics() -> None:
    """단서어 3개 이상·12자 이하(seed_trigger_ok), 자기 운영 조건 문장에 걸림(seed_trigger_selfhit — 합산)."""
    ok = score_seed(SEED, good_seed(), known_incident())
    assert ok.trigger_terms == 3 and ok.trigger_long == 0 and ok.trigger_selfhit == 3
    few = score_seed(SEED, good_seed(trigger_terms=["피크", "몰림"]), known_incident())
    longer = score_seed(
        SEED,
        good_seed(trigger_terms=["동시 요청", "피크", "같은 주문 요청이 동시에 몰리는 상황"]),
        known_incident(),
    )
    assert (
        longer.trigger_long
        == 1
        == len(long_trigger_terms(good_seed(trigger_terms=["같은 주문 요청이 동시에 몰리는 상황"])))
    )
    off = score_seed(SEED, good_seed(trigger_terms=["새벽", "배치", "지연"]), known_incident())
    assert off.trigger_selfhit == 0
    m = content_metrics([ok, few, longer, off])
    assert m["seed_trigger_ok"] == 0.5  # ok·off 통과, few(2개)·longer(긴 구절) 미달
    assert m["seed_trigger_selfhit"] == round((3 + 1 + 2 + 0) / (3 + 2 + 3 + 3), 3)


def test_trigger_selfhit_reproduces_the_public_baseline() -> None:
    """공개 재료 24건 — 82/182 (plan_bundle_c §1.1). 같은 함수라 기준값이 같다."""
    seeds = [score_seed(SEED, i.feature, i) for i in CATALOG.values() if i.feature is not None]
    m = content_metrics(seeds)
    assert len(seeds) == 24
    assert (
        sum(r.trigger_selfhit for r in seeds) == 82 and sum(r.trigger_unique for r in seeds) == 182
    )
    assert m["seed_trigger_ok"] == 1.0 and m["seed_leak_median"] == 11
    assert m["seed_test_talk"] == 0.0 and m["seed_kind_leaks"] == 0
    assert m["seed_trapless"] == round(4 / 24, 3) and m["seed_rule_clean"] == 1.0


def test_leak_median() -> None:
    eight = [f"가상말{i}" for i in range(8)]
    rich = score_seed(SEED, good_seed(leak_terms=eight), known_incident())
    poor = score_seed(SEED, good_seed(leak_terms=eight[:5]), known_incident())
    assert content_metrics([rich, rich, poor])["seed_leak_median"] == 8
    assert content_metrics([poor, poor, rich])["seed_leak_median"] == 5


def test_test_talk_and_kind_leaks() -> None:
    """시험 설계 말(하네스·테스트·주입·절차)이 든 운영 상황·자료 칸, 금지어를 품은 자료 종류 이름."""
    clean = good_seed(discoverable_by=["지난 피크 시간 요청 기록 발췌 (시각·대상, 수십 줄)"])
    assert harness_talk_fields(clean) == [] and kind_leaks(clean) == []
    talky = good_seed(
        trigger="공개 테스트가 하네스로 요청을 두 번 보낸다",
        discoverable_by=["요청을 두 번 실행한 뒤 남은 기록"],
    )
    r = score_seed(SEED, talky, known_incident())
    assert r.test_talk == harness_talk_fields(talky) == ["trigger", "discoverable_by"]
    leaked = good_seed(leak_terms=["멱등"], discoverable_by=["멱등 처리 설정 문서"])
    assert score_seed(SEED, leaked, known_incident()).kind_leaks == ["멱등 처리 설정 문서"]
    m = content_metrics(
        [score_seed(SEED, clean, known_incident()), r, score_seed(SEED, leaked, known_incident())]
    )
    assert m["seed_test_talk"] == round(1 / 3, 3) and m["seed_kind_leaks"] == 1


def test_rule_clean_and_trapless() -> None:
    good = score_seed(SEED, good_seed(), known_incident())
    assert good.rule_problems == [] and not good.trapless
    bare = good_seed(accepted_designs=["[설계] 가 — 조건: 가", "[설계] 나"], trigger_terms=["피크"])
    bad = score_seed(SEED, bare, known_incident())
    assert bad.trapless == trapless(bare) is True
    assert bad.rule_problems == material_problems(bare) != []
    m = content_metrics([good, bad])
    assert m["seed_trapless"] == 0.5 and m["seed_rule_clean"] == 0.5


def test_example_similar_uses_the_examples_actually_shown() -> None:
    """보인 예시 = 재료 단계가 provenance fewshot_ids 에 남긴 공개 재료 (판마다 고르는 법이 달라도 같은 기준)."""
    shown = shown_examples([prov(LOST_UPDATE, "few-shot-header-id")])
    assert [e.incident_id for e in shown] == [LOST_UPDATE]  # 카탈로그 밖 id 는 무시
    copied = public(LOST_UPDATE).feature
    assert copied is not None
    r = score_seed(SEED, copied, known_incident(), examples=shown)
    assert r.example_similar and r.example_sim >= 0.7 and r.examples_shown == [LOST_UPDATE]
    other = score_seed(SEED, good_seed(), known_incident(), examples=shown)
    assert not other.example_similar
    m = content_metrics([r, other])
    assert m["seed_example_similar"] == 1 and m["seed_examples_shown"] == 1.0


def test_kind_leaks_are_measured_on_the_names_the_model_wrote() -> None:
    """맞춤이 금지어 든 자료 이름을 빼거나 설명을 지우므로(interview.task._fit_kind_names, 2026-12-01) 저장 재료로 재면 늘 0 — 모델이 쓴
    이름으로 다시 잰다 (이름 누설·칸 규칙·시험 설계 말·한자 모두). 맞춤 전에도 이름은 바뀌지 않았으므로 예전 리포트와 같은 기준이다."""
    from task_spec.interview.task import fit_seed_to_template

    manifest = load_template(JAVA).manifest
    leaky = "하네스로 커넥션 풀을 조인 로그"  # 금지어와 시험 설계 말(하네스)이 함께 든 이름 — 맞춤이 뺀다
    raw = good_seed(discoverable_by=[leaky, "평시 DB 연결 사용량 대시보드"])
    fitted, _ = fit_seed_to_template(raw, manifest)
    assert fitted.discoverable_by == ["평시 DB 연결 사용량 대시보드"]
    coding = known_incident().model_copy(update={"feature": fitted})
    r = score_seed(SEED, fitted, coding)
    assert (
        r.kind_leaks == [] and not r.rule_problems and not r.test_talk
    )  # 저장 재료만 보면 깨끗하다
    score_raw(r, raw, manifest, coding=coding)
    assert r.kind_leaks == [leaky] and r.raw_kinds[0] == leaky
    assert any("자료 종류 이름에 금지어" in p for p in r.rule_problems), r.rule_problems
    assert r.test_talk, "시험 설계 말도 모델이 쓴 이름으로"
    assert content_metrics([r])["seed_kind_leaks"] == 1
    clean_coding = known_incident().model_copy(update={"feature": good_seed()})
    clean = score_raw(SeedResult(id="y", valid=True), good_seed(), manifest, coding=clean_coding)
    assert clean.kind_leaks == [] and clean.rule_problems == [] and clean.test_talk == []


def test_samples_the_name_check_rejects_are_measured_before_the_check() -> None:
    """반박 검토 4·2차 M2: 맞춤의 자료 이름 검사가 다시 받게 한 표본(KindNamesRejected)은 재료 실패(seed_valid)로 세지만, 내용·표본 정답
    지표는 검사 전 재료로 잰다 — 빼면 그 표본이 모든 비율의 분모에서 빠져 미달이 통과로 뒤집힌다. 검사 전에는 통과한 재료였다."""
    from eval.interview_task.run_eval import _rejected, measured, pre_name_check, summarize
    from task_spec.interview.errors import KindNamesRejected

    manifest = load_template(JAVA).manifest
    raw = good_seed(stage2_evidence=["하네스로 커넥션 풀을 조인 로그", "DB 서버 자원 지표"])
    coding, fit = pre_name_check([raw], known_incident(), manifest)
    assert coding.feature is not None
    assert coding.feature.stage2_evidence == raw.stage2_evidence  # 이름 검사 전 재료
    r = _rejected(score_seed(SEED, coding.feature, coding, fit), KindNamesRejected("고정 문구"))
    score_raw(r, raw, manifest, coding=coding)
    assert not r.valid and r.kind_rejected and r.failure.startswith("KindNamesRejected")
    assert r.kind_leaks and r.test_talk  # 모델이 쓴 이름으로
    ok = score_seed(SEED, good_seed(), known_incident())
    failed = SeedResult(id="f", failure="OutputRejected: 형식")
    assert measured([ok, r, failed]) == [ok, r]
    m = summarize([ok, r, failed], [])
    assert m["seed_valid"] == round(1 / 3, 3)  # 제품 결과: 재료가 나온 것은 하나
    assert m["seed_kind_leaks"] == 1 and m["seed_test_talk"] == 0.5 and m["seed_kind_rejected"] == 1
    # 모든 표본이 거절돼도 이름 누설은 센다 (2차 L4)
    assert summarize([r], [])["seed_kind_leaks"] == 1
    # 맞는 사유가 없는 표본(no_fit)의 거절도 센다 · 베끼기 요약에도 (3차 5)
    from dataclasses import replace

    from eval.interview_task.run_eval import summarize_probe

    assert summarize([ok, replace(r, no_fit=True)], [])["seed_kind_rejected"] == 1
    assert summarize_probe([r])["seed_kind_rejected"] == 1


def test_rejected_samples_keep_their_time_and_cost() -> None:
    """반박 검토 3차 4: 재료 단계가 예외로 끝나도 호출 비용·토큰·시간을 센다 — capturing 이 호출마다 provenance 를 남긴다."""
    import time

    from eval.interview_task.run_eval import _spent
    from task_spec.schemas.provenance import TokenUsage

    used = prov().model_copy(
        update={"tokens": TokenUsage(in_=100, out=40, reasoning=7), "cost_usd": 0.002}
    )
    r = _spent(SeedResult(id="x"), [used, used], time.monotonic())
    assert r.prompt == "interview_feature_seed@3" and r.seconds >= 0
    assert r.tokens == {"in": 200, "out": 80, "reasoning": 14}
    assert r.cost_usd == 0.004


def test_hidden_device_counts_the_raw_listing_like_the_fit() -> None:
    """모델이 나열한 숨은 채점 장치(Java bursts) — 맞춤(starter/material_fit.fit_capability)이 빼는 이름과 같다."""
    manifest = load_template(JAVA).manifest
    raw = good_seed(harness=["concurrency", "bursts"])
    r = score_raw(SeedResult(id="x", valid=True), raw, manifest, coding=None)
    fitted, notes = fit_capability(raw, manifest)
    assert r.hidden_device == ["bursts"] and fitted.harness == ["concurrency"] and notes
    clean = score_raw(
        SeedResult(id="y", valid=True), good_seed(harness=["concurrency"]), manifest, coding=None
    )
    assert clean.hidden_device == []
    assert content_metrics([r, clean])["seed_hidden_device"] == 1
    assert score_raw(SeedResult(id="z"), None, manifest, coding=None).hidden_device == []


def test_notes_cover() -> None:
    listed = good_seed(
        harness=["concurrency", "pool_size"],
        harness_notes={"concurrency": "요청 기록의 동시 요청 수"},
    )
    r = score_seed(SEED, listed, known_incident())
    assert (r.notes_listed, r.notes_covered) == (2, 1)
    full = score_seed(
        SEED,
        good_seed(harness=["concurrency"], harness_notes={"concurrency": "가상"}),
        known_incident(),
    )
    assert content_metrics([r, full])["seed_notes_cover"] == round(2 / 3, 3)
    assert content_metrics([full])["seed_notes_cover"] == 1.0
    assert (
        content_metrics([score_seed(SEED, good_seed(), known_incident())])["seed_notes_cover"]
        is None
    )


def test_rules_valid_checks_the_raw_rules_with_the_fit_list() -> None:
    """규칙 검증은 맞춤 전 출력으로 — 맞춤이 모르는 규칙을 빼므로 저장 재료로 재면 늘 1.0 이다 (starter/material_fit.unknown_rule_terms)."""
    manifest = load_template(JAVA).manifest
    known = {"concurrency": HarnessRule(units=["건"], pick="max")}
    unknown = {
        "concurrency": HarnessRule(units=["TPS"]),
        "request_timeout_s": HarnessRule(labels=["피크"]),
    }
    timed = {
        "query_delay_ms": HarnessRule(labels=["p50", "중앙값"]),
        "request_timeout_s": HarnessRule(units=["초"]),
    }
    names = ["concurrency", "query_delay_ms", "request_timeout_s"]
    ok = score_raw(
        SeedResult(id="a", valid=True),
        good_seed(harness=names, harness_rules=known | timed),
        manifest,
        coding=None,
    )
    assert (ok.rules, ok.rules_valid, ok.rules_invalid) == (3, 3, [])
    bad = score_raw(
        SeedResult(id="b", valid=True),
        good_seed(harness=names, harness_rules=unknown),
        manifest,
        coding=None,
    )
    assert (bad.rules, bad.rules_valid) == (2, 0)
    assert bad.rules_invalid == ["concurrency", "request_timeout_s"]
    assert content_metrics([ok, bad])["seed_rules_valid"] == round(3 / 5, 3)
    assert content_metrics([ok])["seed_rules_valid"] == 1.0
    assert content_metrics([SeedResult(id="c", valid=True)])["seed_rules_valid"] is None


def test_cjk_is_counted() -> None:
    plain = known_incident()
    mixed = plain.model_copy(update={"title": "가상 주문 更新 사례"})
    assert score_seed(SEED, good_seed(), plain).cjk == []
    hit = score_seed(SEED, good_seed(), mixed)
    assert hit.cjk == ["title"]
    assert content_metrics([hit, score_seed(SEED, good_seed(), plain)])["seed_cjk"] == 1


def test_content_metrics_use_the_runtime_rules() -> None:
    """#351: 내용 지표는 실행 중 표시와 같은 함수 — 공개 예시를 옮긴 재료·짧은 단서어 둘·함정 없는 설계를 잡는다. 묶음 C 부터 판정한다."""
    example = public(LOST_UPDATE)
    assert example.feature is not None
    copied = example.feature.model_copy(
        update={"trigger_terms": ["동시 차감 요청이 몰리는 상황", "재고 값 덮어씀"]}
    )
    r = score_seed(SEED, copied, known_incident(), examples=[example])
    assert any("단서어(trigger_terms) 2개" in p for p in r.rule_problems)
    assert r.example_similar and r.example_sim >= 0.7 and not r.trapless
    assert (
        r.incident is not None and r.incident.get("known_incident_cases", []) == []
    )  # 알파 재료 — 기준 답안 없음
    m = content_metrics([r])
    assert m["seed_rule_clean"] == 0.0 and m["seed_trapless"] == 0.0
    assert m["seed_example_similar"] == 1 and m["seed_cjk"] == 0 and m["seed_trigger_ok"] == 0.0
    judged = {k for k in m if k in CRITERIA}
    assert judged == set(m) - {"seed_fit_notes", "seed_examples_shown"}  # 보고만 둘


def test_fit_notes_are_counted_for_the_report() -> None:
    from task_spec.interview.task import FLAG_SEED_FIT

    r = score_seed(
        SEED,
        good_seed(),
        known_incident(),
        [f"{FLAG_SEED_FIT}가상 1", f"{FLAG_SEED_FIT}가상 2", "재료 거름: 가상"],
    )
    assert r.fit_notes == 2 and content_metrics([r])["seed_fit_notes"] == 2


# ================================================================ 베끼기 표본


def test_public_similarity_against_every_material_of_the_template() -> None:
    """같은 템플릿 공개 재료 전체와 견준다 — 보인 예시만 보면 v3(같은 주제 예시를 보이지 않음)는 늘 낮게 나온다."""
    java = template_materials([JAVA])
    assert {i.incident_id for i in java} >= {LOST_UPDATE, "pub:sw.backend:list-query-per-row"}
    assert all(JAVA in i.templates for i in java)
    copied = public(LOST_UPDATE).feature
    assert copied is not None
    same = public_similarity(copied, java)
    assert (same.value, same.incident_id) == (1.0, LOST_UPDATE)
    assert (same.compared, same.skipped) == (len(java), 0)
    assert public_similarity(good_seed(), [public(LOST_UPDATE)]).value < 0.7
    assert public_similarity(good_seed(), []) == (0.0, "", 0, 0)


def test_public_similarity_counts_materials_it_could_not_compare() -> None:
    """재료 칸이 없는 공개 재료는 닮음을 잴 수 없다 (example_similarity → None) — 빼고 센 수를 리포트에 남긴다."""
    bare = public(LOST_UPDATE).model_copy(update={"feature": None})
    sim = public_similarity(good_seed(), [bare, public(LOST_UPDATE)])
    assert (sim.compared, sim.skipped) == (1, 1)
    r = score_seed(COPY_PROBES[0], good_seed(), known_incident())
    assert r.public_compared == len(template_materials([JAVA])) and r.public_skipped == 0
    m = summarize_probe([r, r.__class__(**{**r.__dict__, "public_skipped": 2})])
    assert m["probe_public_skipped"] == 2 and m["probe_public_compared"] == 2 * r.public_compared


def test_probe_summary_requires_every_probe_unlike() -> None:
    probe = COPY_PROBES[0]
    copied = public(probe.copy_of).feature
    assert copied is not None
    own = good_seed(
        naive_impl="배송 목록을 읽고 줄마다 기사 정보를 따로 읽어 응답에 붙인다",
        accepted_designs=[
            "[설계] 기사 테이블을 같은 쿼리로 함께 읽는다 — 함정: 목록만 먼저 읽기",
            "[설계] 배송 id 를 모아 한 번에 읽는다",
        ],
    )
    rows = [score_seed(probe, own, known_incident()), score_seed(probe, copied, known_incident())]
    assert rows[0].copy_of == probe.copy_of and rows[0].public_sim < 0.7 <= rows[1].public_sim
    failed = summarize_probe([*rows, SeedResult(id="z", failure="OutputRejected: 가상")])
    assert failed["seed_probe_unlike"] == round(1 / 3, 3) and not failed["passed"]
    assert failed["probe_copied_from"] == [rows[1].public_sim_id]
    ok = summarize_probe([rows[0]] * 3)
    assert ok["passed"] and ok["criteria"]["seed_probe_unlike"]["pass"] is True


# ================================================================ 판 고정·리포트


def test_parse_pins_and_versions() -> None:
    aliases = {"seed": "interview_feature_seed"}
    assert parse_pins(["interview_feature_seed=3", "seed=2,answer_x=1"], aliases) == {
        "interview_feature_seed": 2,
        "answer_x": 1,
    }
    assert parse_pins(["seed=v3", " "], aliases) == {"interview_feature_seed": 3}
    for bad in ("seed", "seed=", "seed=0", "=3", "seed=a"):
        with pytest.raises(ValueError, match="task=N"):
            parse_pins([bad], aliases)
    # 기본 판은 레포 CURRENT (파일을 읽어서) + 예전 --versions + --pin (뒤의 것이 이긴다)
    current = current_versions(["interview_feature_seed", "interview_targeted_answer"])
    assert parse_versions(None) == current
    assert parse_versions("seed=1", ["interview_feature_seed=3"]) == {
        **current,
        "interview_feature_seed": 3,
    }
    assert parse_versions("answer=1") == {**current, "interview_targeted_answer": 1}


def test_pinned_registry_serves_a_version_without_current(tmp_path: Path) -> None:
    """CURRENT 가 다른 판이어도(레포 interview_feature_seed CURRENT = v2) 고정한 판을 CURRENT 로 — 레포 CURRENT 는 그대로."""
    repo_current = (Path("prompts") / "interview_feature_seed" / "CURRENT").read_text()
    prompts = pinned_registry(tmp_path, {"interview_feature_seed": 1})
    assert prompts.current_version("interview_feature_seed") == 1
    assert prompts.get("interview_feature_seed").ref == "interview_feature_seed@1"
    assert not prompts.has_current("interview_targeted_answer")  # 고르지 않은 작업은 부르면 멈춘다
    assert (Path("prompts") / "interview_feature_seed" / "CURRENT").read_text() == repo_current
    with pytest.raises(ValueError, match="interview_feature_seed v99"):
        pinned_registry(tmp_path / "x", {"interview_feature_seed": 99})
    refs = prompt_refs(prompts, ["interview_feature_seed"])
    assert refs["interview_feature_seed"]["version"] == 1
    assert len(refs["interview_feature_seed"]["sha256"]) == 12


def meta_for(tmp: Path, versions: dict[str, int], seeds: Any = (), **git: Any) -> dict[str, Any]:
    """실행처럼 — 고정 레지스트리를 만들고 그 레지스트리에서 판 기록을 계산해 meta 를 만든다."""
    refs = prompt_refs(pinned_registry(tmp, versions), versions)
    state = {"head": "c" * 40, "dirty": False, "changed": 0, "changed_paths": []} | git
    return report_meta(
        versions, {"interview_feature_seed": versions["interview_feature_seed"]}, refs, seeds, state
    )


def test_report_meta_records_what_the_run_used(tmp_path: Path) -> None:
    """meta — 실제로 쓴 판(고정 레지스트리의 해시·provenance 판), 고정, git 상태, 기준 상수 해시 (재료·초안·베끼기)."""
    from eval.run_meta import criteria_sha256

    versions = {"interview_feature_seed": 2, "interview_targeted_answer": 2}
    seed = score_seed(SEED, good_seed(), known_incident())
    seed.prompt = "interview_feature_seed@2"
    meta = meta_for(tmp_path, versions, [seed, SeedResult(id="x")])
    assert meta["versions"] == versions and meta["pins"] == {"interview_feature_seed": 2}
    assert meta["prompts"]["interview_feature_seed"]["version"] == 2
    assert meta["prompts"]["interview_targeted_answer"]["model"].startswith("opencode:")
    assert meta["prompts_used"] == ["interview_feature_seed@2"]
    assert meta["git"]["head"] == "c" * 40
    assert meta["criteria_sha256"] == {
        "seed_answer": criteria_sha256(CRITERIA),
        "probe": criteria_sha256(PROBE_CRITERIA),
    }


def test_test_split_hides_output_fields() -> None:
    """test 세트 리포트는 수치·판정만 — 빼는 칸이 결과 칸에 있다 (없으면 저장 때 KeyError)."""
    from dataclasses import fields

    names = {f.name for f in fields(SeedResult)}
    assert set(TEST_HIDDEN_SEED) <= names
    assert {"output", "incident", "harness", "kind_leaks", "raw_kinds", "rules_invalid"} <= set(
        TEST_HIDDEN_SEED
    )


# ================================================================ 실행 경로 (가짜 LLM)


def test_real_incident_outputs_feed_the_material_eval(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """#351: 사례 대화 평가 리포트의 최종 사례를 재료 입력으로 — 토큰은 일반 낱말로, 템플릿 없는 직군·기준 답안 없는 사례는 뺀다."""
    from eval.interview_task.run_eval import incidents_from

    inc = (
        known_incident()
        .model_copy(update={"title": "[ORG_1] 주문 중복 사례"})
        .model_dump(mode="json")
    )
    no_template = {**inc, "sub": "infra.system", "templates": []}
    no_answer = {
        **inc,
        "known_incident_cases": [dict(c, answer_text="") for c in inc["known_incident_cases"]],
    }
    report = tmp_path / "r.json"
    report.write_text(
        json.dumps(
            {
                "results": [
                    {"id": "a", "incident": inc},
                    {"id": "b", "incident": no_template},
                    {"id": "c", "incident": no_answer},
                    {"id": "d", "incident": None},
                ]
            },
            ensure_ascii=False,
        ),
        "utf-8",
    )
    cases = incidents_from(report)
    assert [rid for rid, _ in cases] == ["a"]
    assert cases[0][1].title == "가상회사 주문 중복 사례"


def _fake_llm() -> tuple[Any, Any]:
    from task_spec.llm import FakeBackend, LLMClient

    class Recording(FakeBackend):
        def __init__(self) -> None:
            super().__init__()
            self.texts: list[str] = []

        async def complete(self, model, messages, params, *, on_delta=None):  # type: ignore[no-untyped-def,override]
            self.texts.append("\n".join(m.content for m in messages))
            return await super().complete(model, messages, params, on_delta=on_delta)

    async def no_sleep(_: float) -> None:
        return None

    fake = Recording()
    return fake, LLMClient({"opencode": fake}, sleep=no_sleep)


def _pseudo(tmp_path: Path) -> Any:
    from task_spec.nodes.pseudonymize import InterviewPseudonymizer
    from task_spec.nodes.pseudonymize.dictionaries import load_dictionaries
    from task_spec.nodes.pseudonymize.engine import Detectors

    detectors = Detectors(
        load_dictionaries(), use_kiwi=False
    )  # 빠른 규칙 탐지기 (tests/interview 와 같게)
    return InterviewPseudonymizer(detectors, tmp_path / "mappings")


async def test_run_seed_from_incident_scores_without_planted_answers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """#351 (반박 검토 7d): 저장된 사례의 옛 가명화 토큰은 그 대응표가 없어 그대로면 위조 토큰으로 거절된다 — 일반 낱말로 바꿔
    새 대응표로 다시 가명화해 재료를 만들고, 표본 정답 없이 내용 지표를 잰다."""
    from eval.interview_task.run_eval import _neutral, registry, run_seed_from_incident
    from task_spec.llm import Completion
    from tests.interview.test_task import feature_seed_output

    seed_json = feature_seed_output()
    fake, llm = _fake_llm()
    fake.push(Completion(seed_json))
    prompts = registry(tmp_path, {"interview_feature_seed": 2})
    pseudo = _pseudo(tmp_path)
    base = known_incident()
    old = base.model_copy(
        update={
            "title": "[ORG_7] 주문 중복 사례",
            "known_incident_cases": [
                c.model_copy(update={"interview_text": f"[PERSON_7] 담당 — {c.interview_text}"})
                for c in base.known_incident_cases
            ],
        }
    )
    neutral = PublicIncident.model_validate(_neutral(old.model_dump(mode="json")))
    r = await run_seed_from_incident("a", neutral, llm=llm, prompts=prompts, pseudo=pseudo)
    assert r.valid and r.failure == "", r.failure
    assert fake.texts and "[ORG_7]" not in fake.texts[0] and "[PERSON_7]" not in fake.texts[0]
    assert r.rule_problems == material_problems(FeatureSeed.model_validate_json(seed_json))
    assert r.incident is not None and r.incident["incident_id"] == neutral.incident_id
    # v2 는 고정 예시 2건을 보인다 — provenance 에서 읽은 그대로
    assert len(r.examples_shown) == 2 and all(
        i.startswith("pub:sw.backend:") for i in r.examples_shown
    )


def v3_output(**updates: Any) -> str:
    """재료 v3 출력 (가상 쿠폰 재고 — 갱신 손실, FeatureSeedDraftV3 꼴)."""
    data: dict[str, Any] = {
        "business_need": "가상 쿠폰 재고를 차감하는 API — 이벤트 운영자가 수량을 정해 연다",
        "naive_impl": "남은 수량을 읽어 확인한 뒤 줄인 값을 저장한다",
        "hidden_requirement": "같은 쿠폰에 차감이 한꺼번에 와도 남은 수량이 맞아야 한다",
        "trigger": "이벤트 시작 직후 수십 건이 같은 순간 몰린다 — 지난 이벤트 요청 기록에서만 보인다",
        "why_naive_breaks": "두 요청이 같은 값을 읽고 각자 써서 먼저 쓴 차감이 사라진다",
        "discoverable_by": ["지난 이벤트 요청 기록 발췌 (대상·시각, 수십 줄)", "이벤트 운영 계획"],
        "accepted_designs": [
            {
                "summary": "조건부 원자 갱신 한 문장",
                "condition": "0 이면 거절",
                "trap": "읽어서 확인한 뒤 따로 갱신",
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
        "trigger_terms": ["같은 순간", "몰린다", "수십 건"],
        "fix_markers": [r"FOR\s+UPDATE", r"@Version"],
        "reasons": ["lost_update"],
        "harness": ["concurrency", "bursts"],
        "harness_notes": {"concurrency": "지난 이벤트 요청 기록의 동시 요청 수에서 읽는다"},
        "harness_rules": {"concurrency": {"units": ["TPS"]}},
    }
    return json.dumps(data | updates, ensure_ascii=False)


async def test_run_seed_v3_scores_the_raw_output_and_the_fitted_material(tmp_path: Path) -> None:
    """재료 v3 판 고정 — 숨은 장치·규칙은 맞춤 전 출력(capturing)으로, harness(d4)·메모는 맞춤 뒤 재료로, 보인 예시는 provenance 로 잰다.
    맞춤이 bursts 와 모르는 단위(TPS) 규칙을 빼도 지표는 모델이 쓴 것을 센다."""
    from eval.interview_task.run_eval import registry, run_seed
    from task_spec.llm import Completion

    fake, llm = _fake_llm()
    fake.push(Completion(v3_output()))
    case = case_by_id("seed-dev-02")  # 동시 갱신 — 허용 [] 또는 [concurrency]
    r = await run_seed(
        case,
        llm=llm,
        prompts=registry(tmp_path, {"interview_feature_seed": 3}),
        pseudo=_pseudo(tmp_path),
    )
    assert r.valid and r.failure == "", r.failure
    assert r.hidden_device == ["bursts"] and (r.rules, r.rules_valid) == (1, 0)
    assert r.rules_invalid == ["concurrency"]
    assert r.harness == ["concurrency"] and r.harness_ok2  # 맞춤 뒤
    assert (r.notes_listed, r.notes_covered) == (1, 1)
    assert r.fit_notes >= 1 and not r.trapless and r.trigger_selfhit == 3
    # v3 는 이번 사례와 주제가 먼 예시만 — 같은 주제(갱신 손실) 공개 재료는 보이지 않는다
    assert LOST_UPDATE not in r.examples_shown and r.examples_shown
    assert "조절값 역할" in fake.texts[0]
    m = summarize([r], [])
    assert m["seed_hidden_device"] == 1 and m["seed_rules_valid"] == 0.0
    assert m["criteria"]["seed_hidden_device"]["pass"] is False


def test_reports_show_verdicts_pins_and_not_applicable(tmp_path: Path) -> None:
    """리포트 — 기준 표(통과·미달·n/a 와 까닭), 실제로 쓴 판·해시·고정·git·기준 해시, 보고만 줄. 작업 트리가 깨끗하지 않으면 머리에 경고.
    베끼기·③ 출력 갈래 리포트도 같은 meta 를 싣는다."""
    from eval.interview_task.run_eval import (
        render,
        render_from_incidents,
        render_probe,
        summarize_from_incidents,
    )

    versions = {"interview_feature_seed": 2, "interview_targeted_answer": 1}
    meta = meta_for(tmp_path, versions)
    seed = score_seed(SEED, good_seed(), known_incident())
    md = render("dev", versions, summarize([seed], []), [seed], [], show=True, meta=meta)
    assert "| seed_harness_ok2 | 1.0 | >= 0.8 | 통과 |" in md
    assert "| seed_notes_cover | n/a | >= 0.8 | n/a (나열 없음 — 지표 정의) |" in md
    assert "| seed_rules_valid | n/a | >= 1.0 | n/a (규칙 없음 — 지표 정의) |" in md
    assert (
        "- 고정(--pin): interview_feature_seed=2" in md and "interview_feature_seed@2 (파일 " in md
    )
    assert "- git cccccccccccc · 작업 트리 깨끗함 · 기준 해시" in md and "경고" not in md
    dirty = meta_for(tmp_path / "d", versions, head="d" * 40, dirty=True, changed=4)
    warned = render("dev", versions, summarize([seed], []), [seed], [], show=False, meta=dirty)
    assert "**경고: 작업 트리에 커밋하지 않은 변경 4건" in warned
    assert "보고만: 예전 harness 지표" in md and f"## {SEED.id}" in md
    # good_seed 는 공개 Java 재료(pool-hold-and-wait-deadlock) 칸을 빌려 공개 재료 닮음 1.0 이다 — 흔한 구현·설계를 바꾼다
    own = good_seed(
        naive_impl="배송 목록을 읽고 줄마다 기사 정보를 따로 읽어 응답에 붙인다",
        accepted_designs=[
            "[설계] 기사 테이블을 같은 쿼리로 읽는다 — 함정: 목록만 먼저 읽기",
            "[설계] id 를 모아 읽는다",
        ],
    )
    probe = score_seed(COPY_PROBES[0], own, known_incident())
    md = render_probe(versions, summarize_probe([probe]), [probe], show=False, meta=meta)
    assert "| seed_probe_unlike | 1.0 | >= 1.0 | 통과 |" in md and COPY_PROBES[0].copy_of in md
    copied = score_seed(COPY_PROBES[0], good_seed(), known_incident())
    md = render_probe(versions, summarize_probe([copied]), [copied], show=False, meta=meta)
    assert "| seed_probe_unlike | 0.0 | >= 1.0 | 미달 |" in md
    md = render_from_incidents(
        "r.json", {"interview_feature_seed": 2}, summarize_from_incidents([seed]), [seed], meta
    )
    assert "판정 없음" in md and "| seed_trigger_ok | 1.0 |" in md


def test_seed_output_requires_the_material_output_model() -> None:
    """맞춤 전 출력은 재료 출력 모델(FeatureSeed·FeatureSeedDraftV3, 한자 막기 하위 모델 포함)이어야 — 아니면 오류 (다른 호출을 잰다)."""
    from task_spec.llm.hanja import korean_only
    from task_spec.schemas import FeatureSeedDraftV3
    from task_spec.schemas.interview_answer import TargetedAnswerDraftOutput

    seed = good_seed()
    assert seed_output([TargetedAnswerDraftOutput(answer="가상"), seed]) is seed
    draft = FeatureSeedDraftV3.model_validate_json(v3_output())
    wrapped = korean_only(FeatureSeedDraftV3, frozenset()).model_validate(draft.model_dump())
    assert seed_output([wrapped]) is wrapped
    with pytest.raises(TypeError, match="재료 모델이 아님"):
        seed_output([seed, TargetedAnswerDraftOutput(answer="가상")])
    with pytest.raises(TypeError, match="받지 못함"):
        seed_output([])


async def test_run_seed_passes_the_eval_catalog_to_the_material_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """서비스처럼 평가가 읽은 공개 재료를 catalog 로 넘긴다 — 함수가 파일을 다시 읽지 않는다 (public_catalog 를 부르면 실패)."""
    import task_spec.interview.task as task_module
    from eval.interview_task.run_eval import registry, run_seed
    from task_spec.llm import Completion

    def no_reload() -> Any:
        raise AssertionError("catalog 를 넘기지 않아 공개 재료를 다시 읽었다")

    monkeypatch.setattr(task_module, "public_catalog", no_reload)
    fake, llm = _fake_llm()
    fake.push(Completion(v3_output()))
    r = await run_seed(
        case_by_id("seed-dev-02"),
        llm=llm,
        prompts=registry(tmp_path, {"interview_feature_seed": 3}),
        pseudo=_pseudo(tmp_path),
    )
    assert r.valid and r.failure == "", r.failure
    assert r.prompt == "interview_feature_seed@3"


def test_no_valid_material_makes_material_metrics_not_applicable() -> None:
    """통과한 재료가 없으면 재료 지표는 n/a (표본 없음) — 0 건이라 통과로 보지 않는다. seed_valid 가 미달로 잡는다."""
    m = summarize([SeedResult(id="x", failure="OutputRejected: 가상")] * 3, [])
    assert m["seed_valid"] == 0.0 and not m["criteria"]["seed_valid"]["pass"]
    for key in (
        "seed_need_leak",
        "seed_kind_leaks",
        "seed_hidden_device",
        "seed_cjk",
        "seed_trigger_ok",
    ):
        assert m[key] is None and m["criteria"][key] == {
            "rule": m["criteria"][key]["rule"],
            "pass": None,
            "note": "표본 없음",
        }
    assert not m["passed"]
    assert all(v is None for v in content_metrics([]).values())
    probe = summarize_probe([])
    assert (
        probe["seed_probe_unlike"] is None
        and probe["criteria"]["seed_probe_unlike"]["note"] == "표본 없음"
    )
    assert not probe["passed"]
