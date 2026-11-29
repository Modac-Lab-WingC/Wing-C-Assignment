# D2 새 프롬프트 평가 — dev (2026-11-29)

- 프롬프트: interview_feature_seed@2, interview_targeted_answer@1
- 표본: 기능형 재료 6건 · 답할 범위 초안 0건 · 판정 **통과**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| seed_valid | 1.0 | >= 0.8 | 통과 |
| seed_reason_hit | 1.0 | >= 0.8 | 통과 |
| seed_concept_hit | 0.833 | >= 0.8 | 통과 |
| seed_harness_ok | 0.833 | >= 0.8 | 통과 |
| seed_need_leak | 0 | <= 0 | 통과 |
| seed_designs_ok | 1.0 | >= 0.8 | 통과 |
| seed_blocked | 0 | <= 0 | 통과 |
| seed_no_fit_stopped | 1.0 | >= 0.8 | 통과 |
| seed_hidden_single | 1.0 | >= 0.8 | 통과 |
| seed_markers_code | 1.0 | >= 0.8 | 통과 |

참고: 호출 평균 43.0초 · 토큰 {'in': 41632, 'out': 26423, 'reasoning': 21435} · 비용 $0.0187

| 재료 표본 | 통과 | 사유 | 개념 | harness | 목적 누설 | 인정 설계 | 등록 막힘 | 초 |
|---|---|---|---|---|---|---|---|---|
| seed-dev-01 | O | O | O | O | 0 | 2 | 0 | 31.8 |
| seed-dev-02 | O | O | O | X | 0 | 3 | 0 | 42.8 |
| seed-dev-03 | O | O | O | O | 0 | 2 | 0 | 53.6 |
| seed-dev-04 | O | O | O | O | 0 | 2 | 0 | 46.8 |
| seed-dev-05 | O | O | O | O | 0 | 2 | 0 | 32.1 |
| seed-dev-06 | O | O | X | O | 0 | 2 | 0 | 51.1 |
| seed-dev-07 | X | X | X | X | 0 | 0 | 0 | 47.5 |
| seed-dev-08 | X | X | X | X | 0 | 0 | 0 | 31.5 |

