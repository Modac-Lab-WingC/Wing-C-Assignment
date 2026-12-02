# 사례 인터뷰 프롬프트 평가 — dev (2026-11-30)

- 프롬프트: interview_incident_extended@4, interview_answer@4, interview_answer_check@2
- 모델: opencode:qwen3.8-flash (프롬프트 머리말)
- 표본 5건 · 판정 **통과**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| completion | 0.8 | >= 0.8 | 통과 |
| reasks | 0 | <= 1 | 통과 |
| leading | 0 | <= 0 | 통과 |
| unavailable_ratio | 0.143 | <= 0.2 | 통과 |

참고: targeted 0.909 · 사례 대화 평균 2.2턴 · 보충 질문 0번 · ④→③ 복귀 0번 · LLM 단계 평균 21.4초 (p90 40.9초) · 토큰 {'in': 74839, 'out': 52499, 'reasoning': 32235} · 비용 $0.0359

사례 칸 내용 지표(보고만, #351): 사례 4건 · 규칙 위반 없음 0.0 · 정답 조치 태그 0.0 · 증상 '발생 조건' 덧붙음 4 · 한자 0

| 표본 | 완성 | 끝 단계 | 대화 턴 | 재질문 | 유도 | 503 | 보충 질문 | 검증 |
|---|---|---|---|---|---|---|---|---|
| dev-01-payment-duplicate | O | competencies | 2 | 0 | 0 | 0/5 | 0 | True |
| dev-02-stale-search | O | competencies | 2 | 0 | 0 | 0/5 | 0 | True |
| dev-03-batch-rerun | O | competencies | 2 | 0 | 0 | 0/5 | 0 | True |
| dev-04-deleted-open-log | O | competencies | 3 | 0 | 0 | 1/7 | 0 | True |
| dev-05-cache-expiry | X | trap_interview | 2 | 0 | 0 | 3/6 | 0 | None |
