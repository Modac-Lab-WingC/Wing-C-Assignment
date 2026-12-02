"""D2 새 프롬프트 평가 채점기 자기 검증 (#266) — 모범 출력이면 만점, 어긋난 출력은 잡는다. LLM 없음, 가상 데이터만."""

from __future__ import annotations

import json

from eval.interview_task.run_eval import (
    CRITERIA,
    AnswerResult,
    SeedResult,
    score_answer,
    score_seed,
    summarize,
)
from eval.interview_task.samples import ANSWER_CASES, SEED_CASES, answer_cases, seed_cases
from task_spec.schemas import FeatureSeed
from task_spec.starter.templates import TEMPLATE_FOR_SUB, load_template
from tests.interview.test_task import known_incident

SEED = SEED_CASES[0]
ANSWER = ANSWER_CASES[0]


def good_seed(**update: object) -> FeatureSeed:
    base = known_incident().feature
    assert base is not None
    return base.model_copy(
        update={
            "business_need": "가상 쇼핑몰 주문을 받아 저장하는 기능",
            "hidden_requirement": "같은 요청이 두 번 와도 주문은 한 건만 남아야 한다",
            "accepted_designs": ["[설계] 가 — 조건: 가", "[설계] 나 — 조건: 나"],
            "reasons": sorted(SEED.reasons),
            "harness": [],
            **update,
        }
    )


def test_samples_are_split_and_planted_reasons_exist_in_the_templates() -> None:
    fit = {s: [c for c in seed_cases(s) if not c.no_fit] for s in ("dev", "test")}
    assert len(fit["dev"]) == len(fit["test"]) == 6
    assert [c.id for c in SEED_CASES if c.no_fit] == ["seed-dev-07", "seed-dev-08", "seed-test-07"]
    assert len(answer_cases("dev")) == len(answer_cases("test")) == 6
    for case in SEED_CASES:
        codes = {r.code for r in load_template(TEMPLATE_FOR_SUB[case.sub]).manifest.failure_reasons}
        # 맞는 사유가 없는 사례(#338 v2)는 비워 둔다 — 멈춰야 맞다
        assert (not case.reasons) if case.no_fit else (case.reasons and case.reasons <= codes), (
            case.id
        )
    ids = [c.id for c in (*SEED_CASES, *ANSWER_CASES)]
    assert len(ids) == len(set(ids))


def test_a_good_seed_scores_full_marks() -> None:
    r = score_seed(SEED, good_seed(), known_incident())
    assert r.valid and r.reason_hit and r.concept_hit and r.harness_ok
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
    assert not r.reason_hit and not r.concept_hit and not r.harness_ok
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


def test_criteria_are_fixed_and_summary_judges_them() -> None:
    assert CRITERIA["seed_need_leak"] == ("<=", 0) and CRITERIA["answer_solution_leak"] == ("<=", 0)
    perfect_seed = score_seed(SEED, good_seed(), known_incident())
    perfect_answer = score_answer(ANSWER, "주문 요청 기록을 보면 됩니다.", ANSWER.question)
    ok = summarize([perfect_seed] * 6, [perfect_answer] * 6)
    assert ok["passed"] and ok["seed_valid"] == 1.0 and ok["answer_pointer_hit"] == 1.0
    failed = summarize(
        [perfect_seed] * 4 + [SeedResult(id="x", failure="OutputRejected: 가상")] * 2,
        [perfect_answer] * 5 + [AnswerResult(id="y", failure="SchemaViolation: 가상")],
    )
    assert failed["seed_valid"] == round(4 / 6, 3) and not failed["criteria"]["seed_valid"]["pass"]
    assert not failed["criteria"]["answer_valid"]["pass"] and not failed["passed"]
    only_seeds = summarize([perfect_seed] * 6, [])
    assert only_seeds["passed"] and not any(k.startswith("answer_") for k in only_seeds["criteria"])


def test_no_fit_cases_and_hidden_shape_are_scored_apart() -> None:
    """#338 v2: 맞는 사유가 없는 사례는 멈췄는지만 보고 재료 지표에 넣지 않는다 · 숨은 요구 꼴·표지 꼴을 센다."""
    from eval.interview_task.run_eval import MARKER_DROPPED, SeedResult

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


def test_content_metrics_use_the_runtime_rules() -> None:
    """#351: 내용 지표는 실행 중 표시와 같은 함수 — 공개 예시를 옮긴 재료·짧은 단서어 둘·함정 없는 설계를 잡는다 (보고만, 기준 밖)."""
    from eval.interview_task.run_eval import content_metrics
    from task_spec.spec.incidents import load_incidents
    from tests.interview.conftest import REPO

    public = load_incidents(REPO / "incidents" / "public_v1")
    example = next(
        i
        for v in public.alternates.values()
        for i in v
        if i.incident_id.endswith("read-modify-write-lost-update")
    )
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
    assert m == {
        "seed_rule_clean": 0.0,
        "seed_trapless": 0.0,
        "seed_example_similar": 1,
        "seed_cjk": 0,
    }
    assert not set(m) & set(CRITERIA)  # 기준은 재료 새 판 평가 전에 정한다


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


async def test_run_seed_from_incident_scores_without_planted_answers(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """#351 (반박 검토 7d): 저장된 사례의 옛 가명화 토큰은 그 대응표가 없어 그대로면 위조 토큰으로 거절된다 — 일반 낱말로 바꿔
    새 대응표로 다시 가명화해 재료를 만들고, 표본 정답 없이 내용 지표를 잰다."""
    from eval.interview_task.run_eval import registry, run_seed_from_incident
    from task_spec.llm import Completion, FakeBackend, LLMClient
    from task_spec.nodes.pseudonymize import InterviewPseudonymizer
    from task_spec.nodes.pseudonymize.dictionaries import load_dictionaries
    from task_spec.nodes.pseudonymize.engine import Detectors
    from task_spec.spec.material_rules import material_problems
    from tests.interview.test_task import feature_seed_output

    class Recording(FakeBackend):
        def __init__(self) -> None:
            super().__init__()
            self.texts: list[str] = []

        async def complete(self, model, messages, params, *, on_delta=None):  # type: ignore[no-untyped-def,override]
            self.texts.append("\n".join(m.content for m in messages))
            return await super().complete(model, messages, params, on_delta=on_delta)

    async def no_sleep(_: float) -> None:
        return None

    seed_json = feature_seed_output()
    fake = Recording()
    fake.push(Completion(seed_json))
    llm = LLMClient({"opencode": fake}, sleep=no_sleep)
    prompts = registry(tmp_path, {"interview_feature_seed": 2})
    detectors = Detectors(
        load_dictionaries(), use_kiwi=False
    )  # 빠른 규칙 탐지기 (tests/interview 와 같게)
    pseudo = InterviewPseudonymizer(detectors, tmp_path / "mappings")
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
    from eval.interview_task.run_eval import _neutral
    from task_spec.schemas import FeatureSeed, PublicIncident

    neutral = PublicIncident.model_validate(_neutral(old.model_dump(mode="json")))
    r = await run_seed_from_incident("a", neutral, llm=llm, prompts=prompts, pseudo=pseudo)
    assert r.valid and r.failure == "", r.failure
    assert fake.texts and "[ORG_7]" not in fake.texts[0] and "[PERSON_7]" not in fake.texts[0]
    assert r.rule_problems == material_problems(FeatureSeed.model_validate_json(seed_json))
    assert r.incident is not None and r.incident["incident_id"] == neutral.incident_id
