"""데이터 과제 재료 인터페이스 (결정 6 [확정: 2026-12-01 사용자]).

공개 데이터 재료는 레포 인터페이스 파일(incidents/public_v1/interfaces)이 명령·입출력 파일·행 엔티티를 고정하고 코드가 계약에 채운다
(starter/interface.fit_interface). 인터뷰가 만든 회사 재료(co:)에는 그 파일이 없어 계약이 그것을 LLM 으로 지어내다 멈췄다
(2026-11-30 S-F14 seed-dev-05 — 입력 환경 db·날짜 폴더 없음·행 엔티티 없음, 인터페이스 없는 데이터 알파 0/8 review).

⑧ 마무리에서 완성된 명세와 틀 적용 재료를 보고 만들어 그 공고의 공통 과제 행(common_task.interface)에 둔다 — 빌드 계약 단계가 공개 재료
파일 대신 쓴다. 명령 뼈대(pipeline/run.py --date --raw --out, 종료 코드 0·1)는 코드가 템플릿에서, 입출력 파일·행 엔티티는 LLM 이
(interview_material_interface — CURRENT 는 평가를 통과한 뒤). 결정적 검사에 걸리면 한 번 다시 받고, 그래도 걸리면 만들지 않는다.
막지 않는다 — 못 만들면 표시만 남기고 예전처럼 계약이 정한다.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from pydantic import ValidationError

from task_spec.llm import LLMClient
from task_spec.llm.hanja import call_korean
from task_spec.nodes.pseudonymize.detectors import TOKEN_RE
from task_spec.prompting import PromptRegistry, assemble
from task_spec.schemas import (
    InterviewInterfaceInput,
    InterviewInterfaceOutput,
    MaterialInterface,
    Provenance,
    PublicIncident,
    TaskItem,
    TrapFrame,
)
from task_spec.schemas.incident import (
    InterfaceCommand,
    InterfaceEntity,
    InterfaceField,
    InterfaceFile,
    InterfaceResponse,
)
from task_spec.schemas.pseudo_text import PseudonymizedText
from task_spec.spec.incidents import match_terms, mentions
from task_spec.spec.interface_terms import (
    FLAG_SPEC_INTERFACE,
    spec_interface_flags,
    spec_other_names,
)
from task_spec.starter.forbidden_storage import forbidden_for
from task_spec.starter.templates import Template

logger = logging.getLogger(__name__)

INTERFACE_PROMPT = "interview_material_interface"
FLAG_INTERFACE = "재료 인터페이스(자동 생성 — 확인 필요): "
FLAG_INTERFACE_FAILED = "재료 인터페이스를 만들지 못함 — 계약이 명령·입출력 파일을 LLM 으로 정함 (데이터 빌드가 실패하기 쉬움)"
FLAG_INTERFACE_SPEC = "명세 공개 요구·수용 기준의 형식·칸 이름이 재료 인터페이스에 없음 — "
# 데이터 템플릿 명령 뼈대 — templates/data/python-duckdb/*/project/pipeline/run.py 의 argparse 와 같다 (테스트가 대조한다)
COMMAND_PATH = "pipeline/run.py"
_OPTIONS = (
    InterfaceField(
        name="date",
        type="date",
        constraints="실행 날짜 (YYYY-MM-DD) — 스케줄러가 그날 날짜로 부른다",
    ),
    InterfaceField(name="raw", type="string", constraints="입력 폴더 — 읽기만 한다"),
    InterfaceField(
        name="out", type="string", constraints="출력 폴더 — 작업이 쓰는 파일은 모두 이 아래에 둔다"
    ),
)
_RESPONSES = (
    InterfaceResponse(status=0, description="성공 — 출력 폴더에 결과를 기록함"),
    InterfaceResponse(status=1, description="실패 — 오류 내용을 표준 오류에 출력함"),
)
_ENTITY_NAME = re.compile(r"^[A-Z][A-Za-z0-9]*$")
_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_FIELD_TYPES = frozenset({"string", "integer", "number", "boolean", "date", "datetime"})
# 파일 위치 — 뿌리 자리표시자 뒤에는 영문·숫자·_-.=* 와 / 만 (다른 자리표시자·공백·콜론(링크)·위로 가기 없음). 날짜 폴더 이름(YYYY-MM-DD)도 이 글자
_INPUT_PATH = re.compile(r"^\{raw\}/\{date\}/[A-Za-z0-9_\-.=*]+(?:/[A-Za-z0-9_\-.=*]+)*$")
_OUTPUT_PATH = re.compile(r"^\{out\}/[A-Za-z0-9_\-.=*]+(?:/[A-Za-z0-9_\-.=*]+)*$")


@dataclass
class InterfaceResult:
    interface: MaterialInterface | None = None
    flags: list[str] = field(default_factory=list)
    provenance: list[Provenance] = field(default_factory=list)


def wanted(template: Template | None, incident: PublicIncident | None) -> bool:
    """만들 대상 — 파일을 다루는 템플릿(데이터)의 회사 재료(co:) 기능형 과제."""
    return (
        template is not None
        and "file" in template.manifest.interfaces
        and incident is not None
        and incident.feature is not None
        and incident.incident_id.startswith("co:")
    )


def template_json(template: Template) -> str:
    """명령 뼈대와 하네스 범위 — 코드가 채우는 부분 (LLM 은 바꾸지 않는다)."""
    scope = template.manifest.harness_scope
    return json.dumps(
        {
            "command": {
                "path": COMMAND_PATH,
                "options": [o.model_dump(exclude_none=True) for o in _OPTIONS],
                "exit_codes": {str(r.status): r.description for r in _RESPONSES},
            },
            "harness": {
                "fixture_kinds": list(scope.fixture_kinds) if scope is not None else ["file"],
                "input_path_prefix": "{raw}/{date}/",
                "output_path_prefix": "{out}/",
                "formats": ["jsonl", "csv", "parquet"],
                "hint": scope.hint if scope is not None else "",
            },
        },
        ensure_ascii=False,
    )


def public_examples(interfaces: Mapping[str, MaterialInterface]) -> tuple[str, list[str]]:
    """예시로 보일 공개 재료 인터페이스 JSON 과 그 재료 id (provenance fewshot_ids — 불변식 8)."""
    chosen = [interfaces[k] for k in sorted(interfaces) if k.startswith("pub:")]
    return (
        json.dumps([i.model_dump(mode="json") for i in chosen], ensure_ascii=False)
        if chosen
        else "(없음)",
        [i.incident_id for i in chosen],
    )


def spec_text(task: TaskItem) -> str:
    """명세에서 지원자에게 보이는 글 — 제목·상황·공개 요구·공개 수용 기준·1단계 자료(본문 앞부분)."""
    lines = [f"제목: {task.title or ''}", f"상황: {task.scenario or ''}"]
    lines += [f"공개 요구 {r.req_id}: {r.text}" for r in task.requirements]
    lines += [f"공개 수용 기준 {a.ac_id}: {a.text}" for a in task.acceptance_public]
    lines += [f"자료 {a.artifact_id} {a.title}: {a.content[:600]}" for a in task.artifacts]
    return "\n".join(lines)


def build_interface(
    out: InterviewInterfaceOutput, incident_id: str, clean: Callable[[str], str]
) -> MaterialInterface:
    """초안 → 재료 인터페이스 — 명령 뼈대를 채우고 id 를 매긴다. 글은 clean(가명화 검사)을 거친다. 스키마를 어기면 ValidationError."""

    def fld(f: InterfaceField) -> InterfaceField:
        return f.model_copy(
            update={"constraints": clean(f.constraints) if f.constraints else f.constraints}
        )

    command = InterfaceCommand(
        endpoint_id="e1",
        path=COMMAND_PATH,
        summary=clean(out.command_summary),
        options=list(_OPTIONS),
        responses=list(_RESPONSES),
    )
    files = [
        InterfaceFile(
            fixture_id=f"f{i}",
            role=f.role,
            path=clean(f.path.strip()),
            format=f.format,
            entity=f.entity.strip(),
            summary=clean(f.summary),
            content=clean(f.content),
        )
        for i, f in enumerate(out.files, 1)
    ]
    entities = [
        InterfaceEntity(entity_id=f"m{i}", name=m.name.strip(), fields=[fld(x) for x in m.fields])
        for i, m in enumerate(out.entities, 1)
    ]
    return MaterialInterface.model_validate(
        {
            "incident_id": incident_id,
            "commands": [command.model_dump()],
            "files": [f.model_dump() for f in files],
            "entities": [m.model_dump() for m in entities],
        }
    )


def _texts(iface: MaterialInterface) -> list[tuple[str, str]]:
    """지원자에게 보이는 글 — 파일 위치도 공개 계약 그대로 나간다 (예: {out}/dedup_…/ 이면 금지어가 위치로 샌다)."""
    out = [("command.summary", iface.commands[0].summary)]
    for f in iface.files:
        out += [
            (f"{f.fixture_id}.path", f.path),
            (f"{f.fixture_id}.summary", f.summary),
            (f"{f.fixture_id}.content", f.content),
        ]
    for m in iface.entities:
        out.append((f"{m.entity_id}.name", m.name))
        for x in m.fields:
            out.append((f"{m.entity_id}.{x.name}", f"{x.name} {x.constraints or ''}"))
    return out


def interface_problems(
    iface: MaterialInterface, incident: PublicIncident, frame: TrapFrame | None = None
) -> list[str]:
    """결정적 검사 — 하네스가 깔고 읽을 수 있는 배치인지, 공개 글이 새는 말을 쓰지 않는지. 계약 단계 누설 검사는 고정 부분(이 인터페이스)을
    건너뛰므로 여기서만 막을 수 있다 (starter/interface)."""
    problems: list[str] = []
    inputs = [f for f in iface.files if f.role == "input"]
    outputs = [f for f in iface.files if f.role == "output"]
    if not inputs or not outputs:
        problems.append("입력 파일과 출력 파일이 하나 이상씩 있어야 함")
    for f in inputs:
        if not _INPUT_PATH.fullmatch(f.path) or {".", ".."} & set(f.path.split("/")):
            problems.append(
                f"입력 파일 {f.fixture_id} 위치는 {{raw}}/{{date}}/ 아래 — 영문·숫자·_-.=* 와 / 만 (다른 자리표시자·위로 가기 없이)"
            )
    for f in outputs:
        if not _OUTPUT_PATH.fullmatch(f.path) or {".", ".."} & set(f.path.split("/")):
            problems.append(
                f"출력 파일 {f.fixture_id} 위치는 {{out}}/ 아래 — 영문·숫자·_-.=* 와 / 만 (다른 자리표시자·위로 가기 없이)"
            )
    if clash := _clashes([f.path for f in iface.files]):
        problems.append(
            f"파일 위치가 겹침 ({clash}쌍) — 파일마다 다른 폴더로 (작업은 폴더의 파일을 한꺼번에 읽는다), 파일 이름을 다른 파일의 폴더로 쓰지 않는다"
        )
    for m in iface.entities:
        if not _ENTITY_NAME.match(m.name):
            problems.append(f"엔티티 {m.entity_id} 이름은 영문 PascalCase 로")
        for i, x in enumerate(m.fields, 1):
            if not _FIELD_NAME.match(x.name):
                problems.append(f"엔티티 {m.entity_id} 의 {i}번째 칸 이름은 영문 snake_case 로")
            if x.type not in _FIELD_TYPES:
                problems.append(
                    f"엔티티 {m.entity_id} 의 {i}번째 칸 형식은 {', '.join(sorted(_FIELD_TYPES))} 가운데 하나로"
                )
    seed = incident.feature
    texts = _texts(iface)

    def hits(words: Iterable[str]) -> list[str]:
        return sorted({w for w in words if w and any(mentions(w, t) for _, t in texts)})

    # 기능형 재료 하위 칸(등록 규칙상 LLM 입력 칸 — spec.company_incidents.LLM_FIELDS 의 feature)과 함정 틀(LLM 이 쓴 글)의 말은 이름을
    # 댄다. 숨은 낱말·피할 낱말은 LLM 입력 칸이 아니라(OTHER_FIELDS) 다음 입력에 싣지 않고 수만 말한다
    if leaked := hits(
        [
            *((*seed.leak_terms, *seed.stage2_cause_terms, *seed.trigger_terms) if seed else ()),
            *(frame.forbidden_terms if frame is not None else ()),
        ]
    ):
        problems.append(f"공개 글에 쓰면 안 되는 말 — {', '.join(leaked[:6])}")
    if unnamed := hits([*match_terms(incident.hidden_terms), *incident.avoid_terms]):
        problems.append(
            f"공개 글에 재료가 숨기는 낱말 {len(unnamed)}개 — 원인·해법·고유명을 가리키는 말을 빼고 업무 말로 쓴다"
        )
    # 계약 검사 4·시작 코드 정적 검사와 같은 규칙 (끝 낱말들이 같으면, 단·복수 같게) — 고정 부분은 계약 LLM 이 뺄 수 없어 계약이 멈춘다
    if frame is not None and (
        banned := [m.name for m in iface.entities if forbidden_for(m.name, frame.forbidden_storage)]
    ):
        problems.append(f"공개 계약에 두지 않을 엔티티 — {', '.join(banned)}")
    if tokens := sorted({t for _, text in _texts(iface) for t in TOKEN_RE.findall(text)}):
        problems.append(f"가명화 토큰이 공개 글에 있음 — {', '.join(tokens[:4])}")
    return problems


def _clashes(paths: Sequence[str]) -> int:
    """겹치는 위치 쌍의 수 — 같은 폴더(글로브가 겹치거나 같은 파일; 템플릿의 data_files 는 폴더 하나의 파일을 모두 읽는다)이거나 한 위치가
    다른 위치의 폴더 경로로 쓰이는 경우."""
    folder = [p.rsplit("/", 1)[0] for p in paths]
    return sum(
        folder[i] == folder[j]
        or paths[j].startswith(paths[i] + "/")
        or paths[i].startswith(paths[j] + "/")
        for i in range(len(paths))
        for j in range(i + 1, len(paths))
    )


def spec_mismatch(task: TaskItem, iface: MaterialInterface) -> list[tuple[str, list[str]]]:
    """명세 공개 요구·공개 수용 기준이 쓴 형식·칸 이름 가운데 인터페이스에 없는 것 — 공개 재료는 명세가 인터페이스를 따르지만
    (spec/feature 의 spec_interface_problems), 인터뷰 회사 재료는 명세가 먼저 승인 대상으로 만들어져 인터페이스가 명세를 따라야 한다.
    어긋나면 계약이 인터페이스(고정)와 명세 사이에서 멈추거나 명세 요구를 시험하지 못한다. 스케줄 등록 요구는 인터페이스가 고칠 수 없어
    보지 않는다."""
    return spec_other_names(
        [
            *((r.req_id, r.text) for r in task.requirements),
            *((a.ac_id, a.text) for a in task.acceptance_public),
        ],
        iface,
    )


def _where(mismatch: Sequence[tuple[str, Sequence[str]]]) -> str:
    return "; ".join(f"{i} {'·'.join(words)}" for i, words in mismatch)


def summary_flag(iface: MaterialInterface) -> str:
    """⑧·빌드 승인 확인용 한 줄 — 명령·입력·출력 위치와 행 엔티티."""
    ins = ", ".join(f"{f.path} ({f.entity})" for f in iface.files if f.role == "input")
    outs = ", ".join(f"{f.path} ({f.entity})" for f in iface.files if f.role == "output")
    return f"{FLAG_INTERFACE}명령 {COMMAND_PATH} --date --raw --out · 입력 {ins} · 출력 {outs}"


async def draft_interface(
    incident: PublicIncident,
    *,
    material: PseudonymizedText,
    spec: PseudonymizedText,
    task: TaskItem,
    template: Template,
    examples: tuple[str, Sequence[str]],
    llm: LLMClient,
    prompts: PromptRegistry,
    ontology_version: str,
    clean: Callable[[str], str],
    frame: TrapFrame | None = None,
) -> InterfaceResult:
    """재료 인터페이스 초안 — 두 번까지 (결정적 검사에 걸린 문제를 다음 입력에). 못 만들면 interface=None 과 표시.
    task 는 spec 글을 만든 명세 — 명세와 어긋난 형식·칸 이름(spec_mismatch)도 다시 받는 사유지만, 그것만 남은 답은 버리지 않는다:
    인터페이스가 없으면 계약이 명령·입출력을 통째로 지어내 더 나쁘다 (덜 어긋난 답을 표시와 함께 쓴다).
    clean(가명화 검사)이 거절한 글도 다시 받는 사유다. 두 번째 호출이 LLM 오류로 끝나도 앞 답·provenance 는 남긴다 (예외를 올리지 않는다)."""
    res = InterfaceResult()
    prompt_t = prompts.get(INTERFACE_PROMPT)
    examples_json, example_ids = examples
    note = "(없음)"
    fallback: tuple[MaterialInterface, list[tuple[str, list[str]]]] | None = None

    def spent(p: Provenance) -> Provenance:
        return p.model_copy(
            update={"fewshot_ids": list(dict.fromkeys([*p.fewshot_ids, *example_ids]))}
        )

    for _ in range(2):
        # 조립(가명화 타입 검사·입력 스키마)은 감싸지 않는다 — 회귀가 LLM 실패처럼 묻히지 않게 (서비스가 오류 로그로 남긴다)
        prompt = assemble(
            prompt_t,
            InterviewInterfaceInput(
                material=material,
                spec=spec,
                template_json=template_json(template),
                public_examples=examples_json,
                fix_note=note,
            ),
            ontology_version=ontology_version,
        )
        try:
            r = await call_korean(llm, prompt, InterviewInterfaceOutput)
        except Exception as exc:  # noqa: BLE001 — 선택 단계: 앞 답·provenance 를 남기고 멈춘다 (재시도는 llm 래퍼가 했다)
            logger.warning("interview_interface_call_failed type=%s", type(exc).__name__)
            if (p := getattr(exc, "provenance", None)) is not None:
                res.provenance.append(
                    spent(p)
                )  # 실패까지 쓴 토큰·비용 (SchemaViolation·EmptyResponse)
            break
        res.provenance.append(spent(r.provenance))
        out: InterviewInterfaceOutput = r.parsed  # type: ignore[assignment]
        try:
            iface = build_interface(out, incident.incident_id, clean)
        except ValidationError as exc:
            problems = [
                f"{'.'.join(map(str, e['loc'])) or '-'}: {e['msg']}" for e in exc.errors()[:5]
            ]
        except (
            ValueError
        ) as exc:  # clean 의 가명화 검사 거절 — 메시지는 화면에 보여도 되는 고정 문구
            problems = [f"{exc} — 공개 글에 연락처·링크 모양이나 [..._N] 꼴 토큰을 쓰지 않는다"]
        else:
            problems = interface_problems(iface, incident, frame)
            if not problems:
                mismatch = spec_mismatch(task, iface)
                if not mismatch:
                    return _accepted(res, iface, task)
                if fallback is None or _size(mismatch) <= _size(fallback[1]):
                    fallback = (iface, mismatch)
                problems = [
                    f"명세(승인 대상 — 바꾸지 않음)의 공개 요구·수용 기준이 쓴 형식·칸 이름이 인터페이스에 없음: {_where(mismatch)} — "
                    "그 형식의 파일(jsonl·csv·parquet 가운데)·그 이름의 칸을 인터페이스에 둔다"
                ]
        note = _note(problems, clean)
    if fallback is not None:
        return _accepted(res, fallback[0], task)
    res.flags.append(FLAG_INTERFACE_FAILED)
    return res


def _note(problems: Sequence[str], clean: Callable[[str], str]) -> str:
    """다음 입력의 '앞 답의 문제' — 사유에 LLM 답의 조각(검증 오류 문구 등)이 섞일 수 있어 다른 LLM 글처럼 가명화 검사를 거친다.
    거절되면 내용 없이 고정 문구로."""
    text = "\n".join(f"- {p}" for p in problems)
    try:
        return clean(text)
    except ValueError:
        return "- 앞 답이 검사에 걸림 (내용은 싣지 않음) — 규칙을 다시 지켜 처음부터 쓴다"


def _size(mismatch: Sequence[tuple[str, Sequence[str]]]) -> int:
    return sum(len(words) for _, words in mismatch)


def _accepted(res: InterfaceResult, iface: MaterialInterface, task: TaskItem) -> InterfaceResult:
    res.interface = iface
    res.flags += [summary_flag(iface), *spec_flags(task, iface)]
    return res


def spec_flags(task: TaskItem, iface: MaterialInterface) -> list[str]:
    """명세 ↔ 인터페이스 확인 표시 — 공개 요구·수용 기준의 없는 형식·칸 이름(spec_mismatch), 상황 글·1단계 자료의 다른 형식·칸
    이름 (공개 재료와 같은 표시 — spec_interface_flags). ⑧ 에서 과제 글을 고치면 다시 계산한다 (refresh_spec_flags)."""
    flags = (
        [f"{FLAG_INTERFACE_SPEC}{_where(m)} (확인 필요)"]
        if (m := spec_mismatch(task, iface))
        else []
    )
    return flags + spec_interface_flags(
        task.scenario or "", [a.content for a in task.artifacts], iface
    )


def refresh_spec_flags(task: TaskItem, iface: MaterialInterface | None) -> TaskItem:
    """⑧ 과제 고치기 — 고친 명세로 명세 ↔ 인터페이스 표시를 다시 계산한다 (인터페이스는 글 고치기로 바뀌지 않는다). 인터페이스가 없으면
    그대로 (공개 재료의 같은 표시는 명세 생성이 붙인 것을 둔다)."""
    if iface is None:
        return task
    kept = [
        f for f in task.review_flags if not f.startswith((FLAG_INTERFACE_SPEC, FLAG_SPEC_INTERFACE))
    ]
    return task.model_copy(
        update={"review_flags": list(dict.fromkeys([*kept, *spec_flags(task, iface)]))}
    )
