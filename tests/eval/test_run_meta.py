"""평가 실행기 공용 (eval/prompt_pins·eval/run_meta) 자기 검증 — 기본 판(레포 CURRENT)·git 상태·기준 해시·작업 트리 경고. LLM 없음."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from eval.prompt_pins import PROMPTS, current_versions
from eval.run_meta import MAX_PATHS, criteria_sha256, dirty_warning, git_state


def repo_current(task: str) -> int:
    return int((PROMPTS / task / "CURRENT").read_text().strip().removeprefix("v"))


def test_current_versions_read_the_repo_current_files(tmp_path: Path) -> None:
    tasks = ["interview_feature_seed", "interview_incident_extended"]
    assert current_versions(tasks) == {t: repo_current(t) for t in tasks}
    # CURRENT 가 없는 작업은 짐작하지 않는다 — --pin 으로 고르라고 멈춘다
    (tmp_path / "new_task").mkdir()
    (tmp_path / "new_task" / "v1.md").write_text("가상")
    with pytest.raises(ValueError, match="--pin new_task=N"):
        current_versions(["new_task"], root=tmp_path)
    (tmp_path / "new_task" / "CURRENT").write_text("latest\n")
    with pytest.raises(ValueError, match="CURRENT"):
        current_versions(["new_task"], root=tmp_path)


def test_git_state_reads_head_and_the_working_tree(tmp_path: Path) -> None:
    state = git_state()
    assert re.fullmatch(r"[0-9a-f]{40}", state["head"])
    assert isinstance(state["dirty"], bool) and state["dirty"] == (state["changed"] > 0)
    assert len(state["changed_paths"]) == min(state["changed"], MAX_PATHS)
    # git 이 아닌 곳 — 모름 (깨끗하다고 보지 않는다)
    unknown = git_state(tmp_path)
    assert unknown == {"head": "unknown", "dirty": None, "changed": None, "changed_paths": []}


def test_criteria_hash_is_stable_and_order_free() -> None:
    a = {"x": (">=", 0.8), "y": ("<=", 0)}
    b = {"y": ("<=", 0), "x": (">=", 0.8)}
    assert criteria_sha256(a) == criteria_sha256(b) and len(criteria_sha256(a)) == 12
    assert criteria_sha256(a) != criteria_sha256({"x": (">=", 0.9), "y": ("<=", 0)})


def test_dirty_warning() -> None:
    clean = {"git": {"head": "a" * 40, "dirty": False, "changed": 0}}
    dirty = {"git": {"head": "b" * 40, "dirty": True, "changed": 3}}
    assert dirty_warning(clean) is None
    warning = dirty_warning(dirty)
    assert warning is not None and "변경 3건" in warning and "bbbbbbbbbbbb" in warning
    assert "읽지 못함" in (dirty_warning({"git": {"dirty": None}}) or "")
