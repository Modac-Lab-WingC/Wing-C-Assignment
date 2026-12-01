"""알파가 빌드할 재료 — 명세가 적은 재료를 그대로 찾고(없으면 멈춘다), 인터뷰가 만든 회사 재료(co:…)를 파일로 넣는다.

- 운영(builder/steps.incident_for)과 같게 명세의 재료 id 를 카탈로그에서 찾지 못하면 다른 재료로 바꿔 만들지 않는다. 예전 알파는
  직군의 다른 공개 재료로 말없이 바꿔, 명세와 다른 재료로 계약·빌드했다.
- `--incident-file PATH[#ID]`: PublicIncident JSON 하나, 또는 인터뷰 재료 평가 리포트(eval/interview_task/run_eval.py --save)에서
  `seeds[].id` 가 ID 인 표본의 `incident`. 공개 재료 목록 밖이라 지금까지 인터뷰 재료는 빌드 시험을 한 번도 거치지 않았다.
  기준 답안(known_incident_cases)은 뺀다 — 일반 경로(명세·계약·빌드)는 기준 답안을 보지 않는다 (운영도 회사 사례 등록 때 뺀다).
  연락처·링크가 든 재료는 멈춘다 (등록 규칙과 같게). 운영 DB 의 회사 사례는 공유 승인된 것만 넣는다 — 손 등록 사례는 가명화 전이다.
- 기본은 평가 리포트 표본(가상 입력으로 만든 재료)만 받는다. 재료 파일 하나는 `--allow-incident-file` 을 줄 때만 받고 경고를 낸다 —
  그 글은 명세·계약 LLM(외부 API)으로 가는데, 연락처·링크 검사는 이름·회사 같은 다른 개인정보를 보지 않는다 (#351 커밋 리뷰 4, 불변식 2).
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from task_spec.interview.approval import blocked_findings
from task_spec.schemas import MaterialInterface, PublicIncident, TrapFrame
from task_spec.spec.company_incidents import is_company_incident
from task_spec.spec.incidents import feature_incident, incident_by_id

ROOT = Path(__file__).resolve().parents[2]
MISSING = (
    "명세의 재료 {id} 를 찾을 수 없음 — 다른 재료로 바꿔 만들지 않는다 "
    "(--incident-file 로 회사 재료를 넣었는지 확인)"
)


def resolve_material(
    incidents: Mapping[str, PublicIncident] | None,
    source_incident: str | None,
    sub: str,
    posting: str = "",
    *,
    by_posting: bool = True,
) -> PublicIncident | None:
    """명세가 쓴 재료(TaskItem.source_incident) 그대로 — 재료 id 가 있는데 카탈로그에 없으면 멈춘다.

    재료 id 가 없는 명세만 예전 대체: by_posting 이면 직군 템플릿이 시험할 수 있는 사례(공고 id 로 고정 배정 — run_alpha),
    아니면 직군 기본 사례(run_alpha_runs)."""
    if source_incident:
        inc = incident_by_id(incidents, source_incident)
        if inc is None:
            raise SystemExit(MISSING.format(id=source_incident))
        return inc
    if by_posting:
        return feature_incident(incidents, sub, posting)
    return (incidents or {}).get(sub)


def load_frame(ref: str) -> TrapFrame | None:
    """`--incident-file PATH#ID` 가 평가 리포트 표본이고 그 표본에 틀(frame)이 있으면 그 틀 — 인터뷰 과제 만들기 평가
    (eval/interview_task/run_generation.py)가 틀 적용 재료와 함께 남긴다. 운영 빌더는 공통 과제 행의 틀 적용 재료와 틀(금지 저장
    엔티티 등)로 계약·빌드한다 (builder/steps). 재료 파일 하나거나 틀이 없으면 None — 읽기·형식 오류는 load_material 이 먼저 멈춘다."""
    path, sample = split_ref(ref)
    data = json.loads(path.read_bytes())
    if sample is None or not (isinstance(data, dict) and isinstance(data.get("seeds"), list)):
        return None
    entry = next((s for s in data["seeds"] if isinstance(s, dict) and s.get("id") == sample), None)
    raw = entry.get("frame") if entry is not None else None
    return TrapFrame.model_validate(raw) if raw else None


def load_interface(ref: str) -> MaterialInterface | None:
    """`--incident-file PATH#ID` 가 평가 리포트 표본이고 그 표본에 재료 인터페이스가 있으면 그것 — 인터뷰 과제 만들기 평가가 데이터 회사
    재료(co:)에 만들어 남긴다 (결정 6). 운영 빌더는 공통 과제 행(common_task.interface)의 것을 쓴다. 없으면 None."""
    path, sample = split_ref(ref)
    data = json.loads(path.read_bytes())
    if sample is None or not (isinstance(data, dict) and isinstance(data.get("seeds"), list)):
        return None
    entry = next((s for s in data["seeds"] if isinstance(s, dict) and s.get("id") == sample), None)
    raw = entry.get("interface") if entry is not None else None
    return MaterialInterface.model_validate(raw) if raw else None


def split_ref(ref: str) -> tuple[Path, str | None]:
    """`PATH[#ID]` → (경로, 표본 id). 글 그대로인 파일이 있으면 # 가 들어 있어도 경로로 본다."""
    path, sep, sample = ref.rpartition("#")
    if not sep or Path(ref).is_file():
        return Path(ref), None
    return Path(path), sample or None


def _report_sample(seeds: list[dict[str, Any]], sample: str | None, path: Path) -> Any:
    """평가 리포트에서 `id` 가 sample 인 표본의 재료(`incident`) — 재료를 만든 표본에만 있다."""
    made = [r.get("id") for r in seeds if r.get("incident")]
    if sample is None:
        raise SystemExit(
            f"평가 리포트는 #ID 로 표본을 고른다 — {path}#<표본 id> (재료가 있는 표본: {made})"
        )
    row = next((r for r in seeds if r.get("id") == sample), None)
    if row is None:
        raise SystemExit(f"리포트에 표본 {sample} 가 없음 — {path} (재료가 있는 표본: {made})")
    if not row.get("incident"):
        raise SystemExit(
            f"표본 {sample} 에 재료(incident)가 없음 — 재료 생성에 실패했거나 재료를 저장하지 않은 리포트 "
            f"(재료가 있는 표본: {made})"
        )
    return row["incident"]


def load_material(
    ref: str, sub: str, *, root: Path = ROOT, allow_file: bool = False
) -> tuple[PublicIncident, dict[str, Any]]:
    """`--incident-file PATH[#ID]` 의 재료와 리포트에 남길 출처 (경로·표본 id·재료 id·파일 sha256).

    검사: 평가 리포트 표본이거나 allow_file(재료 파일 하나 — 경고) · PublicIncident 형식 · 회사 재료(co:… — 공개 재료는 --incident 로) ·
    기능형 재료(feature) 있음 · 공고 직군과 같음.
    기준 답안(known_incident_cases)은 빼고 돌려준다. 경로는 레포 안이면 상대 경로, 밖이면(worktree 의 data/ 링크 등) 절대 경로."""
    path, sample = split_ref(ref)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SystemExit(f"재료 파일을 읽지 못함: {path} ({type(exc).__name__})") from exc
    try:
        data = json.loads(raw)
    except ValueError as exc:  # JSON 아님·인코딩 오류
        raise SystemExit(f"재료 파일이 JSON 이 아님: {path}") from exc
    from_report = isinstance(data, dict) and isinstance(data.get("seeds"), list)
    if from_report:
        data = _report_sample(data["seeds"], sample, path)
    elif sample is not None:
        raise SystemExit(f"#ID 는 평가 리포트에서 표본을 고를 때만 쓴다 — {path} 는 재료 파일 하나")
    elif not allow_file:
        raise SystemExit(
            f"{path} 는 평가 리포트가 아님 — 재료 파일 하나는 --allow-incident-file 과 함께만 넣는다. 그 글은 외부 LLM 으로 가므로 "
            "가명화된 재료(운영 DB 면 공유 승인된 사례)인지 먼저 확인"
        )
    else:
        print(
            f"경고: 평가 리포트 밖 재료 파일 {path} — 글이 명세·계약 LLM(외부 API)으로 간다. 연락처·링크만 검사하므로 "
            "가명화된 재료(운영 DB 면 공유 승인된 사례)만 넣는다",
            file=sys.stderr,
        )
    try:
        inc = (
            PublicIncident.model_validate_json(data)
            if isinstance(data, str)
            else PublicIncident.model_validate(data)
        )
    except ValidationError as exc:  # 칸 위치·사유만 — 입력 값은 메시지에 넣지 않는다
        where = "; ".join(
            f"{'.'.join(map(str, e['loc'])) or '-'}: {e['msg']}" for e in exc.errors()[:3]
        )
        raise SystemExit(f"재료 형식(PublicIncident)이 아님: {path} — {where}") from exc
    if not is_company_incident(inc.incident_id):
        # 공개 재료 id 로 다른 내용을 넣으면 레포 재료의 인터페이스·숨은 안내·손 구현이 그 내용에 붙는다
        raise SystemExit(
            f"회사 재료(co:…)만 파일로 넣는다 — 공개 재료 {inc.incident_id} 는 --incident 로"
        )
    if inc.feature is None:
        raise SystemExit(f"재료 {inc.incident_id} 에 기능형 재료(feature)가 없음")
    if blocked := blocked_findings(inc):
        # 운영 회사 사례 등록·공유와 같은 규칙 — 연락처·링크가 든 재료는 외부 LLM(명세·계약)으로 보내지 않는다 (#351 반박 검토 14).
        # 운영 DB 에서 꺼낸 사례는 공유 승인된 것만 쓴다 — 손 등록 사례는 가명화 전이다 (이 검사는 연락처·링크만 본다)
        raise SystemExit(
            f"재료 {inc.incident_id} 에 연락처·링크가 있음 ({', '.join(sorted({f.text() for f in blocked}))}) — 쓰지 않는다"
        )
    if inc.sub != sub:
        raise SystemExit(f"재료 직군({inc.sub})과 공고 직군({sub})이 다름 — {inc.incident_id}")
    shown, root = path.resolve(), root.resolve()
    record = {
        "path": str(shown.relative_to(root)) if shown.is_relative_to(root) else str(shown),
        "kind": "report"
        if from_report
        else "file",  # file = --allow-incident-file 로 받은 재료 파일 하나
        "id": sample,
        "incident_id": inc.incident_id,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }
    return inc.model_copy(update={"known_incident_cases": []}), record
