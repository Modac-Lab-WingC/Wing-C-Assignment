# 사례 인터뷰 프롬프트 평가 — dev (2026-12-01)

- 프롬프트: interview_incident_extended@5, interview_answer@4, interview_answer_check@2
- 모델: opencode:qwen3.8-flash (프롬프트 머리말)
- **경고: 작업 트리에 커밋하지 않은 변경 26건 — HEAD a129bba53c50 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_incident_extended@5 (파일 259782a348ff · 렌더 fddb1314722e · pending) · interview_answer@4 (파일 9ae193863a25 · 렌더 79f98e7d434e · pending) · interview_answer_check@2 (파일 a152374dc5b7 · 렌더 23140b911c19 · pending)
- 고정(--pin): interview_incident_extended=5 · provenance 판: interview_answer@4, interview_answer_check@2, interview_incident_extended@5
- ⑤ 정리 턴: 켜짐 (사례 판 v5 구조) · 호출 11번
- git a129bba53c50 · 작업 트리 변경 26건 · 기준 해시 {'incident': '7c29f652ab2d'}
- 표본 5건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| completion | 0.8 | >= 0.8 | 통과 |
| reasks | 0 | <= 1 | 통과 |
| unavailable_ratio | 0.265 | <= 0.2 | 미달 |
| incident_missing | 0 | <= 0 | 통과 |
| incident_fix_tagged | 1.0 | >= 0.9 | 통과 |
| fix_trap_cases | 0.75 | >= 0.75 | 통과 |
| alt_reflected | 1.0 | >= 0.8 | 통과 |
| cleanup_ok | 0.909 | >= 0.8 | 통과 |
| naive_raw | 2 | <= 0 | 미달 |
| incident_symptom_condition | 0 | <= 0 | 통과 |
| symptom_leading | 0 | <= 0 | 통과 |
| incident_rule_clean | 1.0 | >= 0.8 | 통과 |
| surface_arrow | 1.0 | >= 0.8 | 통과 |
| incident_cjk | 0 | <= 0 | 통과 |

보고만: 유도 1 · targeted 0.818 · 사례 대화 평균 2.2턴 · 보충 질문 0번 · ④→③ 복귀 0번 · ④ 시도 대화 4건 · ⑤ 정리 턴 11번 · source_literals 채움 4 · hypotheses 채움 0 (사례 5건)

참고: LLM 단계 평균 23.4초 (p90 57.4초) · 토큰 {'in': 105046, 'out': 66834, 'reasoning': 43319} · 비용 $0.0472 (사례당 $0.0094)

| 표본 | 완성 | 끝 단계 | 대화 턴 | 재질문 | 유도 | 503 | 보충 질문 | 검증 | 조치 태그·함정 | 대안 | 정리 턴 | ④ 원문 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dev-01-payment-duplicate | O | competencies | 2 | 0 | 0 | 0/5 | 0 | True | 2/2·0 | O | O | ● |
| dev-02-stale-search | O | competencies | 2 | 0 | 0 | 2/7 | 0 | True | 3/3·2 | O | OOO | · |
| dev-03-batch-rerun | O | competencies | 3 | 0 | 0 | 1/7 | 0 | True | 2/2·1 | O | OO | ● |
| dev-04-deleted-open-log | O | competencies | 2 | 0 | 1 | 1/6 | 0 | True | 3/3·2 | O | XO | · |
| dev-05-cache-expiry | X | success_interview | 2 | 0 | 0 | 5/9 | 0 | None | 1/1·1 | - | OOO | - |
