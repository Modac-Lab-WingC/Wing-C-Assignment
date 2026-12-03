# 재료 베끼기 표본 — dev (2026-12-01)

- 프롬프트: interview_feature_seed@3, interview_targeted_answer@2 · 판정 **미달**
- **경고: 작업 트리에 커밋하지 않은 변경 18건 — HEAD 2fa044cb92ce 와 다른 코드·판일 수 있다 (재현하려면 커밋한 뒤 다시 돌린다)**
- 판 (실제로 쓴 고정 레지스트리): interview_feature_seed@3 (파일 e57a7656fbf7 · 렌더 42891b82a3f6 · pending) · interview_targeted_answer@2 (파일 9967ea1a8906 · 렌더 21a107c02345 · pending)
- 고정(--pin): interview_feature_seed=3 · provenance 판: interview_feature_seed@3
- git 2fa044cb92ce · 작업 트리 변경 18건 · 기준 해시 {'seed_answer': '74e7c65c8daf', 'probe': '1e68147dd21e'}

| 기준 | 값 | 규칙 | 결과 |
|---|---|---|---|
| seed_probe_unlike | 0.333 | >= 1.0 | 미달 |

보고만: 공개 재료 닮음 최대 0.92 · 0.7 넘게 닮은 재료 ['pub:sw.backend:list-query-per-row', 'pub:sw.frontend:concurrent-token-refresh'] · 견준 공개 재료 18 · 재지 못해 빠진 공개 재료 0 · 보인 예시와 닮음 2 · 보인 실제 예시 평균 2 · 비용 $0.0073

| 표본 | 같은 주제 공개 재료 | 통과 | 공개 재료 닮음 (가장 닮은 재료) | 견줌·빠짐 | 보인 예시 | 초 |
|---|---|---|---|---|---|---|
| seed-dev-copy-01 | pub:sw.backend:list-query-per-row | O | 0.81 (pub:sw.backend:list-query-per-row) | 4·0 | pub:sw.backend:list-query-per-row, pub:sw.backend:read-modify-write-lost-update | 28.3 |
| seed-dev-copy-02 | pub:sw.frontend:concurrent-token-refresh | O | 0.92 (pub:sw.frontend:concurrent-token-refresh) | 7·0 | pub:sw.frontend:concurrent-token-refresh, pub:sw.frontend:offline-replay-partial-failure | 21.7 |
| seed-dev-copy-03 | pub:sw.frontend:offline-replay-partial-failure | O | 0.38 (pub:sw.frontend:optimistic-not-rolled-back) | 7·0 | pub:sw.frontend:concurrent-token-refresh, pub:sw.frontend:optimistic-not-rolled-back | 25.1 |
