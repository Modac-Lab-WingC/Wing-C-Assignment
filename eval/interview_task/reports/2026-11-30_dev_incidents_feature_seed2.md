# 재료 평가 — 실제 사례 대화 출력 입력 (2026-11-30)

- 프롬프트: interview_feature_seed@2, interview_targeted_answer@1 · 입력: `2026-11-30_dev_incident_extended4-answer4-answer_check2.json` · 판정 없음 (내용 지표 보고)

| 지표 | 값 |
|---|---|
| seed_samples | 4 |
| seed_valid | 1.0 |
| seed_stopped | 0 |
| seed_designs_ok | 1.0 |
| seed_hidden_single | 1.0 |
| seed_markers_code | 1.0 |
| seed_rule_clean | 0.0 |
| seed_trapless | 1.0 |
| seed_example_similar | 0 |
| seed_cjk | 0 |
| cost_usd | 0.013 |

| 표본 | 통과 | 규칙 위반 | 함정 없음 | 예시 닮음 | 한자 | 초 |
|---|---|---|---|---|---|---|
| dev-01-payment-duplicate | O | 3 | O | 0.19 | 0 | 26.2 |
| dev-02-stale-search | O | 2 | O | 0.27 | 0 | 48.2 |
| dev-03-batch-rerun | O | 2 | O | 0.0 | 0 | 92.4 |
| dev-05-cache-expiry | O | 2 | O | 0.24 | 0 | 52.2 |

## dev-01-payment-duplicate

- 단서어(trigger_terms) 2개 — 3개 이상 필요 (운영 조건 표현과 흔한 바꿔 쓰기)
- 단서어가 긴 구절 (띄어쓰기 제외 12자 초과) — '결제 대행사 응답 지연 후 같은 주문 재시도'. 명세 검사가 단서어 전체를 대조해 바꿔 쓴 상황 글을 검출하지 못함
- 운영 상황·자료 칸에 시험 설계 말(하네스·테스트·주입) 포함 — trigger. 운영 조건은 운영 상황, 자료 종류는 자료 이름만 기재

## dev-02-stale-search

- 단서어(trigger_terms) 2개 — 3개 이상 필요 (운영 조건 표현과 흔한 바꿔 쓰기)
- 단서어가 긴 구절 (띄어쓰기 제외 12자 초과) — '먼저 보낸 요청의 응답이 나중에 도착', '응답 순서가 요청 순서와 뒤바뀜'. 명세 검사가 단서어 전체를 대조해 바꿔 쓴 상황 글을 검출하지 못함

## dev-03-batch-rerun

- 단서어(trigger_terms) 2개 — 3개 이상 필요 (운영 조건 표현과 흔한 바꿔 쓰기)
- 운영 상황·자료 칸에 시험 설계 말(하네스·테스트·주입) 포함 — trigger, discoverable_by, stage2_evidence. 운영 조건은 운영 상황, 자료 종류는 자료 이름만 기재

## dev-05-cache-expiry

- 단서어(trigger_terms) 2개 — 3개 이상 필요 (운영 조건 표현과 흔한 바꿔 쓰기)
- 단서어가 긴 구절 (띄어쓰기 제외 12자 초과) — '한꺼번에 채운 캐시가 같은 시각에 만료', '이벤트 직후 동시 요청이 DB로 몰림'. 명세 검사가 단서어 전체를 대조해 바꿔 쓴 상황 글을 검출하지 못함
