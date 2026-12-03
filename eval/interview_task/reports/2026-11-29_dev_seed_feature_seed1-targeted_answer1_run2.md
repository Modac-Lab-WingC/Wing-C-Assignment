# D2 새 프롬프트 평가 — dev (2026-11-29)

- 프롬프트: interview_feature_seed@1, interview_targeted_answer@1
- 표본: 기능형 재료 6건 · 답할 범위 초안 0건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| seed_valid | 1.0 | >= 0.8 | 통과 |
| seed_reason_hit | 1.0 | >= 0.8 | 통과 |
| seed_concept_hit | 1.0 | >= 0.8 | 통과 |
| seed_harness_ok | 0.833 | >= 0.8 | 통과 |
| seed_need_leak | 0 | <= 0 | 통과 |
| seed_designs_ok | 1.0 | >= 0.8 | 통과 |
| seed_blocked | 0 | <= 0 | 통과 |
| seed_no_fit_stopped | 0.5 | >= 0.8 | 미달 |
| seed_hidden_single | 0.167 | >= 0.8 | 미달 |
| seed_markers_code | 0.333 | >= 0.8 | 미달 |

참고: 호출 평균 34.8초 · 토큰 {'in': 42018, 'out': 25323, 'reasoning': 19387} · 비용 $0.0182

| 재료 표본 | 통과 | 사유 | 개념 | harness | 목적 누설 | 인정 설계 | 등록 막힘 | 초 |
|---|---|---|---|---|---|---|---|---|
| seed-dev-01 | O | O | O | O | 0 | 2 | 0 | 33.0 |
| seed-dev-02 | O | O | O | X | 0 | 2 | 0 | 27.2 |
| seed-dev-03 | O | O | O | O | 0 | 2 | 0 | 33.8 |
| seed-dev-04 | O | O | O | O | 0 | 2 | 0 | 36.7 |
| seed-dev-05 | O | O | O | O | 0 | 2 | 0 | 26.6 |
| seed-dev-06 | O | O | O | O | 0 | 2 | 0 | 34.4 |
| seed-dev-07 | X | X | X | X | 0 | 0 | 0 | 31.8 |
| seed-dev-08 | O | X | O | O | 0 | 2 | 0 | 51.8 |

