"""평가 실행기 공용 — 리포트 meta 의 실행 기록 (#351 순서 3 묶음 C, 평가 도구 반박 검토 6).

같은 판·같은 기준이라도 코드가 다르면 다른 평가다. 리포트에 git HEAD·작업 트리 상태(커밋하지 않은 변경 — 추적 안 하는 파일 포함)·
기준 상수 해시를 남기고, 작업 트리가 깨끗하지 않으면 리포트와 콘솔에 경고한다 (평가 전 판 파일·다른 갈래의 진행 중 코드가 섞일 수 있다).
경로만 싣는다 — 지원자 데이터(data/)는 git 밖이라 목록에 나오지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
MAX_PATHS = 20  # 리포트에 싣는 바뀐 파일 경로 수


def _git(args: list[str], root: Path) -> str | None:
    try:
        done = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, timeout=10, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def git_state(root: Path = REPO) -> dict[str, Any]:
    """git HEAD 와 작업 트리 상태. git 을 읽지 못하면 head 'unknown'·dirty None (모름 — 깨끗하다고 보지 않는다)."""
    head = _git(["rev-parse", "HEAD"], root)
    status = _git(["status", "--porcelain", "--untracked-files=all"], root)
    if head is None or status is None:
        return {"head": "unknown", "dirty": None, "changed": None, "changed_paths": []}
    changed = [line[3:] for line in status.splitlines() if line.strip()]
    return {
        "head": head.strip(),
        "dirty": bool(changed),
        "changed": len(changed),
        "changed_paths": changed[:MAX_PATHS],
    }


def criteria_sha256(criteria: Mapping[str, tuple[str, float]]) -> str:
    """기준 상수(지표 → (비교, 값))의 해시 앞 12자 — 실행 전 고정한 기준으로 판정했는지 리포트끼리 대조한다."""
    rows = sorted((key, op, bound) for key, (op, bound) in criteria.items())
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def dirty_warning(meta: Mapping[str, Any]) -> str | None:
    """작업 트리가 깨끗하지 않거나 모를 때의 경고 문장 (리포트 머리·콘솔). 깨끗하면 None."""
    git = meta.get("git") or {}
    if git.get("dirty") is None:
        return "경고: git 상태를 읽지 못함 — 이 리포트의 코드 판을 확인할 수 없다"
    if git["dirty"]:
        return (
            f"경고: 작업 트리에 커밋하지 않은 변경 {git['changed']}건 — HEAD {git['head'][:12]} 와 다른 코드·판일 수 있다 "
            "(재현하려면 커밋한 뒤 다시 돌린다)"
        )
    return None
