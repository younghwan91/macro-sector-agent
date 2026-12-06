# src/msa/errors.py

계층 공통 예외의 뿌리 네 개(`RefusedInput`·`Rejected`·`Immutable`·`ProviderError`)와 그 공통 부모 `MsaError` 를 정의한다.
각 뿌리는 CLI 종료 코드(`exit_code`)를 들고 있고, `src/msa/cli.py` 의 `cli_guard` 가 `MsaError` 하나만 잡아 그 코드로 종료한다.
파이프라인 어느 계층에도 속하지 않는 바닥 모듈이며 다른 `msa` 모듈을 임포트하지 않는다.

## 공개 인터페이스

| 이름 | 꼴 | exit_code | 주요 하위 클래스 / 사용처 |
|---|---|---|---|
| `MsaError(Exception)` | 클래스 변수 `exit_code: int = 1` | 1 | `cli.py`(`cli_guard`), `config.py`(`MissingApiKey`), `data/fred.py`(`FredError`), `data/store.py`(`StoreError`), `ops/journal.py` |
| `RefusedInput(MsaError)` | — | 1 | `themes.ThemeSpecError`, `l3/contracts.InputsError`, `data/store.BacktestStoreRefused`, `data/edgar.SecUserAgentMissing`, `l5/*`, `ops/*`, `pipeline/assemble.py` |
| `Rejected(MsaError)` | — | 2 | `l3/schema.ThesisRejected`, `l2/regime.py`, `l4/analyst.py`, `l35/balance.py`, `ops/thesis.py` |
| `Immutable(MsaError)` | — | 1 | `ops/journal.py`, `ops/state_files.py` |
| `ProviderError(MsaError)` | — | 3 | `l3/providers.ProviderError`, `l3/claude_code.py`, `data/edgar.EdgarError`, `pipeline/run.py` |

함수는 없다. 아무것도 던지지 않는다.

## 데이터 흐름

입력·출력이 없는 선언 모듈이다. 흐름은 "계층 코드가 하위 클래스를 던짐 → `cli_guard` 가 `str(e)` 를 stderr 로 찍고 `typer.Exit(code=e.exit_code)`" 하나뿐이다.

## 불변식·규칙

- `CLAUDE.md` §2(입력 거부 — `RefusedInput` 독스트링), §3·§5(산출물 기각 — `Rejected`), §6(append-only — `Immutable`)을 예외 이름으로 표현한다.
- 모듈 독스트링이 "종료 코드는 기존 `msa research` 의 1/2/3 규약(`docs/05`)을 그대로 옮긴 것이다 — 바꾸지 않는다" 고 못박는다.
- 하위 클래스는 기존 부모(`ValueError`·`RuntimeError`)를 유지한 채 이 뿌리를 앞에 하나 더 상속한다(다중 상속). `except ValueError` 로 잡던 호출자는 그대로 동작한다.

## 심층 리뷰

이 파일 자체는 사소하다(44줄, 로직 없음). 관찰은 이 규약이 CLI 에서 어떻게 지켜지는지에 관한 것이다.

- **위험 (VERIFIED)** — 종료 코드 2 의 뜻이 둘로 갈린다. `Rejected.exit_code = 2` 는 "산출물 기각·저장 안 함" 인데, `src/msa/cli.py` 는 `RunError`(이것은 `MsaError` 가 아니라 `ValueError`, `pipeline/run.py:116`)를 `typer.BadParameter` 로 바꾸고 click 은 이를 종료 코드 2 로 낸다. `msa check` 도 `if report.problems: raise typer.Exit(code=2)` 로 2 를 쓴다. 독스트링 표가 말하는 "1/2/3 은 예외 뿌리가 정한다" 가 CLI 전체에서는 성립하지 않는다. cron 이 종료 코드로 분기한다면 "스키마 거부" 와 "인자 오류"·"점검 문제" 를 구분할 수 없다.
- **개선 (VERIFIED)** — `Immutable.exit_code` 가 `RefusedInput` 과 같은 1 이다. 독스트링 표에도 그렇게 적혀 있어 의도된 것이지만, append-only 위반(§6)은 입력 오류보다 심각한 사건이라 별도 코드가 있으면 훅·cron 이 구분할 수 있다. 바꾸면 "바꾸지 않는다" 는 규약과 충돌하므로 설계 결정 사항이다.
- **좋은 점** — 다중 상속으로 기존 `except ValueError` 호출자를 깨지 않고 뿌리를 덧붙인 방식이 이행 비용을 0 으로 만든다. `test_foundation.py::test_error_roots_and_exit_codes` 가 코드 값을 고정한다.

## 테스트

- `tests/test_foundation.py::test_error_roots_and_exit_codes` — 뿌리별 `exit_code` 와 상속 관계.
- 공백: CLI 종료 코드가 예외 뿌리와 실제로 일치하는지(위의 `BadParameter`·`check` 경로 포함) 보는 종단 테스트가 없다.
