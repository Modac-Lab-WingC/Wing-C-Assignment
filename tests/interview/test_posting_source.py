"""인터뷰가 읽는 공고 줄 순서 (#388) — 공고 상세와 같게: 담당업무·자격요건·우대, 절 안은 원문 순서. 가상 데이터만."""

from __future__ import annotations

from typing import Any, cast

from task_spec.interview.postings import PostingSource
from task_spec.ontology.repository import OntologyRepository
from task_spec.postings.store import PostingStore


class _Repo:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self.rows = rows

    async def fetch(self, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [r for r in self.rows if r["id"].startswith(f"{params[0]}|")]


class _Store:
    def __init__(self, row: dict[str, Any] | None) -> None:
        self.row = row

    async def get_provisional(self, pid: str) -> dict[str, Any] | None:
        return self.row


async def test_ontology_lines_not_id_text_order() -> None:
    """ORDER BY id(글자 순)면 preferred 가 required 앞에, required|10 이 required|2 앞에 온다."""
    pid = "가상_2026#001"
    ids = ["duties|0", "preferred|0", "required|0", "required|1", "required|10", "required|2"]
    rows = sorted(  # 글자 순으로 넣어도
        ({"id": f"{pid}|{i}", "section": i.split("|")[0], "text": i} for i in ids),
        key=lambda r: r["id"],
    )
    src = PostingSource(ontology=cast(OntologyRepository, _Repo(rows)), store=None, lists=None)
    assert await src.lines(pid) == [
        ("duties", "duties|0"),
        ("required", "required|0"),
        ("required", "required|1"),
        ("required", "required|2"),
        ("required", "required|10"),
        ("preferred", "preferred|0"),
    ]
    assert await PostingSource(ontology=None, store=None, lists=None).lines(pid) == []


async def test_provisional_lines_section_order() -> None:
    def line(i: int, section: str) -> dict[str, Any]:
        return {
            "line_id": f"sug:sug-000000000000#{i:03d}",
            "section": section,
            "text": f"가상 줄 {i}",
            "kind": "unmatched",
        }

    row = {"lines": [line(1, "preferred"), line(2, "duties"), line(3, "required")]}
    src = PostingSource(ontology=None, store=cast(PostingStore, _Store(row)), lists=None)
    assert await src.lines("prov-000000000000") == [
        ("duties", "가상 줄 2"),
        ("required", "가상 줄 3"),
        ("preferred", "가상 줄 1"),
    ]
    empty = PostingSource(ontology=None, store=cast(PostingStore, _Store(None)), lists=None)
    assert await empty.lines("prov-000000000000") == []
