"""렌더 회귀 대조 — 저장된 빌드 폴더의 계약·명세·오버레이에서 코드가 결정적으로 만드는 것을 모두 렌더해 두 코드 판(예: origin/main 과 작업
브랜치)이 같은지 본다. LLM·네트워크·podman 없음 (#374 2단계: Python 을 언어가 아니라 인터페이스로 가른 뒤 Java·React·데이터 템플릿 회귀 0 확인).

렌더하는 것 (빌드마다, 템플릿은 report.json 의 template.ref → template_pinned → 직군 CURRENT 순):
- 생성기 입력 — 시작 코드·공개 테스트·숨은 테스트·허용 구현(설계마다) 입력 전체 (계약 글·하네스 문서·도우미 소스·pt 줄·기술 환경 포함)
- 계약 글(contract_markdown) · 숨은·공개 계약 도우미 · 저장 확인 · 조절값 파일 · 시드 SQL(+스키마 검사) · README · 앱 계약 타입 · 코드 뼈대 · 적합성 스모크
- 저장된 시작 코드에 코드가 고치는 것(fix_starter — 시드 렌더·설정 합치기·시작 스크립트·import 보정)
- 정적 검사 결과 — 저장된 오버레이 전부(시작 코드·공개·숨은·참조 구현)를 한 번에 (재생성 사유·승인자 표시)
- 채점 설정(images.grader_overlay 의 config.json) · 이미지 층(stack_for) · 응시용 금지 경로 규칙 · 코드가 쓰는 파일 목록

사용 — 같은 스크립트를 두 코드 판으로 돌린다 (PYTHONPATH 의 src 가 앞선다, 템플릿은 그 src 옆 templates/):
  git worktree add <tmp>/main origin/main
  PYTHONPATH=<tmp>/main/src uv run python eval/starter/render_regression.py render --out <out>/main
  uv run python eval/starter/render_regression.py render --out <out>/branch
  uv run python eval/starter/render_regression.py diff <out>/main <out>/branch
출력은 git 밖 (data/ 아래 — 빌드 산출물의 글이 들어 있다).
"""

from __future__ import annotations

import argparse
import json
import tempfile
import traceback
from collections import Counter, defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

DATA = Path("/ssd/make_task/data")  # 개발 서버의 data/ (빌드 산출물이 쌓이는 곳) — --data 로 바꾼다
GLOBS = ("eval/build/*/report.json", "archive/**/eval/build/*/report.json")


def _loose(data: dict[str, Any]) -> dict[str, Any]:
    """eval/starter/replay_contracts._loose 와 같다 — 저장된 계약의 200자 넘는 제약 칸을 읽을 때만 자른다 (eval 패키지 없이 돌게 옮김)."""
    for e in [*data["entities"], *data["endpoints"]]:
        for f in [*e.get("fields", []), *e.get("headers", [])]:
            if f.get("constraints") and len(f["constraints"]) > 200:
                f["constraints"] = f["constraints"][:200]
    return data


def _builds() -> list[Path]:
    seen: set[Path] = set()
    for pattern in GLOBS:
        for report in DATA.glob(pattern):
            d = report.parent
            if (d / "contract.json").is_file() and (d / "task.json").is_file():
                seen.add(d)
    return sorted(seen)


def _key(d: Path) -> str:
    return d.relative_to(DATA).as_posix().replace("/", "__")


def _template_ref(d: Path) -> tuple[str | None, str]:
    """(id@vN 또는 None, 어디서) — report.template.ref → template_pinned → 직군(sub, CURRENT 로)."""
    report = json.loads((d / "report.json").read_text("utf-8"))
    t = report.get("template")
    if isinstance(t, dict) and t.get("ref"):
        return str(t["ref"]), "report.template.ref"
    pinned = report.get("template_pinned")
    if isinstance(pinned, str) and "@v" in pinned:
        return pinned, "template_pinned"
    sub = report.get("sub")
    return (f"sub:{sub}" if sub else None), "sub (CURRENT)"


def _text(value: Any) -> Any:
    """JSON 으로 남길 값 — pydantic 모델·GeneratedFile 목록·튜플을 풀어서."""
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {str(k): _text(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [_text(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, set | frozenset) else items
    if hasattr(value, "__dataclass_fields__"):
        return {k: _text(getattr(value, k)) for k in value.__dataclass_fields__}
    return repr(value)


def render(out: Path) -> None:
    import task_spec
    from task_spec.nodes.starter.generate import (
        BuildInputs,
        accepted_input,
        hidden_input,
        public_input,
        starter_input,
    )
    from task_spec.schemas import GeneratedFile, HiddenPlan, TaskContract, TaskItem
    from task_spec.starter import conformance, hidden_helpers, material_fit, templates
    from task_spec.starter.contract import SpecView
    from task_spec.starter.images import TaskMaterial, grader_overlay
    from task_spec.starter.layers import stack_for
    from task_spec.starter.render import contract_markdown, render_params, render_readme
    from task_spec.starter.seed_sql import render_seed_sql, schema_problems
    from task_spec.starter.skeleton import render_skeleton
    from task_spec.starter.static_check import Overlay, static_check
    from task_spec.starter.ts_helpers import render_app_types

    src = Path(task_spec.__file__).resolve().parents[1]
    print(f"task_spec = {src}  templates = {templates.TEMPLATES_ROOT}", flush=True)
    out.mkdir(parents=True, exist_ok=True)

    def overlay(kind: str, root: Path, label: str = "") -> Overlay | None:
        if not root.is_dir():
            return None
        files = tuple(
            GeneratedFile(path=p.relative_to(root).as_posix(), content=p.read_text("utf-8"))
            for p in sorted(root.rglob("*"))
            if p.is_file()
        )
        return Overlay(kind=kind, files=files, label=label)  # type: ignore[arg-type]

    index: dict[str, Any] = {}

    def one(d: Path) -> None:
        key = _key(d)
        ref, where = _template_ref(d)
        rec: dict[str, Any] = {"build": d.relative_to(DATA).as_posix(), "ref_from": where}

        def field(name: str, fn: Callable[[], Any], rec: dict[str, Any] = rec) -> None:
            try:
                # 코드 판의 절대 경로(채점 스크립트 위치 등)는 <SRC> 로 — 두 판이 다른 폴더에 있다
                rec[name] = json.loads(
                    json.dumps(_text(fn()), ensure_ascii=False).replace(str(src), "<SRC>")
                )
            except Exception as e:  # 같은 입력이면 두 판이 같은 오류를 내야 한다 — 오류도 대조한다
                rec[name] = f"ERROR {type(e).__name__}: {str(e)[:500]}".replace(str(src), "<SRC>")
                rec.setdefault("_tracebacks", {})[name] = traceback.format_exc()[-2000:]

        try:
            if ref is None:
                raise ValueError("템플릿을 정할 수 없음")
            if ref.startswith("sub:"):
                t = templates.select_template(ref[4:])
                if t is None:
                    raise ValueError(f"직군 {ref[4:]} 템플릿 없음")
            else:
                tid, ver = ref.rsplit("@v", 1)
                t = templates.load_template(tid, int(ver))
            task = TaskItem.model_validate_json((d / "task.json").read_text("utf-8"))
            data = json.loads((d / "contract.json").read_text("utf-8"))
            contract = TaskContract.model_validate(_loose(data["contract"]))
            plan = HiddenPlan.model_validate(data["hidden_plan"])
        except Exception as e:
            rec["load_error"] = f"{type(e).__name__}: {str(e)[:300]}"
            index[key] = {"ref": ref, "load_error": rec["load_error"]}
            (out / f"{key}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
            return
        m = t.manifest
        rec["template"] = m.ref
        index[key] = {"ref": m.ref}
        ov = d / "overlays"
        starter = overlay("starter", ov / "starter")
        public = overlay("public_test", ov / "public")
        hidden = overlay("hidden", ov / "hidden")
        refs = (
            {
                p.name: overlay(
                    "ref_naive" if p.name.startswith("naive") else "ref_accepted", p, p.name
                )
                for p in sorted(ov.iterdir())
                if p.is_dir() and p.name not in ("starter", "hidden", "public")
            }
            if ov.is_dir()
            else {}
        )
        readme_path = d / "candidate" / "README.md"
        saved_readme = readme_path.read_text("utf-8") if readme_path.is_file() else None
        schema = (
            next((f.content for f in starter.files if f.path == m.seed_sql.schema_path), None)
            if starter is not None and m.seed_sql is not None
            else None
        )

        field(
            "predicates",
            lambda: {
                "is_java": templates.is_java(m),
                "is_python": templates.is_python(m),
                "supports_settings": templates.supports_settings(m),
                "supports_item_faults": material_fit.supports_item_faults(m),
                "conformance_applies": conformance.applies(m, contract),
                "code_written_paths": sorted(hidden_helpers.code_written_paths(m)),
            },
        )
        field("stack", lambda: stack_for(t))
        field("layer_rules", lambda: templates.candidate_layer_rules(t))
        field("contract_md", lambda: contract_markdown(contract, tables=m.naming.table))
        field("helper_hidden", lambda: hidden_helpers.render_contract_case(contract, plan, m))
        field(
            "helper_public",
            lambda: hidden_helpers.render_contract_case(contract, plan, m, audience="public"),
        )
        field("persistence_check", lambda: hidden_helpers.render_persistence_check(contract, m))
        field("params", lambda: render_params(plan, m))
        field("seed_sql", lambda: render_seed_sql(contract, m, schema))
        field("schema_problems", lambda: schema_problems(schema, contract, m))
        field("readme", lambda: render_readme(task, contract, t))
        field("app_types", lambda: render_app_types(contract, m))
        field("skeleton", lambda: render_skeleton(contract, m))
        field("conformance", lambda: conformance.render_conformance(contract, m))
        field("input_starter", lambda: starter_input(task, contract, t, public=public))
        field("input_public", lambda: public_input(task, contract, plan, t))
        field("input_hidden", lambda: hidden_input(task, contract, plan, t))
        if starter is not None:
            for design in task.accepted_designs:
                field(
                    f"input_accepted_{design.design_id}",
                    lambda design=design: accepted_input(
                        task, contract, t, starter, design, public=public
                    ),
                )
            field(
                "fix_starter",
                lambda: BuildInputs(
                    task=task, contract=contract, plan=plan, template=t
                ).fix_starter(list(starter.files)),
            )
        overlays = [x for x in (starter, public, hidden, *refs.values()) if x is not None]
        if overlays:
            readme = GeneratedFile(path="README.md", content=saved_readme) if saved_readme else None
            field(
                "static_check",
                lambda: static_check(
                    overlays,
                    template=t,
                    plan=plan,
                    spec=SpecView.from_task(task),
                    contract=contract,
                    readme=readme,
                ),
            )
        if hidden is not None:

            def config() -> Any:
                item = TaskMaterial(
                    source=d.name,
                    task=task,
                    contract=contract,
                    plan=plan,
                    common_id="regression",
                    revision=1,
                    ontology_version="unknown",
                    readme=saved_readme or "",
                    starter=starter,
                    hidden=hidden,
                    public=public,
                    refs=refs,
                )
                with tempfile.TemporaryDirectory() as tmp:
                    cfg = grader_overlay(t, item, Path(tmp) / "overlay")
                    files = sorted(
                        p.relative_to(Path(tmp) / "overlay").as_posix()
                        for p in (Path(tmp) / "overlay").rglob("*")
                        if p.is_file()
                    )
                return {"config": cfg, "overlay_files": files}

            field("grader_config", config)
        (out / f"{key}.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
        errors = [k for k, v in rec.items() if isinstance(v, str) and v.startswith("ERROR ")]
        print(f"{m.ref:36s} {key}" + (f"  오류 {errors}" if errors else ""), flush=True)

    for d in _builds():
        one(d)
    (out / "_index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1), "utf-8")


def diff(a: Path, b: Path) -> int:
    ia = json.loads((a / "_index.json").read_text("utf-8"))
    ib = json.loads((b / "_index.json").read_text("utf-8"))
    per: dict[str, Counter[str]] = defaultdict(Counter)
    differing: list[tuple[str, str, list[str]]] = []
    for key in sorted(set(ia) | set(ib)):
        ref = (ia.get(key) or ib.get(key) or {}).get("ref") or "?"
        if key not in ia or key not in ib:
            per[ref]["한쪽에만"] += 1
            differing.append((ref, key, ["(한쪽에만 있음)"]))
            continue
        ra = json.loads((a / f"{key}.json").read_text("utf-8"))
        rb = json.loads((b / f"{key}.json").read_text("utf-8"))
        ra.pop("_tracebacks", None)
        rb.pop("_tracebacks", None)
        fields = sorted(k for k in set(ra) | set(rb) if ra.get(k) != rb.get(k))
        per[ref]["빌드"] += 1
        per[ref]["필드"] += len([k for k in ra if not k.startswith("_")])
        per[ref]["오류 필드(양쪽 같음)"] += sum(
            1
            for k, v in ra.items()
            if isinstance(v, str) and v.startswith("ERROR ") and rb.get(k) == v
        )
        if "load_error" in ra:
            per[ref]["읽기 실패(양쪽)"] += 1
        if fields:
            per[ref]["다른 빌드"] += 1
            differing.append((ref, key, fields))
    family: dict[str, Counter[str]] = defaultdict(Counter)
    for ref, c in per.items():
        family[ref.split("@")[0]].update(c)
    print("템플릿 판별")
    for ref in sorted(per):
        print(f"  {ref:40s} {dict(per[ref])}")
    print("템플릿별 합계")
    for fam in sorted(family):
        print(f"  {fam:40s} {dict(family[fam])}")
    print(f"다른 빌드 {len(differing)}")
    for ref, key, fields in differing:
        print(f"  {ref} {key}: {', '.join(fields)}")
    return 1 if differing else 0


def main() -> None:
    global DATA
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("--out", required=True)
    r.add_argument(
        "--data", default=str(DATA), help="빌드 산출물이 있는 data/ (eval/build·archive)"
    )
    dd = sub.add_parser("diff")
    dd.add_argument("a")
    dd.add_argument("b")
    a = ap.parse_args()
    if a.cmd == "render":
        DATA = Path(a.data).resolve()
        render(Path(a.out).resolve())
    else:
        raise SystemExit(diff(Path(a.a), Path(a.b)))


if __name__ == "__main__":
    main()
