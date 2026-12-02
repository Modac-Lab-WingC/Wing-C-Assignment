"""평가 실행기 공용 — 프롬프트 판 고정 (`--pin task=N`, #351 순서 3 묶음 C).

평가를 통과하기 전의 새 판도 그 판으로 부른다 — 레포 CURRENT 가 없거나 다른 판을 가리켜도 (예: interview_feature_seed v3·
interview_incident_extended v5 는 CURRENT 가 v2·v4). 뜻은 eval/interview_task/run_generation.PinnedRegistry 와 같다: 고정한 작업은
그 판, 레포 CURRENT 는 바꾸지 않는다 (CURRENT 는 평가를 통과한 뒤 사람이 올린다).

재료·사례 평가(run_eval)는 고른 판 파일만 임시 프롬프트 루트에 옮겨 CURRENT 로 둔다 — 평가하지 않는 작업을 부르면 레포 CURRENT 로
조용히 지나가지 않고 그 자리에서 멈춘다. 리포트에는 쓴 판과 파일·렌더 해시를 남긴다 (prompt_refs) — 평가 전 판(eval: pending)은
아직 고칠 수 있어 같은 vN 이라도 해시로 가른다.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from task_spec.prompting import PromptRegistry

REPO = Path(__file__).resolve().parents[1]
PROMPTS = REPO / "prompts"
_PIN = re.compile(r"^\s*([A-Za-z0-9_]+)\s*=\s*v?(\d+)\s*$")


def parse_pins(items: Iterable[str], aliases: Mapping[str, str] | None = None) -> dict[str, int]:
    """'task=N' 목록 → {task: N}. 항목 하나에 쉼표로 여럿을 적어도 된다 ('seed=2,answer=1' — 예전 --versions 꼴).
    aliases 는 짧은 이름 → 작업 이름 (예: seed → interview_feature_seed). 꼴이 틀리면 ValueError (판을 짐작하지 않는다)."""
    names = dict(aliases or {})
    pins: dict[str, int] = {}
    for item in items:
        for part in item.split(","):
            if not part.strip():
                continue
            m = _PIN.match(part)
            if m is None or int(m.group(2)) < 1:
                raise ValueError(f"판 고정은 task=N 꼴입니다 (N ≥ 1): {part.strip()!r}")
            pins[names.get(m.group(1), m.group(1))] = int(m.group(2))
    return pins


def current_versions(tasks: Iterable[str], root: Path = PROMPTS) -> dict[str, int]:
    """작업마다 레포 CURRENT 판 — 판을 고르지 않은 작업의 기본값 (운영이 쓰는 판). CURRENT 가 없으면 ValueError — 평가 전 새 작업은
    --pin 으로 판을 골라야 한다 (짐작하지 않는다)."""
    out: dict[str, int] = {}
    for task in tasks:
        f = root / task / "CURRENT"
        m = re.fullmatch(r"v(\d+)", f.read_text(encoding="utf-8").strip()) if f.is_file() else None
        if m is None:
            raise ValueError(f"{task}: 레포 CURRENT 가 없습니다 — --pin {task}=N 으로 판을 고른다")
        out[task] = int(m.group(1))
    return out


def pinned_registry(tmp: Path, versions: Mapping[str, int], root: Path = PROMPTS) -> PromptRegistry:
    """고른 판을 CURRENT 로 둔 임시 프롬프트 루트 (레포 CURRENT 는 건드리지 않는다). 판 파일이 없으면 ValueError — 무엇이 없는지 모두."""
    missing = [
        f"{task} v{n}" for task, n in versions.items() if not (root / task / f"v{n}.md").is_file()
    ]
    if missing:
        raise ValueError(f"판 파일이 없습니다: {', '.join(missing)}")
    out = tmp / "prompts"
    for task, version in versions.items():
        dst = out / task
        dst.mkdir(parents=True, exist_ok=True)
        shutil.copy(root / task / f"v{version}.md", dst / f"v{version}.md")
        (dst / "CURRENT").write_text(f"v{version}\n", encoding="utf-8")
    return PromptRegistry(out)


def prompt_refs(prompts: PromptRegistry, tasks: Iterable[str]) -> dict[str, dict[str, Any]]:
    """리포트 meta 의 판 기록 — 작업마다 판·모델·파일 해시(sha256)·렌더 해시(prompt_sha256, provenance 와 같은 값) 앞 12자."""
    out: dict[str, dict[str, Any]] = {}
    for task in tasks:
        t = prompts.get(task)
        out[task] = {
            "version": t.meta.version,
            "model": t.meta.model,
            "eval": t.meta.eval if isinstance(t.meta.eval, str) else "recorded",
            "sha256": t.sha256[:12],
            "prompt_sha256": t.prompt_sha256[:12],
        }
    return out
