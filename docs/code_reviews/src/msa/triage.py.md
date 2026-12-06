# src/msa/triage.py

일간 다이제스트의 종목 줄에 **읽는 순서** 점수(triage)를 매긴다. 수익률 순서가 아니다. 구획(I-A·I-B·II·III)을 먼저 정하고, 같은 구획 안에서 `0.50·J(판정 신뢰도) + 0.30·C(재무 명료도) + 0.20·R(차트 준비도)` 로 정렬한다.
`pipeline/daily.py` 가 다이제스트 dict 를 넘겨 `score_digest` 로 부르고, 구획 상수는 `sector.py` 관문 ⑥ 이 읽는다. 설계 정본은 `docs/superpowers/specs/2026-08-29-hedge-fund-evolution-design.md` 다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `TRIAGE_WEIGHTS` | `{"J":0.50,"C":0.30,"R":0.20}` | 선언값 | 임포트 시 `assert` 합 1 | `declared_constants`, 테스트 |
| `EVIDENCE_CAP`·`EVIDENCE_CAP_REFUTED` | `0.50`·`0.25` | J 상한 | — | `basis.py`(등록), 같은 파일 |
| `UNJUDGED_PENALTY`·`RED_FLAG_PENALTY`·`RED_FLAG_MAX`·`PARTIAL_PENALTY` | `0.50`·`0.15`·`2`·`0.10` | C 감점 | — | `basis.py`(등록), 같은 파일 |
| `R_WEIGHTS` | `{"drawdown":0.7,"base":0.3}` | R 내부 배분 | `assert` 합 1 | 같은 파일 |
| `PARTITION_IA`·`PARTITION_IB`·`PARTITION_II`·`PARTITION_III`·`PARTITION_ORDER` | 문자열 | 구획 | — | `sector.py`, `pipeline/daily.py` |
| `judgment_state` | `(judged) -> float` | 1.00/0.50/0.30 | — | `theme_trust` |
| `evidence_quality` | `(audit) -> float` | `verified / checked` | `KeyError`, `ZeroDivisionError` | **src 에 호출자 없음** — `tests/test_triage.py` 만 |
| `theme_trust` | `(judged, audit, *, resolutions=None) -> float \| None` | J 테마 성분(판별 없음 0.0, 실사 없음·셀 수 없음 None) | — | `score_digest`, 테스트 |
| `clarity` | `(pick) -> float` | C 축 `[0.10, 1.0]` | — | `score_digest` |
| `partition` | `(judged, pick) -> str` | 구획 | — | `score_digest` |
| `readiness` | `(pick, peer_drawdowns, tilt=1.0) -> float` | R 축 | — | `score_digest` |
| `TriageRow` | frozen dataclass(`ticker, theme, partition, triage, j, c, r, note`) | — | — | `pipeline/daily.py` |
| `blend_ticker_trust` | `(theme_trust_value, ticker_trust) -> float` | 노트 없으면 테마 값, 있으면 반반 | — | `score_digest` |
| `score_digest` | `(digest, resolutions=None) -> list[TriageRow]` | 구획 → triage 내림차순 → ticker 정렬 | — | `pipeline/daily.py`, 테스트 |
| `CLAIM_NOTE` | str | 리포트 고정 문장 | — | `pipeline/daily.py` |
| `declared_constants` | `() -> dict` | 산출물에 싣는 선언값 | — | `pipeline/daily.py` |

## 데이터 흐름

- 입력: 다이제스트 모양 dict — `themes[].picks[]`(종목 행: `ticker`, `from_52w_high`(음수 비율), `stage2`, `above_50d`, `survival_unjudged`(사유 문자열 또는 `""`), `red_flags`(`;` 구분), `s_partial`, `composite_partial`), `judged[]`(`theme`, `trusted`, `portfolio_eligible`, `gate`), `evidence_audit{theme: {checked, counts, unverified_axes}}`, `regime_tilts{theme: float}`, `stock_notes{ticker: float}`. 그리고 테마별 증거 처리 대장 항목(`resolutions`, `verdict` 속성).
- 변환:
  1. 테마마다 `theme_trust` = `0.5·judgment_state + 0.5·min(verified + confirmed, checked)/checked`, 상한은 대장에 `refuted` 가 있으면 0.25, `unverified_axes` 가 있으면 0.50.
  2. 종목마다 구획: 판별 없음 → III, 편입 가능·신뢰 아님 → II, 낙폭 모름 → I-B, `from_52w_high ≤ PULLBACK_MARK(−0.15)` → I-A, 아니면 I-B.
  3. J_pick = `blend_ticker_trust(J_theme, 노트)` 후 테마 상한 재적용. C = `1 − 0.50·미판정 − 0.15·min(레드플래그, 2) − 0.10·부분입력`.
  4. 구획별 낙폭 백분위(`_percentile`, 자기 포함, 분모 `n−1`)로 R = `(0.7·백분위 + 0.3·(stage2+above_50d)/2) × tilt`.
  5. `triage = 0.5J + 0.3C + 0.2R`, J 가 None 이면 None(맨 뒤로 정렬, `note` 에 사유).
- 출력: `TriageRow` 목록. 파일을 쓰지 않는다(`pipeline/daily.py` 가 `triage.csv` 로 쓴다).
- 단위: `from_52w_high` 는 비율(−0.448 = −44.8%). 낙폭 백분위는 눈금이 없다.

## 불변식·규칙

- `CLAUDE.md` §7: `CLAIM_NOTE` "triage 는 읽는 순서다. 수익률 순서가 아니다" 를 매번 싣는다. `s_pct`·`t_pct`·`m_pct`·`composite`·`rank`·`rs_rating`·`from_52w_low`·`vcp_base` 는 점수 입력이 아니다(`declared_constants.excluded_inputs`, `clarity` 독스트링 — 넣으면 수익률 주장이 된다).
- `CLAUDE.md` §1: 가중치·감점은 선언값, 감점 여섯은 `msa.basis` 에 `NoBasis` 로 등록. 낙폭 기준선은 `ops.readme_block.PULLBACK_MARK` 를 import(복사 아님).
- `CLAUDE.md` §2: 결측을 0.5 로 채우지 않는다 — J 계산 불가는 None, 노트 없음은 `J = J_theme`, 낙폭 모름은 I-A 라고 말하지 않는다. 실사 단계가 안 돈 것과 그 테마의 실사가 없는 것을 `note` 로 구분한다.
- 구획이 점수보다 먼저다 — III 이 I 위로 올라오는 일은 가중치가 아니라 `partition` 으로 막힌다.
- P2 레짐 계수는 R 에만 곱한다(J·C·구획에 발언권 없음, `docs/25` §3.3).

## 심층 리뷰

- **개선 (VERIFIED)** — `evidence_quality` 는 src 에서 아무도 부르지 않는다. 실제 점수는 `theme_trust` 안에서 `confirmed` 를 더하고 `checked` 로 상한을 거는 **다른 식**으로 계산된다. 테스트(`test_theme_trust_rejects_zero_checked`)가 `evidence_quality(0, 0)` 의 `ZeroDivisionError` 를 고정하고 있어 이름(`theme_trust`)과 대상(`evidence_quality`)이 어긋난다. 같은 개념의 구현이 둘이면 한쪽만 고쳐지는 표류가 생긴다 — `theme_trust` 가 이것을 부르게 하거나 지우는 편이 낫다.
- **위험 (VERIFIED 경로, SUSPECTED 발생)** — `_drawdown` 은 `None` 만 결측으로 본다: `if raw is None: return None; return -float(raw)`. `from_52w_high` 가 NaN 이면 NaN 이 그대로 흐른다. 그러면 `partition` 의 `-dd <= PULLBACK_MARK` 가 False 라 I-B 가 되고(우연히 안전), `peers` 에 NaN 이 들어가 같은 구획 **다른 종목들**의 백분위 분모(`len(peers) − 1`)만 키우고 분자에는 안 잡혀 전원의 R 이 낮아진다. 현재 `pipeline/daily.py` 는 수치 열을 `_num()` 으로 NaN → None 변환해 넘기므로 일간 경로에서는 발생하지 않는 것으로 보인다. 다른 호출자(재생·테스트·향후 경로)를 위해 `_drawdown` 이 `math.isnan` 도 걸러야 한다.
- **개선 (VERIFIED)** — 상한 판정이 두 번 계산된다. `score_digest` 가 `theme_trust(...)` 를 부르고(내부에서 `_theme_evidence_cap`), 곧이어 `_theme_evidence_cap(arow, theme_resolutions)` 를 다시 부른다. 2026-09 리뷰의 "블렌드 뒤 상한 재적용" 을 위해서인데, `theme_trust` 가 `(value, cap)` 을 함께 돌려주면 한 번으로 줄고 두 호출이 다른 인자를 받을 여지도 없어진다.
- **개선 (VERIFIED)** — `judgment_state` 의 `not judged.get("trusted")` 는 키가 없을 때도 "신뢰 아님" 0.30 으로 떨어진다. 안전 방향이지만, 옛 다이제스트처럼 `trusted` 키 자체가 없는 경우와 명시적 `False` 를 구분하지 않는다.
- **개선 (VERIFIED)** — 정렬 키 `-(r.triage if r.triage is not None else -1.0)` 는 None 을 1.0 으로 만들어 구획 안 맨 뒤로 보낸다. triage 가 이론상 `[0, 1]` 이므로 동작은 맞지만, 범위를 벗어나는 값(예: 미래에 tilt > 1)이 생기면 None 과 섞인다. `(r.triage is None, -(r.triage or 0))` 처럼 명시하는 편이 견고하다.
- **좋은 점** — 구획을 점수보다 먼저 두어 "가중치를 잘못 골라도 III 이 I 위로 올라오지 않는다" 는 성질을 구조로 보장한다. 낙폭 백분위 모집단을 테마가 아니라 **구획**으로 잡은 이유(2026-08-29, −3.7% 가 −44.8% 를 이김)가 기록돼 있다.
- **좋은 점** — 머리말이 "새 수치 상수는 하나도 만들지 않았다" 는 초안 문장이 거짓이었다고 스스로 정정하고, 여섯 상수를 근거 레지스트리에 올렸다(§1 운영의 좋은 예).

## 테스트

- `tests/test_triage.py`(29개) — 가중치 합, `judgment_state` 우선순위, `evidence_quality` 분모, `theme_trust`(반반·상한·판별 없음·실사 없음·0건·오류 모양·노트 블렌드 뒤 상한), `clarity`(감점별·`;` 구분·하한 0.10·수익률 축 무시), `partition`(낙폭 기준·신뢰 아님·미판별·낙폭 모름), `readiness`(구획 백분위·기저·`vcp_base` 무시·단일 종목), 실사 미실행과 테마 결측의 `note` 구분.
- `tests/test_triage_golden.py`(7개) — 실측일 골든 순서.
- `tests/test_hedge_fund_invariants.py`·`tests/test_ops_resolutions.py`·`tests/test_l2_regime.py`·`tests/test_l4_analyst.py`·`tests/test_l35_balance.py`·`tests/test_l4_risk.py` — 불변식과 다른 계층과의 접점.
- 공백: `from_52w_high` 가 NaN 인 종목, 구획 안에 낙폭 모름 종목이 섞였을 때의 백분위, `tilt` 가 1 을 넘는 경우를 보는 테스트가 없다.
