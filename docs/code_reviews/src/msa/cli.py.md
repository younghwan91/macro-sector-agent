# src/msa/cli.py

`msa` 명령줄의 전부다(typer). 하위 앱 `data`·`journal`·`ops`·`backtest`·`run` 과 최상위 명령 `version`·`demo`·`doctor`·`scan`·`balance`·`stock-notes`·`regime`·`research`·`picks`·`portfolio`·`portfolio-inputs`·`check` 를 등록하고, 각 명령은 해당 계층 모듈을 지연 임포트해 호출한 뒤 결과를 찍는다.
`pyproject.toml` 의 `[project.scripts] msa = "msa.cli:main"` 이 진입점이다. 계층 로직은 거의 없고 인자 해석·출력·종료 코드 매핑이 이 파일의 책임이다.

## 공개 인터페이스

명령 함수는 typer 가 부르므로 호출자는 "CLI(사용자·cron·`ops/scheduler.py` 가 만드는 crontab)" 다. 아래 표의 호출자 열은 그 밖의 Python 호출자를 적는다.

| 이름 | 꼴 | 하는 일 / 반환 | 던지는 것·종료 코드 | 그 밖의 호출자 |
|---|---|---|---|---|
| `app`·`data_app`·`journal_app`·`ops_app`·`backtest_app`·`run_app` | `typer.Typer` | 명령 트리 | — | `tests/test_cli.py`(CliRunner) |
| `main` | `() -> None` | `ensure_utf8_stdio()` 후 `app()` | — | 진입점 |
| `cli_guard` | `[**P, R](fn) -> fn` 데코레이터 | `MsaError` → stderr 메시지 + `typer.Exit(e.exit_code)` | 그 밖의 예외는 그대로(트레이스백) | 모든 명령 |
| `_setup_logging` | `(verbose: bool)` | 루트 로거를 한 번만 `basicConfig(INFO 또는 DEBUG)` | — | 전역 콜백 `_main`, 대부분 명령 |
| `STORE_LAG_WARN_DAYS` | `= doctor.STORE_LAG_WARN_DAYS` | 재노출 | — | `tests/test_config.py` |
| `OPT_VERBOSE` | `typer.Option(False, "--verbose", "-v")` | 공용 옵션 | — | 같은 파일 |
| `version` | `msa version` | 버전 문자열 | 0 | — |
| `demo` | `msa demo [--out]` | `demo.run` → 다이제스트 출력 | `res.exit_code` | — |
| `doctor` | `msa doctor` | `doctor.diagnose`·`render` | `rep.exit_code`(fail 이면 1) | — |
| `data_status` | `msa data status [--etf]` | 테이블 통계·지연·필수 종목·결측률·ETF·FRED 캐시·키 | `StoreError` → 1 | — |
| `data_audit` | `msa data audit [--start --end]` | 보통주 필터·폐지 포함·중복 소속 감사 | 실패 시 1 | — |
| `data_fred_lag` | `msa data fred-lag [--vintage]` | `FredClient.measure_all` | `FredError`·`MissingApiKey` → 1 | — |
| `data_fred_fetch` | `msa data fred-fetch [--force]` | 시리즈별 `fetch_fred_to_cache` | 실패 하나라도 있으면 1 | — |
| `scan` | `msa scan [--asof --top --force --no-write --no-fetch --no-vcp]` | `l1.scan.run_scan` → 스코어보드 | 계층 예외 | — |
| `backtest_l1`·`backtest_l1_structures`·`backtest_l4`·`backtest_l4_structures` | `msa backtest …` | 각 계층 `run_*`·`render_*` | 계층 예외 | — |
| `balance` | `msa balance [THEMES] [--asof -n --unit --provider --dry-run --no-write --fixtures --show]` | L3.5 수급 조사, 회전 선정 | 편입 가능 테마 없음 2, 실패 있으면 1 | — |
| `stock_notes` | `msa stock-notes [--asof --top-n --provider --dry-run --no-write --refresh --fixtures --show]` | P3 종목 노트, 후보는 다이제스트 I-A 상위 N | 다이제스트 없음 2, 실패 있으면 1 | — |
| `regime` | `msa regime [--week --asof --provider --dry-run --no-write --fixtures --show]` | P2 주간 레짐 | `Rejected` → 2 | — |
| `research` | `msa research THEME [...]` | L3 라운드 → thesis | 입력 오류 1, 스키마 거부 2, 제공자 오류 3 | — |
| `picks` | `msa picks THEME [...]` | L4 명단 | 계층 예외 | — |
| `portfolio` | `msa portfolio --inputs DIR [...]` | L5 계획서 | `--emit-positions`+`--no-write` 는 `BadParameter`(2) | — |
| `portfolio_inputs` | `msa portfolio-inputs --themes … [...]` | L5 입력 묶음 | 계층 예외 | — |
| `run_monthly_cmd`·`run_weekly_cmd`·`run_daily_cmd`·`run_quarterly_cmd` | `msa run …` | 케이던스 오케스트레이터 | `RunError` → `BadParameter`(2), `res.exit_code` | — |
| `check` | `msa check [--asof --daily --weekly --no-write --no-send --positions]` | 보유 포지션 점검·알림 배달 | `report.problems` 있으면 2 | — |
| `journal_template`·`journal_new`·`journal_verify`·`journal_install_hook`·`journal_diff` | `msa journal …` | 저널 항목·검증·훅·diff | 위반 1 | — |
| `ops_audit_evidence`·`ops_schedule`·`ops_why`·`ops_due`·`ops_calibration`·`ops_rejections_update`·`ops_ingest_theses`·`ops_reproduce` | `msa ops …` | 운영 명령 | 명령별 1 | — |

## 데이터 흐름

- 입력: 명령줄 인자, 환경변수(`paths()` 경유의 `MSA_*`, `FRED_API_KEY`, `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN` 존재 여부, 간접적으로 `MSA_TELEGRAM_*`), DuckDB 스토어(`Store` 로 직접 여는 명령: `data status`·`data audit`·`check`), `state/` 아래 산출물(`daily/<date>/digest.json`, `theses/<date>/`, `balance/`, `stock_notes/`, `regime/`, `evidence_resolutions/`), `journal/`.
- 변환: 대부분 명령이 `asof` 문자열을 계층 함수로 그대로 넘긴다(`asof or None`). 일부는 직접 파싱한다 — `balance`·`regime` 은 `date.fromisoformat`, `check`·`ops_due`·`portfolio_inputs`·`ops_rejections_update` 는 `asof_or_today`, `ops_ingest_theses` 는 `parse_date(tdir.name)`.
- 출력: stdout 의 표·리포트, stderr 의 오류. 직접 쓰는 파일은 `balance` 의 `<theme>.report.md`, `ops audit-evidence` 의 `state/audits/<asof>/<theme>.audit.json`, `ops calibration` 의 `state/calibration/<date>.txt/.json`, `ops rejections-update` 의 `state/rejections.yaml`·`rejections-summary.md`. 나머지 산출물은 계층 함수가 쓴다.
- 로그: `_setup_logging` 이 루트 로거를 INFO(또는 `-v` 면 DEBUG)로 설정하므로 서드파티 라이브러리의 INFO 로그도 stderr 로 나온다(아래 리뷰 참조).

## 불변식·규칙

- 종료 코드 규약(`msa.errors`): `cli_guard` 가 `MsaError.exit_code` 로 종료한다. 트레이스백은 버그에만 남긴다.
- `CLAUDE.md` §2: 머리말 — 스텁은 `NotImplementedError` 를 던지게 한다(있는 척하지 않는다). `data_fred_fetch` 는 실패 시리즈 이름을 전부 찍고 1 로 끝난다. `_echo_required_tickers` 는 최신도만 보면 놓치는 SPY 0행 사고(2026-08-25)를 따로 본다. `stock_notes`·`balance` 는 "나머지는 저장했다" 를 무조건 쓰지 않는다.
- `CLAUDE.md` §3·§5: `research` 가 `ThesisRejected` 를 받아 "저장하지 않는다" 와 오류 목록을 찍고 2 로 끝난다. `regime` 은 저장 전에 `_regime.validate`.
- `CLAUDE.md` §4: `stock_notes` 후보는 다이제스트 I-A 상위 N(코드가 정함), `balance` 회전 선정도 코드가 한다.
- `CLAUDE.md` §6: `journal new` 는 기존 파일을 덮어쓰지 않고(`write_record`), `journal verify` 가 append-only 위반을 1 로 끝낸다.
- `CLAUDE.md` §1: `backtest` 명령 도움말이 "결과로 가중치를 바꾸지 않는다" 를 반복한다. `ops why` 가 근거 레지스트리를 보여 준다.
- `CLAUDE.md` §8: `portfolio --emit-positions` 는 `state/positions.yaml` 을 건드리지 않고 제안 파일만 쓴다. `check` 는 주문을 내지 않는다.

## 심층 리뷰

- **버그 의심 (VERIFIED — 보안)** — 비밀값이 로그로 샌다. `_setup_logging` 은 `logging.basicConfig(level=logging.INFO, …)` 로 **루트** 로거를 INFO 로 연다. 저장소가 고정한 httpx 0.28.1 은 요청마다 `logger.info('HTTP Request: %s %s "%s %d %s"', request.method, request.url, …)` 를 남기고(`.venv/.../httpx/_client.py:1025`, `:1740`), 이 로거는 루트로 전파된다. 그런데 `src/msa/data/fred.py::FredClient._get` 은 `api_key` 를 **쿼리 문자열**에 싣고(`params.update(api_key=self.api_key, …)`), `src/msa/vendor/telegram.py:92` 는 봇 토큰을 **URL 경로**(`https://api.telegram.org/bot{self.bot_token}/sendMessage`)에 싣는다. 따라서 `msa data fred-fetch`·`msa data fred-lag`·FRED 를 받는 `msa scan`, 그리고 텔레그램을 보내는 `msa check`·`msa run daily --send` 는 키·토큰이 박힌 URL 을 stderr 에 찍는다. cron 이 stderr 를 파일이나 메일로 모으면 비밀값이 평문으로 남는다. 코드 경로를 따라 확인했고 실행으로 확인하지는 않았다. `logging.getLogger("httpx").setLevel(logging.WARNING)` 한 줄이 근본 대책이고, 재발 방지로 "INFO 로그에 `api_key=`·`/bot` 이 안 나온다" 는 테스트를 둘 수 있다.
- **위험 (VERIFIED)** — 종료 코드 2 가 세 가지 뜻을 갖는다. `Rejected`(산출물 기각·저장 안 함, `msa.errors`)가 2 인데, `run monthly|weekly|daily` 는 `RunError`(`ValueError` 하위, `MsaError` 아님)를 `typer.BadParameter` 로 바꿔 click 의 사용법 오류 코드 2 를 내고, `check` 는 `if report.problems: raise typer.Exit(code=2)` 로, `balance`·`stock_notes` 는 "대상 없음" 에 2 를 쓴다. cron·스케줄러가 종료 코드로 분기한다면 구분할 수 없다.
- **위험 (VERIFIED)** — `journal_new` 는 입력 YAML 을 `yaml.safe_load(Path(from_).read_text(...))` 로 읽는다. `src/msa/io.py::load_yaml_mapping` 의 중복 키 거부를 거치지 않으므로, 같은 키가 두 번 적힌 항목 초안은 앞의 값이 조용히 사라진 채 **append-only 저널**(§6)에 기록된다. 고칠 수 없는 기록이므로 입력 단계 보호가 가장 필요한 자리다. `--from` 파일이 없으면 `FileNotFoundError` 트레이스백도 난다.
- **위험 (VERIFIED)** — `_echo_store_lag` 의 안내 문구가 낡았다. 스토어가 뒤처지면 `uv run opt-factor ingest … --provider sharadar --tables sf1,sep,daily …` 를 권하고 `_echo_required_tickers` 도 `--tables sfp` 적재를 권하는데, `CLAUDE.md` 에 따르면 Sharadar 구독은 2026-09-14 해지됐고 스토어는 2026-09-10 에서 멈춰 있다. 지금은 매 실행 경고가 뜨고 그 해결책이 동작하지 않는다. `doctor` 의 `warn` hint 도 이 출력으로 사람을 보낸다.
- **버그 의심 (VERIFIED 경로, SUSPECTED 빈도)** — `stock_notes --show` 의 `typer.echo(f"  {n['ticker']:8} {n.get('verdict'):10} {n.get('theme')}")` 는 노트에 `verdict` 가 없으면 `format(None, "10")` 이 `TypeError` 를 낸다(`None.__format__` 은 빈 서식만 받는다). `ticker` 가 없으면 `KeyError` 다. `src/msa/l4/analyst.py::read` 는 검증 없이 `yaml.safe_load` 결과를 돌려주므로 손으로 고친 노트 하나가 목록 전체를 죽인다.
- **위험 (VERIFIED)** — `ops_audit_evidence` 가 감사 JSON 에 `"thesis": str(path)` 를 쓴다. `find_thesis` 가 돌려주는 경로는 `REPO_ROOT/state/theses/...` 절대 경로라, `config.rel` 이 막으려던 "산출물의 절대 경로" 가 남는다.
- **개선 (VERIFIED)** — `balance`·`stock_notes`·`regime` 은 `verbose` 인자를 받지만 `_setup_logging(verbose)` 를 부르지 않는다. 명령별 `-v` 가 이 세 명령에서만 무시된다(전역 `msa -v` 는 동작).
- **개선 (VERIFIED)** — 날짜 파싱이 명령마다 다르다. `balance`·`regime` 의 `_date.fromisoformat(asof)` 는 잘못된 입력에 `ValueError` 트레이스백을 내고(`MsaError` 가 아니므로 `cli_guard` 를 지난다), 다른 명령은 `asof_or_today`(같은 `ValueError`)나 계층 함수에 문자열을 넘긴다. `typer` 의 `click.DateTime` 형이나 공용 콜백으로 맞추면 메시지와 종료 코드가 한 가지가 된다.
- **개선 (VERIFIED)** — `data_audit` 의 기본값 `end: str = typer.Option(str(date.today()), …)` 은 모듈 임포트 시점에 평가된다. CLI 단발 실행에서는 문제가 없지만, 장기 프로세스나 테스트에서 자정을 넘기면 어제 날짜가 남는다.
- **개선 (VERIFIED)** — 텔레그램 발신 극성이 명령마다 반대다. `check` 는 기본 발신·`--no-send` 로 끔(`deliver(..., send=not no_send)`), `run daily`·`run weekly` 는 기본 무발신·`--send` 로 켬. `CLAUDE.md` 가 이 차이를 적고 있어 의도이지만, 같은 사람이 cron 에서 두 명령을 섞을 때 실수할 여지가 있다. `check` 의 상태 비교도 `res.status == "not_configured"` 리터럴이다(`msa.status.DeliveryStatus` 를 쓰지 않음).
- **좋은 점** — `cli_guard` 하나로 도메인 예외와 버그(트레이스백)를 구분한다. `stock_notes`·`balance` 의 실패 요약이 "저장된 것 없음" 과 "저장 N건" 을 나눠 적어 부분 실패를 정직하게 보고한다. `_echo_required_tickers` 의 `_TICKER_COUNT_SQL` 문자열 보간은 외부 입력이 아니라 상수 `ETF_IN_STORE` 만 끼운다는 주석이 붙어 있다.

## 테스트

- `tests/test_cli.py`(11개) — 버전, 도움말에 명령 등록 여부, 제거된 `macro` 명령 부재, `data`·`backtest`·M8 하위 명령 등록, `ops schedule` 출력, `journal template`/`new` 의 불완전 항목 거부, 데모 스크립트 오프라인 실행.
- `tests/test_doctor.py::test_cli_exit_code_follows_report`, `tests/test_config.py::test_store_lag_is_reported_when_stale`, `tests/test_store_source.py::test_backtest_cli_refuses_synthetic_store` — 개별 명령 경로.
- 공백: `balance`·`stock-notes`·`regime`·`ops why`·`ops audit-evidence`·`check` 를 CliRunner 로 끝까지 돌리는 테스트가 없다. 로그에 비밀값이 나오지 않는지, 종료 코드 규약(1/2/3)이 명령 전반에서 지켜지는지를 보는 테스트도 없다.
