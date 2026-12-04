"""채점 grade 세 벌(Java·Node·Python)의 케이스 결과 고르기 — 한 케이스 아래 파일·클래스가 여럿이면 가장 나쁜 결과 (가상 데이터만).

2026-12-04 rate-gap 알파: 공개 pt2 가 파일 둘이었다. 예전에는 (group, name) 사전에 마지막 파일 결과가 남아 앞 파일의 실패가 뒤 파일의
통과에 가려질 수 있었다 — 과제 생성 검증(TargetRun.result)과 같은 기준으로 맞춘다.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest

from task_spec.starter.grade import image_grade, image_grade_node, image_grade_py

GRADERS = [image_grade, image_grade_node, image_grade_py]


def _t(group: str, name: str, result: str = "PASS", msg: str = "") -> dict[str, Any]:
    return {"group": group, "name": name, "result": result, "reason": None, "message": msg}


@pytest.mark.parametrize("g", GRADERS, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_worst_result_of_one_case_wins(g: ModuleType) -> None:
    tests = [
        _t("public", "pt2", "ASSERT", "앞 파일 실패"),
        _t("public", "pt2"),  # 뒤 파일 통과 — 예전에는 이것이 남았다
        _t("hidden", "hc1"),
        _t("hidden", "hc1", "HARNESS_ERR", "fixture"),
        _t("hidden", "hc1", "ASSERT", "단언"),
        _t("public", "pt1"),
    ]
    by = g.worst_by_name(tests)
    assert by[("public", "pt2")]["message"] == "앞 파일 실패"
    assert by[("hidden", "hc1")]["result"] == "HARNESS_ERR"  # 채점 오류 > 단언 실패 > 통과
    assert by[("public", "pt1")]["result"] == "PASS"


def test_python_result_json_fails_a_case_when_an_earlier_file_fails() -> None:
    cfg = {"common_id": "c", "revision": 1, "cases": [{"id": "pt2", "kind": "public"}]}
    tests = [_t("public", "pt2", "ASSERT", "기대 524340 실제 524180"), _t("public", "pt2")]
    r = image_grade_py.result_json(cfg, "ok", tests, [], 1.0)
    (case,) = r["cases"]
    assert case["passed"] is False and case["reason"] == "assert"
    assert case["message"] == "기대 524340 실제 524180"


def test_node_result_json_fails_a_case_when_an_earlier_file_fails() -> None:
    cfg = {"common_id": "c", "revision": 1, "cases": [{"id": "hc1", "kind": "hidden"}]}
    tests = [_t("hidden", "hc1", "ASSERT", "앞 파일 실패"), _t("hidden", "hc1")]
    r = image_grade_node.result_json(cfg, "ok", tests, [], 1.0)
    (case,) = r["cases"]
    assert case["passed"] is False and case["message"] == "앞 파일 실패"
