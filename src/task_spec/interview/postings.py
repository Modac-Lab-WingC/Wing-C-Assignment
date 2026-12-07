"""인터뷰가 읽는 공고 — 프로필·공고 줄·회사. 회사는 사람이 입력한 값이 공고 데이터보다 먼저다 (#260 [확정: 2026-11-19 사용자])."""

from __future__ import annotations

from dataclasses import dataclass

from task_spec.ontology.queries import posting_lines, posting_profile
from task_spec.ontology.repository import OntologyRepository
from task_spec.postings.company import posting_companies
from task_spec.postings.store import (
    PostingStore,
    is_provisional,
    provisional_lines,
    provisional_profile,
)
from task_spec.postings.suggest import OntologyLists
from task_spec.schemas import PostingProfile


@dataclass(frozen=True)
class PostingSource:
    ontology: OntologyRepository | None
    store: PostingStore | None
    lists: OntologyLists | None

    async def profile(self, posting_id: str) -> PostingProfile | None:
        if is_provisional(posting_id):
            if self.store is None or self.lists is None:
                return None
            row = await self.store.get_provisional(posting_id)
            return provisional_profile(row, self.lists) if row else None
        if self.ontology is None:
            return None
        return await posting_profile(self.ontology, posting_id)

    async def lines(self, posting_id: str) -> list[tuple[str, str]]:
        """(절, 줄) — 인터뷰 맥락에 넣기 전에 가명화한다. 순서는 공고 상세(GET /postings/{id} lines)와 같다:
        담당업무·자격요건·우대, 절 안은 원문 순서. `ORDER BY id` 는 안 된다 — 글자 순이라 우대가 자격요건 앞에,
        10번째 줄이 2번째 줄 앞에 온다 (#388)."""
        if is_provisional(posting_id):
            row = await self.store.get_provisional(posting_id) if self.store else None
            found = provisional_lines(row) if row else []
        elif self.ontology is not None:
            found = await posting_lines(self.ontology, posting_id)
        else:
            found = []
        return [(x.section, x.text) for x in found]

    async def company(self, posting_id: str) -> str | None:
        found = await posting_companies([posting_id], ontology=self.ontology, store=self.store)
        c = found.get(posting_id)
        return c.name if c is not None else None
