# src/msa/ops/alerts.py

알림의 종류(`AlertKind` 8종), 문구 규약(`FORBIDDEN_WORDING` · `assert_wording_ok`), 종류별 템플릿(`format_alert`), 배달(`deliver` — `alerts.json` 기록 + 텔레그램)을 한 곳에 둔 운영 계층 모듈이다.
파이프라인에서는 맨 끝, 즉 `msa check`·`msa run weekly`·`msa run daily` 가 만든 측정값을 사람에게 내보내는 출구에 해당한다. 계산은 하지 않고 이미 계산된 사실(facts)을 문장으로 바꾼다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `AlertKind` | `StrEnum` 8값 (`monthly_report` … `daily_digest`) | — | — | `ops/check.py`, `pipeline/daily.py`, tests |
| `SIX_KINDS` | `tuple[AlertKind, ...]` — docs/09 §3 의 6종 | — | — | `tests/test_ops_alerts.py` |
| `FORBIDDEN_WORDING` | 권유 정규식 16개 | — | — | 모듈 내부(`_FORBIDDEN`), tests |
| `FOOTER` | 고정 꼬리 문장 | — | — | `format_alert` |
| `WordingViolation` | `RefusedInput, ValueError` | — | — | tests (CLI 는 `MsaError` 로 종료코드 1) |
| `assert_wording_ok(text, *, passthrough=())` | 원문 조각을 빼고 정규식 검사 | `None` | `WordingViolation` | `format_alert`, `deliver`, tests |
| `Alert` | dataclass `(kind, date, theme, ticker, facts, text)` + `to_json()` | — | — | `ops/check.py`, `pipeline/daily.py` |
| `agent_prose(a)` | 검사 제외 원문 목록 (`DAILY_DIGEST` 의 thesis·invalidation, `INVALIDATION_FIRED` 의 observable·detail) | `list[str]` | — | `format_alert`, `deliver` |
| `format_alert(a)` | 종류별 템플릿 + `FOOTER` + 문구 검사 | `str` | `WordingViolation`, `ValueError`(enum 밖) | `ops/check.py`(`_alerts_for`), `pipeline/daily.py`(`build_digest_alert`), `deliver` |
| `SyncNotifier` | Protocol `send_many_sync(chat_id, texts) -> list[bool]` | — | — | `deliver`(주입), tests |
| `DeliveryResult` | frozen dataclass `(json_path, status, sent, failed)` | — | — | `cli.py`(`check`), `pipeline/run.py`(`run_cadence_check`), `pipeline/daily.py` |
| `deliver(alerts, out_dir, *, cfg=None, use_env=True, notifier=None, send=True)` | 파일 기록 → 검사 → (선택) 발신 | `DeliveryResult` | `WordingViolation`, `OSError` | `cli.py`, `pipeline/run.py`, `pipeline/daily.py` |

## 데이터 흐름

입력
- `Alert` 목록. `facts` 는 호출자가 만든 측정값 dict 다 (`check._alerts_for`, `daily.build_digest_alert`).
- 환경변수 `MSA_TELEGRAM_TOKEN` · `MSA_TELEGRAM_CHAT_ID` — `use_env=True` 이고 `cfg` 가 없을 때만 `vendor.telegram.telegram_config()` 로 읽는다. 둘 중 하나라도 비면 `None`.
- 네트워크: `TelegramNotifier.send_many_sync` → `https://api.telegram.org/bot<token>/sendMessage` (`parse_mode: HTML`). 한 이벤트 루프·한 클라이언트로 차례 발신한다.

변환 (`deliver`)
1. `out_dir.mkdir(parents=True, exist_ok=True)`.
2. `text` 가 빈 알림은 `format_alert` 로 채운다. **이 단계에서 이미 문구 검사가 돈다** (`format_alert` 마지막 줄).
3. `alerts.json` 을 `write_text` 로 통째로 쓴다 (`indent=1`, `ensure_ascii=False`).
4. 모든 알림에 `assert_wording_ok(a.text, passthrough=agent_prose(a))` 를 다시 돌린다.
5. 알림 0건이면 `NOTHING_TO_SEND`, `send=False` 면 `SUPPRESSED`, 설정이 없으면 `NOT_CONFIGURED`.
6. 발신: `_esc` 로 `& < >` 만 HTML 이스케이프한 뒤 보낸다. 건별 결과로 `SENT`/`PARTIAL`/`FAILED`.

출력
- `<out_dir>/alerts.json` — `state/checks/<asof>/alerts.json`(점검) 또는 `state/daily/<asof>/alerts.json`(다이제스트).
- 텔레그램 메시지 (조건부).

원자성·멱등성
- `alerts.json` 은 임시 파일 + rename 이 아닌 직접 `write_text` 라서 쓰다 죽으면 잘린 JSON 이 남을 수 있다. 같은 날 다시 돌리면 덮어쓰므로 파일은 멱등이지만, **텔레그램 발신은 멱등이 아니다**: 같은 `asof` 로 재실행하면 같은 알림이 다시 나간다. 발신 이력(예: 해시 장부)은 없다.

## 불변식·규칙

- §8(투자 조언 아님): 모든 템플릿 끝에 `FOOTER` 가 붙고, `FORBIDDEN_WORDING` 이 권유 동사의 기계적 하한이다.
- §7(성과 광고 금지): 템플릿에 수익률·승률 칸이 없다. `pct(move_from_entry)` 같은 가격 이동은 측정값이다.
- §2(조용한 절단 금지): `DAILY_DIGEST` 템플릿이 `omitted`·`themes_omitted`·`n_eligible > len(picks)`·`demoted` 를 본문에 센다. `agent_prose` 는 원문을 지우지 않고 검사에서만 뺀다.
- 텔레그램은 env 두 개가 **둘 다** 있고 `send=True` 일 때만 나간다 (`deliver` 의 `if not send` → `if cfg is None` 순서). 끈 경우와 설정이 없는 경우를 `SUPPRESSED` / `NOT_CONFIGURED` 로 구별한다.

## 심층 리뷰

1. **버그 의심 · VERIFIED** — `deliver`: 주석은 "파일을 먼저 쓴다 … 문구 검사가 걸리면 … `alerts.json` 자체가 안 남아" 라며 순서를 바로잡았다고 적지만, 그 앞 루프가 `a.text = format_alert(a)` 를 부르고 `format_alert` 는 마지막 줄에서 `assert_wording_ok(text, passthrough=agent_prose(a))` 를 이미 실행한다. 따라서 `text` 가 비어 들어온 알림은 문구 위반 시 **파일을 쓰기 전에** 예외가 난다. 보장이 성립하는 것은 `text` 를 미리 채운 경우뿐이고, `tests/test_ops_alerts.py::test_alerts_json_is_written_even_when_wording_check_fires` 도 `bad.text = ...` 로 미리 채워서 이 경로를 확인하지 않는다. 실제 호출자(`check._alerts_for`, `daily.build_digest_alert`)는 둘 다 `deliver` 전에 `format_alert` 를 부르므로, 위반은 `deliver` 에 닿기 전 호출자 쪽에서 터진다.
2. **위험 · VERIFIED** — `agent_prose` 가 원문으로 인정하는 것은 `DAILY_DIGEST` 와 `INVALIDATION_FIRED` 두 종류뿐이다. `TP_MET` 의 `condition` 은 `positions.yaml` 에 사람이 쓴 문구(`TpLevel.condition`)인데 검사 대상이다: `elif a.kind is AlertKind.TP_MET: … f"조건: {f.get('condition')}…"`. 사람이 TP 조건에 "권장" 같은 낱말을 쓰면 `check._alerts_for` 안의 `format_alert` 가 예외를 던지고, `run_check` 전체가 중단된다. `MONTHLY_SUMMARY` 의 `top5`·`plan_changes` 도 같다.
3. **위험 · SUSPECTED** — `r"\bbuy\b"`, `r"\bsell\b"` 은 `re.I` 로 대소문자를 무시한다. 티커·테마명·`red_flags` 문자열에 독립 낱말 `SELL`/`BUY` 가 들어오면 다이제스트 전체가 막힌다. 오늘 유니버스에서 걸리는 예는 확인하지 못했다.
4. **위험 · VERIFIED** — 재실행 시 중복 발신. `deliver` 는 발신 이력을 보지 않는다. 같은 `asof` 로 `msa run daily --send` 를 두 번 돌리면 다이제스트와 점검 알림이 두 번 나간다.
5. **개선 · VERIFIED** — `format_alert` 의 `DAILY_DIGEST` 분기가 바깥 변수 `who` 를 `who = ", ".join(... for d in dem)` 로 다시 쓴다. `head` 를 이미 만든 뒤라 결과는 같지만, 다음 수정에서 `head` 를 아래로 옮기면 깨진다.
6. **개선 · SUSPECTED** — 텔레그램 한도 4096자는 `daily.TELEGRAM_MAX_CHARS=4000` 이 `_esc` **이전** 길이로 맞춘다. Telegram 은 엔티티 파싱 뒤 길이를 세므로 `&amp;` 확장은 대개 문제가 없지만, 본문이 4000자를 넘은 채 반환되는 경우(아래 `daily.py` 리뷰 참조)는 발신이 `FAILED` 로 끝난다.
7. **좋은 점 · VERIFIED** — `send=False` 를 `cfg` 조회보다 먼저 판정해서, 끈 실행에서는 토큰을 읽지도 않는다. `SUPPRESSED`·`NOT_CONFIGURED`·`NOTHING_TO_SEND` 를 구별하는 것도 §2 에 맞다.
8. **좋은 점 · VERIFIED** — `TIME_STOP_WARNING` 은 `days_left` 부호로 "N일 전"과 "N일 경과"를 나눈다. `check.py` 가 당일(`days_left == 0`)을 경과로 분류하는 것과 맞물려 "0일 경과"가 된다.

## 테스트

- `tests/test_ops_alerts.py` — 8종 템플릿 문구 검사, 사다리 문구 형식, 금지어, `deliver` 의 suppressed/not_configured/sent, 시간 스탑 경과 문구, 원문 통과.
- 간접: `tests/test_ops_check.py`, `tests/test_pipeline_daily.py`(`test_digest_alert_passes_wording_rule_and_caps_length`, `test_daily_without_send_delivers_nothing_at_all`).
- 빈 곳: (1) `text` 를 비운 알림이 문구 위반일 때 `alerts.json` 이 남는지 검사하는 테스트가 없다(위 1번). (2) `TP_MET` 의 사람 문구가 금지어를 포함할 때 점검 전체가 죽는 경로가 없다. (3) `PARTIAL`/`FAILED` 상태 테스트가 없다.
