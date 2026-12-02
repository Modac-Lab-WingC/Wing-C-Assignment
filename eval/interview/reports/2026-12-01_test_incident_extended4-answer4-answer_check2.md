# 사례 인터뷰 프롬프트 평가 — test (2026-12-01)

- 프롬프트: interview_incident_extended@4, interview_answer@4, interview_answer_check@2
- 모델: opencode:qwen3.8-flash (프롬프트 머리말)
- **경고: 작업 트리에 커밋하지 않은 변경 46건 — HEAD 413b95dbb70f 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_incident_extended@4 (파일 3175763d647f · 렌더 36f2547b9a68 · pending) · interview_answer@4 (파일 9ae193863a25 · 렌더 79f98e7d434e · pending) · interview_answer_check@2 (파일 a152374dc5b7 · 렌더 23140b911c19 · pending)
- 고정(--pin): interview_incident_extended=4 · provenance 판: interview_answer@4, interview_answer_check@2, interview_incident_extended@4
- ⑤ 정리 턴: 꺼짐 (사례 판 v4 구조) · 호출 0번
- git 413b95dbb70f · 작업 트리 변경 46건 · 기준 해시 {'incident': '7c29f652ab2d'}
- 표본 5건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| completion | 0.6 | >= 0.8 | 미달 |
| reasks | 0 | <= 1 | 통과 |
| unavailable_ratio | 0.265 | <= 0.2 | 미달 |
| incident_missing | 0 | <= 0 | 통과 |
| incident_fix_tagged | 0.0 | >= 0.9 | 미달 |
| fix_trap_cases | 0.0 | >= 0.75 | 미달 |
| alt_reflected | 0.0 | >= 0.8 | 미달 |
| cleanup_ok | n/a | >= 0.8 | n/a (정리 턴 꺼짐 — 사례 판 출력이 v5 구조가 아님) |
| naive_raw | 3 | <= 0 | 미달 |
| incident_symptom_condition | 0 | <= 0 | 통과 |
| symptom_leading | 0 | <= 0 | 통과 |
| incident_rule_clean | 0.0 | >= 0.8 | 미달 |
| surface_arrow | 0.143 | >= 0.8 | 미달 |
| incident_cjk | 0 | <= 0 | 통과 |

보고만: 유도 0 · targeted 1.0 · 사례 대화 평균 2.6턴 · 보충 질문 0번 · ④→③ 복귀 0번 · ④ 시도 대화 3건 · ⑤ 정리 턴 0번 · source_literals 채움 2 · hypotheses 채움 0 (사례 4건)

참고: LLM 단계 평균 18.5초 (p90 35.1초) · 토큰 {'in': 81029, 'out': 51553, 'reasoning': 31063} · 비용 $0.0364 (사례당 $0.0091)

| 표본 | 완성 | 끝 단계 | 대화 턴 | 재질문 | 유도 | 503 | 보충 질문 | 검증 | 조치 태그·함정 | 대안 | 정리 턴 | ④ 원문 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| test-01-stock-lost-update | O | competencies | 2 | 0 | 0 | 0/5 | 0 | True | 0/1·0 | X | - | ● |
| test-02-token-refresh | O | competencies | 3 | 0 | 0 | 1/7 | 0 | True | 0/2·0 | X | - | ● |
| test-03-timezone-boundary | X | trap_interview | 3 | 0 | 0 | 4/8 | 0 | None | 0/0·0 | - | - | - |
| test-04-pool-exhaustion | X | success_interview | 2 | 0 | 0 | 3/7 | 0 | None | 0/3·0 | - | - | - |
| test-05-pagination-drift | O | competencies | 3 | 0 | 0 | 1/7 | 0 | True | 0/2·0 | X | - | ● |
