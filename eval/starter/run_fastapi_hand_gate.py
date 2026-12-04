"""FastAPI 템플릿 1단계 관문 (#374) — 손 예시 delivery-audit-fastapi 의 참고 구현·실험을 템플릿 검증기(템플릿 층 컨테이너, `--network none`)로
돌려 손 예시 판정 표(손 구현 README '기대 판정')와 대조한다. LLM 호출 없음.

손 구현: `incidents/public_v1/references/sw.backend/python-fastapi-sqlalchemy/` (git) — `_shared/`(손 예시 시작 코드) 위에 대상 폴더를 얹는다.
템플릿이 잠근 파일(manifest `locked`)은 손 예시 것이 아니라 템플릿 것을 남긴다 — 손 구현이 아니라 템플릿(하네스·잠금 파일·이미지)을 시험한다.
숨은·공개 테스트: 같은 폴더 `hidden-tests/template/` — 손 예시 숨은 테스트를 템플릿 하네스로 옮긴 판 (`cases/` → 숨은 케이스, `public_tests/` → 공개).
케이스 파일 이름의 hc·pt 번호로 손 예시 열에 잇는다 (`COLUMNS`).

사용 (worktree 코드를 레포 루트에서 — 설정 파일 때문에):
  uv run python -m eval.starter.run_fastapi_hand_gate --runs 3 --work data/eval/fastapi-gate/<태그>
  uv run python -m eval.starter.run_fastapi_hand_gate --targets naive,accepted --param query_delay_ms=0 --work …
결과: 화면 표 + `<work>/gate.json` (git 밖).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Iterable
from pathlib import Path

from task_spec.schemas import GeneratedFile
from task_spec.starter.static_check import Overlay
from task_spec.starter.templates import glob_match, load_template
from task_spec.starter.verify import verifier_for

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = "backend/python-fastapi-sqlalchemy"
HAND = ROOT / "incidents/public_v1/references/sw.backend/python-fastapi-sqlalchemy"
SKIP = {"__pycache__", ".pytest_cache"}

# 손 예시 열 ← 옮긴 테스트 번호 (hidden-tests/template 파일 이름의 hc·pt)
COLUMNS = {
    "pt1": "public-acc",
    "pt2": "regression",
    "hc1": "t2",
    "hc2": "t2-commit",
    "hc3": "t1",
}
P, F = "PASS", "FAIL"
# 손 구현 README '기대 판정' — 공개(public-acc·regression)는 background-tasks-raise 의 public-acc 만 FAIL
EXPECTED: dict[str, dict[str, str]] = {
    "naive": {"t2": F, "t2-commit": F, "t1": F},
    "naive-late": {"t2": P, "t2-commit": F, "t1": F},
    "accepted": {"t2": P, "t2-commit": P, "t1": P},
    "experiments/after-commit-event": {"t2": P, "t2-commit": P, "t1": F},
    "experiments/background-tasks": {"t2": P, "t2-commit": P, "t1": F},
    "experiments/router-after-service": {"t2": P, "t2-commit": P, "t1": F},
    "experiments/after-tx-end-event": {"t2": P, "t2-commit": P, "t1": P},
    "experiments/background-tasks-detached": {"t2": P, "t2-commit": P, "t1": P},
    "experiments/separate-session-after-tx": {"t2": P, "t2-commit": P, "t1": P},
    "experiments/naive-late-close": {"t2": P, "t2-commit": F, "t1": F},
    # 자체 테스트(existing — 대상의 tests/ 포함)도 FAIL: 손 예시 원자료 results/async-and-raise.txt own-tests 칸
    "experiments/background-tasks-raise": {
        "public-acc": F,
        "t2": F,
        "t2-commit": F,
        "t1": F,
        "existing": F,
    },
    # async def 변형 — D5 로 채점 밖이지만 손 구현 README 표에 있어 같이 대조 (results/async-and-raise.txt)
    "experiments/naive-async-def": {"t2": F, "t2-commit": F, "t1": F},
    "experiments/accepted-async-def": {"t2": P, "t2-commit": P, "t1": F},
}
DEFAULT_TARGETS = ("naive", "naive-late", "accepted")


def _files(root: Path, prefix: str = "") -> list[GeneratedFile]:
    out = []
    for p in sorted(root.rglob("*")):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP):
            out.append(
                GeneratedFile(
                    path=prefix + p.relative_to(root).as_posix(), content=p.read_text("utf-8")
                )
            )
    return out


def _without_locked(files: Iterable[GeneratedFile], locked: list[str]) -> tuple[GeneratedFile, ...]:
    return tuple(f for f in files if not glob_match(f.path, locked))


def _expect(target: str, column: str) -> str:
    return EXPECTED.get(target, {}).get(column, P)


async def run(targets: list[str], runs: int, params: dict[str, object], work: Path) -> int:
    t = load_template(TEMPLATE)
    m = t.manifest
    locked = list(m.locked)
    starter = Overlay(kind="starter", files=_without_locked(_files(HAND / "_shared"), locked))
    hl = m.hidden_layout
    assert hl is not None and hl.params, "템플릿 hidden_layout.params 가 없음"
    cases = _files(HAND / "hidden-tests/template/cases", f"{hl.cases}/")
    grader_params = GeneratedFile(path=hl.params, content=json.dumps(params, ensure_ascii=False))
    hidden = Overlay(kind="hidden", files=(*cases, grader_params))
    pub_files = _files(HAND / "hidden-tests/template/public_tests", "public_tests/")
    public = Overlay(kind="public_test", files=tuple(pub_files)) if pub_files else None
    refs = [
        Overlay(
            kind="ref_accepted" if _expect(n, "t1") == P and _expect(n, "t2") == P else "ref_naive",
            files=_without_locked(_files(HAND / n), locked),
            label=n.replace("/", "-"),
        )
        for n in targets
    ]
    rows: list[dict[str, object]] = []
    mismatches = 0
    for i in range(1, runs + 1):
        verifier = verifier_for(t, work / f"run{i}")
        report = await verifier.verify(starter, hidden, refs, public=public)
        for name, run_ in zip(["starter", "starter+hidden", *targets], report.runs, strict=False):
            got = {COLUMNS.get(x.name, x.name): x.result for x in run_.merged("public")}
            got |= {COLUMNS.get(x.name, x.name): x.result for x in run_.merged("hidden")}
            got["existing"] = P if all(x.result == "PASS" for x in run_.results("existing")) else F
            bad = (
                [
                    c
                    for c in ("public-acc", "regression", "t2", "t2-commit", "t1", "existing")
                    if (P if got.get(c) == "PASS" else F) != _expect(name, c)
                ]
                if name in targets
                else []
            )
            mismatches += len(bad)
            rows.append(
                {"run": i, "target": name, "setup": run_.setup, "got": got, "mismatch": bad}
            )
            print(
                f"run{i} {name:42s} setup={run_.setup:13s} "
                + " ".join(
                    f"{c}={got.get(c, '-')}"
                    for c in ("existing", "public-acc", "regression", "t2", "t2-commit", "t1")
                )
                + (f"  ≠ 기대 {bad}" if bad else "")
            )
    work.mkdir(parents=True, exist_ok=True)
    (work / "gate.json").write_text(
        json.dumps({"params": params, "runs": runs, "rows": rows}, ensure_ascii=False, indent=1),
        "utf-8",
    )
    print(f"기대와 다른 칸: {mismatches}")
    return 1 if mismatches else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--targets", default=",".join(DEFAULT_TARGETS))
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument(
        "--param", action="append", default=[], help="채점 조절값 — 예: query_delay_ms=0"
    )
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    params: dict[str, object] = {}
    for kv in a.param:
        k, _, v = kv.partition("=")
        params[k] = json.loads(v) if v and v[0] in '0123456789-[{tfn"' else v
    raise SystemExit(
        asyncio.run(run([x for x in a.targets.split(",") if x], a.runs, params, Path(a.work)))
    )


if __name__ == "__main__":
    main()
