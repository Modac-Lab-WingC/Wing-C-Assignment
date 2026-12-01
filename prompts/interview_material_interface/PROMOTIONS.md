# interview_material_interface 승격 기록

vN.md 는 평가한 그대로 고정한다 (prompt-registry §5). 데이터 과제 재료 인터페이스 (결정 6, `interview/interface.py`) — 인터뷰 ⑧ 마무리에서
데이터 직군(파일을 다루는 템플릿)의 회사 재료(co:) 기능형 과제에 입출력 파일·행 엔티티를 정한다. 명령 뼈대(`pipeline/run.py --date --raw --out`)는
코드가 템플릿에서 채우고, 결정적 검사에 걸리면 한 번 더 받는다. 공통 과제 행 `common_task.interface` 에 두고 빌드 계약 단계가 쓴다.
CURRENT 가 없으면 이 단계를 건너뛴다 (인터페이스 없이 계약이 명령·입출력을 정한다). 명세 생성 쪽 프롬프트라 생성기 예외가 아니다.

| 날짜 | 변경 | 모델 | 근거 | 승인 |
|---|---|---|---|---|
| 2026-12-01 | 첫 CURRENT = **v1** (파일 sha256 abb0bc5b9a7e…, prompt_sha256 0933bf6fb4e6…) | opencode:qwen3.8-flash (머리말) | 평가 `eval/interview_task/run_generation.py --pin interview_material_interface=1` — 운영 서비스 코드(재료 정리 → 재료 분석 → 함정 틀 → 기능형 명세 → 마무리), 개발 DB 공고 autoever_1_both#035. **dev 데이터 2** (seed-dev-05·06): 인터페이스 2/2 · 결정적 검사 문제 0 · 명세 어긋남 표시 1 (수용 기준의 함수 이름 `aggregate_daily_sales` 를 칸 이름으로 센 과검출) · 지원자 글 누설·토큰·틀·한자 0 ($0.090, `eval/interview_task/reports/2026-12-01_gen_dev.*`). **빌드 알파** (같은 명세·인터페이스 — `run_alpha --task-json … --incident-file materials.json#id`): 계약 2/2 통과 (11-30 인터페이스 없을 때 seed-dev-05 계약 멈춤) · seed-dev-06 review · seed-dev-05 는 계약 도우미의 parquet 입력 날짜·시각 형 버그로 failed → 도우미 수정(8360ed8) 뒤 review ($0.274). **test 데이터 2** (seed-test-05·06, 출력은 보지 않음): 인터페이스 2/2 · 결정적 검사 문제 0 · 명세 어긋남 0 · 누설·토큰·틀·한자 0 ($0.086, `…/2026-12-01_gen_test.*`). 비교 기준은 '인터페이스 없음' (CURRENT 없음 — 계약이 지어냄): 11-30 데이터 인터뷰 알파 계약 멈춤. 평가 비용 합계 $0.45. 남은 관찰: 표본이 dev·test 각 2건 — 운영 데이터 인터뷰로 다시 볼 것, 함정 없는 설계(⑪ 생략)는 재료 프롬프트 몫(묶음 C) | 사용자 (2026-12-01 "v1 승격") |
