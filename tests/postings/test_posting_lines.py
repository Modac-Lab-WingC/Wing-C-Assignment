"""공고 문장 (GET /postings/{id} 의 lines) — 절 순서·절 안 원문 순서. 실제 적재 온톨로지는 test_queries_pg. 가상 데이터만."""

from __future__ import annotations

from typing import Any, cast

from task_spec.ontology.queries import posting_lines
from task_spec.ontology.repository import OntologyRepository
from task_spec.postings.store import provisional_lines


class _Repo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def fetch(self, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["id"].startswith(f"{params[0]}|")]


def _row(pid: str, section: str, i: int | str) -> dict[str, Any]:
    return {"id": f"{pid}|{section}|{i}", "section": section, "text": f"{section} 문장 {i}"}


async def test_ontology_lines_section_then_numeric_order() -> None:
    """id 번호에 0 을 채우지 않는다 — 글자 순이면 10 이 2 앞에 온다."""
    pid = "가상_2026#001"
    rows = [
        _row(pid, "preferred", 0),
        _row(pid, "duties", 10),
        _row(pid, "required", 0),
        _row(pid, "duties", 2),
        _row(pid, "duties", 0),
        _row("가상_2026#002", "duties", 0),  # 다른 공고
    ]
    repo = cast(OntologyRepository, _Repo(rows))
    got = await posting_lines(repo, pid)
    assert [x.line_id for x in got] == [
        f"{pid}|duties|0",
        f"{pid}|duties|2",
        f"{pid}|duties|10",
        f"{pid}|required|0",
        f"{pid}|preferred|0",
    ]
    assert got[1].section == "duties" and got[1].text == "duties 문장 2"
    assert await posting_lines(repo, "없는공고#001") == []


async def test_ontology_lines_odd_id_goes_last_in_section() -> None:
    pid = "가상_2026#003"
    rows = [_row(pid, "duties", "x"), _row(pid, "duties", 1), _row(pid, "required", 0)]
    got = await posting_lines(cast(OntologyRepository, _Repo(rows)), pid)
    assert [x.line_id for x in got] == [f"{pid}|duties|1", f"{pid}|duties|x", f"{pid}|required|0"]


def _analyzed(i: int, section: str) -> dict[str, Any]:
    return {
        "line_id": f"sug:sug-000000000000#{i:03d}",
        "section": section,
        "text": f"가상 문장 {i}",
        "kind": "unmatched",
        "comps": [],
        "level": None,
        "non_type": None,
        "tools": [],
    }


def test_provisional_lines_keep_order_within_section() -> None:
    """저장 순서 = 원문 순서. 절이 섞여 있어도 담당업무·자격요건·우대 순으로, 절 안은 원문 순서."""
    row = {
        "lines": [
            _analyzed(1, "required"),
            _analyzed(2, "duties"),
            _analyzed(3, "preferred"),
            _analyzed(4, "duties"),
            _analyzed(5, "required"),
        ]
    }
    got = provisional_lines(row)
    assert [(x.section, x.text) for x in got] == [
        ("duties", "가상 문장 2"),
        ("duties", "가상 문장 4"),
        ("required", "가상 문장 1"),
        ("required", "가상 문장 5"),
        ("preferred", "가상 문장 3"),
    ]
    assert got[0].line_id == "sug:sug-000000000000#002"
    assert provisional_lines({"lines": []}) == []
