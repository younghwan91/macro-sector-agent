# src/msa/sector.py

모든 계층의 판정을 **순서 있는 관문 체인** 여섯 개(① 잊혀졌나 L1 → ② 함정이 아닌가 L3 → ③ 근거를 믿을 수 있나 실사+대장 → ④ 수요/공급이 벌어지나 L3.5 → ⑤ 거시 역풍이 아닌가 P2 레짐 → ⑥ 지금 자리인가 트리아지 I-A)로 꿰어 "오늘 어느 섹터인가" 를 낸다. 가중 합산을 하지 않는다.
`pipeline/daily.py` 가 다이제스트 dict 로 `evaluate` 를 부르고 `headline`·`render_md`·`verdict_md` 로 리포트의 "투자 판단" 절과 관문 표를 만든다. 새 임계를 만들지 않고 다른 모듈의 선언값(`POOL_MIN`·`REGIME_TILT`·`PARTITION_IA`·`BALANCE_VERDICTS`)을 import 한다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `BALANCE_PASS` | `"tightening"` | 상수 | 임포트 시 `assert ∈ BALANCE_VERDICTS` | `declared_constants` |
| `WHAT_CHANGES_MAX` | `4` | 표시 상한 | — | `what_would_change` |
| `Gate`·`GATES` | frozen dataclass(`key, title, question`) × 6 | 관문 정의(순서가 규칙) | — | 같은 파일, 테스트 |
| `Result` | frozen dataclass(`key, passed, why`) | 관문 하나의 결과 | — | `pipeline/daily.py` |
| `Row` | frozen dataclass(`theme, gates`) + `gate()`·`cleared`·`blocked_at`·`depth` | 테마 하나의 체인 | `gate()` 는 `KeyError` | `pipeline/daily.py` |
| `evaluate` | `(digest) -> list[Row]` | depth 내림차순·테마명 정렬 | 형 오류(`float(pool)` 등) | `pipeline/daily.py`, 테스트 |
| `cleared` | `(rows) -> list[Row]` | 전부 통과한 것 | — | `pipeline/daily.py` |
| `headline` | `(rows) -> str` | 한 줄 결론 | — | `pipeline/daily.py` |
| `render_md` | `(rows, *, limit=8) -> list[str]` | 체인 표(막힌 뒤는 ◻) + 상위 3 테마 사유 | — | `pipeline/daily.py` |
| `declared_constants` | `() -> dict` | 산출물에 싣는 선언값 | — | `pipeline/daily.py` |
| `Action` | frozen dataclass(`theme, command, why`) | 다음 행동 | — | 같은 파일 |
| `next_actions` | `(rows) -> list[Action]` | 실행 가능한 명령만, 중복 제거 | — | `verdict_md`, 테스트 |
| `what_would_change` | `(rows) -> dict[str, list[str]]` | 테마 → 수급 조사의 무효화 조건·격차 해소 경로(앞 40자 중복 제거, 최대 4개) | 삼킨다 | `verdict_md`, 테스트 |
| `verdict_md` | `(rows, *, limit=3) -> list[str]` | "투자 판단" 절 | — | `pipeline/daily.py` |
| `searchable_classes` | `(regime_doc) -> set[str]` | 관문 ⑤ 를 통과할 수 있는 cycle_class | — | **src 에 호출자 없음** — `tests/test_sector_gates.py` 만 |

## 데이터 흐름

- 입력: 다이제스트 dict 의 `themes[]`(`theme`, `pool`), `judged[]`(`trusted`, `portfolio_eligible`, `gate_rule`, `cycle_confidence`), `evidence_audit{theme: {checked, counts, unverified_axes, unresolved_ids}}`, `triage.rows[]`(`theme`, `partition`, `ticker`), `regime.tilts{theme: float}`, `balance{verdicts{theme: str}, surveyed[]}`, `scan_all{theme: {...}}`. 파일: `state/evidence_resolutions/<theme>.yaml`(`ops.resolutions.effective`), `state/balance/<theme>.balance.yaml`(`l35.balance.read`).
- 변환:
  1. 다이제스트의 상위 K 테마에 수급 조사를 한 테마(`balance.surveyed`)를 더한다(2026-08-29 `silver_miners` 사건 — 조사는 보이는데 관문에 없던 문제).
  2. 테마마다 대장을 읽어 `(refuted 건수, 기록된 evidence_id 집합)`.
  3. 여섯 관문을 **전부** 평가한다(막힌 뒤에도). `depth` 는 첫 실패의 위치다.
  4. 정렬: `-depth`, 테마명.
  5. 렌더링: 표는 막힌 자리까지만 ✅/❌, 그 뒤는 ◻(미도달). `verdict_md` 는 통과 테마가 있으면 그 근거, 없으면 ②를 넘은 테마만 길게(막힌 이유 먼저 → 도달 통과 → 미도달), 나머지는 "확신도 미달 / 판정 자체가 없음 / 아직 판별 안 받음 / 지면상 생략" 으로 나눈다. 재진입 트리거와 "오늘 할 일" 을 붙인다.
- 출력: `Row` 목록과 마크다운 줄 목록. 파일을 쓰지 않는다.

## 불변식·규칙

- `CLAUDE.md` §1: "새 상수를 만들지 않는다" — 관문 임계는 전부 import. 가중 합산 금지(`docs/15` 가 죽인 종합 점수의 재발 방지).
- `CLAUDE.md` §7·§8: `verdict_md` 끝 문단이 "기대수익을 말하지 않는다 · 집행은 사람" 을 매번 싣는다.
- `CLAUDE.md` §2: 실사 없음·0건은 "통과가 아니라 미확인", 수급 조사 없음은 "중립이 아니라 안 했다", 판정 부재(적용 불가 축)와 확신도 미달을 구분한다. 한 테마의 대장 오류가 다른 테마의 반박 건수를 0 으로 리셋하지 않는다(테마별 `try`).
- `next_actions` 는 실행 가능한 것만 — 기다리는 것(①·⑤·⑥)은 할 일 목록에 넣지 않는다.

## 심층 리뷰

- **위험 (VERIFIED)** — 대장의 `unresolvable` 기록이 관문 ③ 을 **통과시킨다.** `_refuted_counts` 는 `{e.evidence_id for e in entries}` 로 판정과 무관하게 모든 기록 id 를 "처리됨" 으로 모으고, `_evidence` 는 `still_open = {int(x) for x in raw_ids} - resolved_ids` 가 비면 통과시킨다. 그런데 `src/msa/ops/resolutions.py` 머리말과 `src/msa/triage.py::theme_trust` 독스트링은 `unresolvable` 이 "**아무 영향 없음** — 사람이 시간을 썼다는 사실이 증거를 검증하지는 않는다" 고 말한다. 트리아지 J 에는 영향이 없지만 관문 체인에서는 "열어 봤으나 판단 못 함(페이월)" 이 "확인됨" 과 같은 효과를 낸다. 테스트 `test_evidence_gate_passes_when_ledger_covers_every_unresolved_id` 가 `unresolvable` 을 포함한 경우의 통과를 고정하고 있어 의도로 보이지만, 그렇다면 대장 문서의 "아무 영향 없음" 이 틀렸다. 둘 중 하나를 맞춰야 한다.
- **위험 (VERIFIED)** — 대장을 읽지 못한 테마는 반박 0건으로 처리되고, 통과 사유에도 그 사실이 안 남는다. `_refuted_counts` 의 `except Exception` 은 경고 로그만 남기고 `out[t] = (0, set())` 를 넣는다. 그 테마의 실사가 `unresolved_ids` 없이 깨끗하면 관문 ③ 은 `"근거 {verified}/{checked} 확인 · 반박 0건"` 으로 **통과**한다 — 손으로 고치다 깨진 대장 파일 안에 사람이 낸 `refuted` 가 있어도 그렇다. 2026-09 리뷰가 "다른 테마로 번지지 않게" 는 고쳤지만, 그 테마 자신의 반박이 사라지는 문제는 남았다(테스트 `test_one_themes_broken_ledger_does_not_blank_another_themes_refuted_count` 는 깨진 테마 쪽 결과를 확인하지 않는다). 읽기 실패 테마는 ③ 을 "대장을 읽지 못했다 — 미확인" 으로 막는 편이 §2 에 맞다.
- **위험 (VERIFIED)** — `what_would_change` 는 `except Exception: return {}`·`except Exception: continue` 로 모든 오류를 **로그 없이** 삼킨다. `_refuted_counts` 는 같은 상황에서 경고를 남기는데 여기는 아무 흔적이 없다. 수급 조사 파일이 깨지면 "재진입 트리거" 절이 조용히 사라진다.
- **개선 (VERIFIED)** — `searchable_classes` 는 src 에서 아무도 부르지 않는다(테스트만). 독스트링은 "탐색 공간을 손으로 세지 않게" 라는 사람의 작업을 위한 함수라고 말하지만 CLI·리포트 어디에도 노출돼 있지 않아, 그 목적(사람이 손으로 세다 9개 테마를 놓친 사건)을 실제로 막지 못한다. 또 "`_macro` 와 같은 규칙" 이라는 독스트링과 달리 레짐 판정이 없는 칸을 빼는데(`_macro` 는 계수 없음을 통과시킨다), 이 차이는 주석에 이유가 적혀 있다.
- **개선 (VERIFIED)** — `next_actions`·`_action_for` 는 관문 사유 **문자열**로 분기한다(`"판별을 받은 적이 없다" in why`, `"반박" in why`, `"미처리 근거" in why`). 사유 문구를 다듬으면 할 일이 조용히 사라진다. `msa.basis` 가 "문자열 역할이 아니라 태그로 판별한다" 고 같은 교훈을 적은 것과 대조된다. `Result` 에 기계용 `code` 필드를 두면 해결된다. `verdict_md` 의 `"답한 축이 없다" in ...why` 분류도 같다.
- **개선 (VERIFIED)** — `_forgotten` 은 `pool` 이 NaN 이면 `float(pool) >= POOL_MIN` 이 False 라 "pool nan < 0.5" 로 막는다. 결과(불통과)는 안전하지만 사유가 "자격을 계산하지 못했다" 가 아니라 "자격 미달" 처럼 읽힌다. `None` 과 같은 분기로 보내야 한다.
- **좋은 점** — 체인 표에서 막힌 자리 뒤를 ◻ 로 찍어 "③에서 막혔는데 ⑥ 통과" 같은 모순된 읽기를 막은 처리(2026-08-31), `verdict_md` 가 ②를 실제로 넘은 테마를 "확신도 미달" 분류에 넣지 않게 고친 처리(2026-09 리뷰, `limit` 값에 따라 분류가 바뀌던 재현성 결함)가 기록과 함께 있다.
- **좋은 점** — 관문을 전부 평가하되 정렬·표기는 첫 실패 위치로 하는 구조가 "무엇을 더 풀어야 하나" 와 "어디서 막혔나" 를 함께 보여 준다.

## 테스트

- `tests/test_sector_gates.py`(62개) — 관문별 통과·실패 사유, 실사 0건·없음, 대장의 반박·미처리 id·테마별 격리, 수급·거시·구획, 모든 테마에 모든 관문 평가, 정렬·표·`verdict_md` 분류, `next_actions`, `what_would_change`, `searchable_classes`.
- 공백: 깨진 대장을 가진 **그 테마**의 관문 ③ 결과, `unresolvable` 만으로 통과하는 것이 의도인지를 문서와 대조하는 테스트, `pool` 이 NaN 인 경우가 없다.
