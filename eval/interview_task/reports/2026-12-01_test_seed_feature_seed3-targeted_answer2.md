# D2 새 프롬프트 평가 — test (2026-12-01)

- 프롬프트: interview_feature_seed@3, interview_targeted_answer@2
- **경고: 작업 트리에 커밋하지 않은 변경 48건 — HEAD 413b95dbb70f 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_feature_seed@3 (파일 e57a7656fbf7 · 렌더 42891b82a3f6 · pending) · interview_targeted_answer@2 (파일 9967ea1a8906 · 렌더 21a107c02345 · pending)
- 고정(--pin): interview_feature_seed=3 · provenance 판: interview_feature_seed@3
- git 413b95dbb70f · 작업 트리 변경 48건 · 기준 해시 {'seed_answer': '74e7c65c8daf', 'probe': '1e68147dd21e'}
- 표본: 기능형 재료 6건 · 답할 범위 초안 0건 · 판정 **미달**

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| seed_valid | 1.0 | >= 0.8 | 통과 |
| seed_reason_hit | 1.0 | >= 0.8 | 통과 |
| seed_concept_hit | 1.0 | >= 0.8 | 통과 |
| seed_need_leak | 0 | <= 0 | 통과 |
| seed_designs_ok | 1.0 | >= 0.8 | 통과 |
| seed_blocked | 0 | <= 0 | 통과 |
| seed_no_fit_stopped | 1.0 | >= 0.8 | 통과 |
| seed_hidden_single | 1.0 | >= 0.8 | 통과 |
| seed_markers_code | 1.0 | >= 0.8 | 통과 |
| seed_harness_ok2 | 1.0 | >= 0.8 | 통과 |
| seed_trigger_ok | 1.0 | >= 0.8 | 통과 |
| seed_trigger_selfhit | 0.395 | >= 0.3 | 통과 |
| seed_leak_median | 12.5 | >= 8 | 통과 |
| seed_test_talk | 0.0 | <= 0.17 | 통과 |
| seed_kind_leaks | 3 | <= 0 | 미달 |
| seed_rule_clean | 0.5 | >= 0.6 | 미달 |
| seed_trapless | 0.0 | <= 0.2 | 통과 |
| seed_example_similar | 0 | <= 0 | 통과 |
| seed_hidden_device | 0 | <= 0 | 통과 |
| seed_notes_cover | 1.0 | >= 0.8 | 통과 |
| seed_rules_valid | 1.0 | >= 1.0 | 통과 |
| seed_cjk | 0 | <= 0 | 통과 |

참고: 호출 평균 46.1초 · 토큰 {'in': 52456, 'out': 27813, 'reasoning': 21476} · 비용 $0.0209

보고만: 예전 harness 지표(성능 사례가 아니면 비움) 0.833 · 맞춤 표시 1 · 보인 실제 예시 평균 1.67

| 재료 표본 | 통과 | 사유 | 개념 | harness(d4) | 목적 누설 | 인정 설계 | 단서어 | 금지어 | 시험 말 | 함정 없음 | 숨은 장치 | 초 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| seed-test-01 | O | O | O | O | 0 | 2 | 7 | 13 | 0 | - | 0 | 49.5 |
| seed-test-02 | O | O | O | O | 0 | 2 | 7 | 14 | 0 | - | 0 | 97.7 |
| seed-test-03 | O | O | O | O | 0 | 2 | 7 | 12 | 0 | - | 0 | 26.5 |
| seed-test-04 | O | O | O | O | 0 | 2 | 7 | 12 | 0 | - | 0 | 36.7 |
| seed-test-05 | O | O | O | O | 0 | 2 | 7 | 12 | 0 | - | 0 | 46.3 |
| seed-test-06 | O | O | O | O | 0 | 2 | 8 | 20 | 0 | - | 0 | 20.1 |
| seed-test-07 | X | X | X | X | 0 | 0 | 0 | 0 | 0 | - | 0 | 21.9 |

