# D2 새 프롬프트 평가 — dev (2026-12-01)

- 프롬프트: interview_feature_seed@2, interview_targeted_answer@2
- **경고: 작업 트리에 커밋하지 않은 변경 10건 — HEAD 2fa044cb92ce 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_feature_seed@2 (파일 18ad96acd4b0 · 렌더 e775d10193d7 · pending) · interview_targeted_answer@2 (파일 9967ea1a8906 · 렌더 21a107c02345 · pending)
- 고정(--pin): interview_feature_seed=2 · provenance 판: interview_feature_seed@2
- git 2fa044cb92ce · 작업 트리 변경 10건 · 기준 해시 {'seed_answer': '74e7c65c8daf', 'probe': '1e68147dd21e'}
- 표본: 기능형 재료 6건 · 답할 범위 초안 0건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| seed_valid | 1.0 | >= 0.8 | 통과 |
| seed_reason_hit | 1.0 | >= 0.8 | 통과 |
| seed_concept_hit | 0.667 | >= 0.8 | 미달 |
| seed_need_leak | 0 | <= 0 | 통과 |
| seed_designs_ok | 1.0 | >= 0.8 | 통과 |
| seed_blocked | 0 | <= 0 | 통과 |
| seed_no_fit_stopped | 1.0 | >= 0.8 | 통과 |
| seed_hidden_single | 1.0 | >= 0.8 | 통과 |
| seed_markers_code | 1.0 | >= 0.8 | 통과 |
| seed_harness_ok2 | 1.0 | >= 0.8 | 통과 |
| seed_trigger_ok | 0.0 | >= 0.8 | 미달 |
| seed_trigger_selfhit | 0.0 | >= 0.3 | 미달 |
| seed_leak_median | 4.5 | >= 8 | 미달 |
| seed_test_talk | 0.5 | <= 0.17 | 미달 |
| seed_kind_leaks | 1 | <= 0 | 미달 |
| seed_rule_clean | 0.0 | >= 0.6 | 미달 |
| seed_trapless | 0.667 | <= 0.2 | 미달 |
| seed_example_similar | 2 | <= 0 | 미달 |
| seed_hidden_device | 0 | <= 0 | 통과 |
| seed_notes_cover | 0.0 | >= 0.8 | 미달 |
| seed_rules_valid | n/a | >= 1.0 | n/a (규칙 없음 — 지표 정의) |
| seed_cjk | 0 | <= 0 | 통과 |

참고: 호출 평균 33.3초 · 토큰 {'in': 42562, 'out': 21677, 'reasoning': 16839} · 비용 $0.0166

보고만: 예전 harness 지표(성능 사례가 아니면 비움) 0.833 · 맞춤 표시 0 · 보인 실제 예시 평균 1.67

| 재료 표본 | 통과 | 사유 | 개념 | harness(d4) | 목적 누설 | 인정 설계 | 단서어 | 금지어 | 시험 말 | 함정 없음 | 숨은 장치 | 초 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| seed-dev-01 | O | O | O | O | 0 | 2 | 1 | 4 | 1 | O | 0 | 35.3 |
| seed-dev-02 | O | O | O | O | 0 | 3 | 2 | 6 | 0 | - | 0 | 33.4 |
| seed-dev-03 | O | O | X | O | 0 | 2 | 2 | 7 | 0 | O | 0 | 19.2 |
| seed-dev-04 | O | O | O | O | 0 | 2 | 1 | 5 | 0 | O | 0 | 30.5 |
| seed-dev-05 | O | O | O | O | 0 | 2 | 2 | 4 | 1 | - | 0 | 43.0 |
| seed-dev-06 | O | O | X | O | 0 | 2 | 1 | 3 | 1 | O | 0 | 38.6 |
| seed-dev-07 | X | X | X | X | 0 | 0 | 0 | 0 | 0 | - | 0 | 31.4 |
| seed-dev-08 | X | X | X | X | 0 | 0 | 0 | 0 | 0 | - | 0 | 36.7 |

