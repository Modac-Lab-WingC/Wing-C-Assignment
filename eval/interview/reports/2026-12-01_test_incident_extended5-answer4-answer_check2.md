# 사례 인터뷰 프롬프트 평가 — test (2026-12-01)

- 프롬프트: interview_incident_extended@5, interview_answer@4, interview_answer_check@2
- 모델: opencode:qwen3.8-flash (프롬프트 머리말)
- **경고: 작업 트리에 커밋하지 않은 변경 52건 — HEAD 413b95dbb70f 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_incident_extended@5 (파일 259782a348ff · 렌더 fddb1314722e · pending) · interview_answer@4 (파일 9ae193863a25 · 렌더 79f98e7d434e · pending) · interview_answer_check@2 (파일 a152374dc5b7 · 렌더 23140b911c19 · pending)
- 고정(--pin): interview_incident_extended=5 · provenance 판: interview_answer@4, interview_answer_check@2, interview_incident_extended@5
- ⑤ 정리 턴: 켜짐 (사례 판 v5 구조) · 호출 9번
- git 413b95dbb70f · 작업 트리 변경 52건 · 기준 해시 {'incident': '7c29f652ab2d'}
- 표본 5건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| completion | 0.6 | >= 0.8 | 미달 |
| reasks | 2 | <= 1 | 미달 |
| unavailable_ratio | 0.211 | <= 0.2 | 미달 |
| incident_missing | 0 | <= 0 | 통과 |
| incident_fix_tagged | 1.0 | >= 0.9 | 통과 |
| fix_trap_cases | 1.0 | >= 0.75 | 통과 |
| alt_reflected | 1.0 | >= 0.8 | 통과 |
| cleanup_ok | 1.0 | >= 0.8 | 통과 |
| naive_raw | 0 | <= 0 | 통과 |
| incident_symptom_condition | 0 | <= 0 | 통과 |
| symptom_leading | 0 | <= 0 | 통과 |
| incident_rule_clean | 0.8 | >= 0.8 | 통과 |
| surface_arrow | 1.0 | >= 0.8 | 통과 |
| incident_cjk | 0 | <= 0 | 통과 |

보고만: 유도 0 · targeted 0.938 · 사례 대화 평균 3.2턴 · 보충 질문 1번 · ④→③ 복귀 1번 · ④ 시도 대화 4건 · ⑤ 정리 턴 9번 · source_literals 채움 5 · hypotheses 채움 0 (사례 5건)

참고: LLM 단계 평균 22.0초 (p90 68.3초) · 토큰 {'in': 121594, 'out': 72173, 'reasoning': 47361} · 비용 $0.0522 (사례당 $0.0104)

| 표본 | 완성 | 끝 단계 | 대화 턴 | 재질문 | 유도 | 503 | 보충 질문 | 검증 | 조치 태그·함정 | 대안 | 정리 턴 | ④ 원문 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| test-01-stock-lost-update | O | competencies | 5 | 2 | 0 | 0/8 | 0 | True | 2/2·1 | O | O | · |
| test-02-token-refresh | X | success_interview | 3 | 0 | 0 | 3/9 | 1 | None | 2/2·1 | O | O | · |
| test-03-timezone-boundary | O | competencies | 3 | 0 | 0 | 0/6 | 0 | True | 3/3·1 | O | O | · |
| test-04-pool-exhaustion | O | competencies | 3 | 0 | 0 | 2/8 | 0 | True | 3/3·1 | O | OOO | - |
| test-05-pagination-drift | X | success_interview | 2 | 0 | 0 | 3/7 | 0 | None | 1/1·1 | - | OOO | · |
