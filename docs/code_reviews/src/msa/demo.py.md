# src/msa/demo.py

`msa demo` 의 구현이다. 고정 시드로 합성 DuckDB 스토어(`msa.data.schema` 그대로)와 `state/themes.yaml` 을 만들고, 환경변수를 그쪽으로 돌린 뒤 **실제** 일일 파이프라인(`pipeline.daily.run_daily`)을 돌린다.
키·네트워크·실제 스토어 없이 스캔 → 상위 K → 명단·하드 제외 → 트리아지 → 다이제스트 전 경로를 보여 주는 것이 목적이며, L3 판별(LLM)과 증거 실사(네트워크)만 끈다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `DEMO_START`·`DEMO_END` | `date(2008,1,2)`·`date(2026,6,30)` | 상수 | — | `tests/test_demo.py`(`DEMO_END`) |
| `BANNER` | str | 다이제스트 머리의 "합성 데모" 경고 | — | `tests/test_demo.py` |
| `Story` | frozen dataclass(`id, name_ko, cycle_class, level`) | — | — | 같은 파일 |
| `STORIES` | 6개 `Story` | 테마 경로(잊힌 원자재·과열 성장·재고 순환·구조적 쇠퇴·금리 민감·설비 투자) | — | 같은 파일 |
| `build_store` | `(root: Path) -> tuple[Path, Path]` | (`root/store.duckdb`, `root/state`) | `duckdb.Error`, `OSError` | `run` 경로, `tests/test_demo.py`, `tests/test_doctor.py`, `tests/test_store_source.py` |
| `DemoResult` | frozen dataclass(`digest_md, digest_path, exit_code`) | — | — | `cli.py` |
| `run` | `(out: Path \| None = None) -> DemoResult` | 결과 | `run_daily` 가 던지는 것 | `cli.py`(`demo`), `tests/test_demo.py` |
| `Path_` | `Callable[[np.ndarray], np.ndarray]` | 타입 별칭(테마 공통 로그 수준 경로) | — | 같은 파일 |

## 데이터 흐름

- 입력: 없음(시드 `_SEED = 20261206`, 기간 고정). 사용자의 환경변수 `MSA_DUCKDB`·`MSA_STATE`·`MSA_SHARADAR_RAW`·`FRED_API_KEY` 를 저장한다.
- 변환:
  1. `_frames`: 영업일 격자(`pd.bdate_range`) 위에 테마당 8종목(`SY{i}{j}`)의 가격(로그 수준 경로 + 일 1.5% 정규 잡음 누적), 거래량, 시총(`close × shares`, 달러), 분기 재무(`_quarter_row`, `datekey = calendardate + 40일`)를 만든다. `…0` 종목은 부채 과다(`debt = rev × 12`), `…1` 종목은 현금 부족·영업 적자다. 시장 기준 `SPY` 를 덧붙인다.
  2. `build_store`: 기존 `store.duckdb` 를 지우고 `create_tables(with_meta=True)` 로 스키마를 만든 뒤 `reindex(columns=STORE_SCHEMA 순서)` 로 위치 기반 `insert … select *`. `store_meta` 에 `source=synthetic`, `min_tickers=<행수>` 를 쓴다. `state/themes.yaml` 을 `yaml.safe_dump` 로 쓴다.
  3. `_pointed_at`: 경로 환경변수를 데모 디렉터리로 돌리고 `FRED_API_KEY` 를 지운다. `finally` 에서 원래 값으로 되돌린다.
  4. `_run_in`: `run_daily(asof=DEMO_END, write=True, send=False, audit=False, research=False, update_readme=False)` → `digest.md` 를 배너를 붙여 다시 쓴다.
- 출력: `root/store.duckdb`, `root/state/themes.yaml`, `root/state/daily/<DEMO_END>/…`(파이프라인 산출물), `root/state/runs/…`. `out=None` 이면 임시 디렉터리에서 돌고 지운다.
- 단위: 시총·매출·부채는 달러(스토어 규약과 같다, `data/store.py` 의 `MCAP_UNIT_ALREADY_APPLIED` 참조).
- PIT: 재무 행은 `datekey = 분기말 + 40일` 로 공시 지연을 흉내 낸다. 정정 재보고(같은 `calendardate` 의 여러 `datekey`)는 만들지 않는다.

## 불변식·규칙

- `CLAUDE.md` §8·§7: `BANNER` 가 "실제 시장과 무관하며 투자 판단에 쓰지 마세요" 를 다이제스트 머리에 붙이고, `store_meta.source=synthetic` 이 스토어 출처 표기(`data/store.py::store_note`)로 리포트에 흐른다.
- "데모용 우회 경로가 없다" — 같은 `run_daily` 를 탄다.
- 네트워크를 쓰지 않는다는 약속 — `FRED_API_KEY` 를 지우고, `MSA_SHARADAR_RAW` 를 존재하지 않는 `root/no-bulk` 로 돌려 벌크 ETF 읽기도 막는다.

## 심층 리뷰

- **개선 (VERIFIED)** — 가격과 재무의 시간축 단위가 다르다. 가격은 `t = np.arange(len(days)) / 252.0`(영업일 수 ÷ 252)인데 `pd.bdate_range` 는 해마다 약 261일을 만들고, 재무는 `tq = (q - days[0]).days / 365.25`(달력 연)다. 그래서 가격 경로가 재무 경로보다 약 3.5% 빨리 흐르고, 기간 끝에서 가격의 t 는 약 19.1년, 재무의 tq 는 약 18.4년이다. 주기 6년인 `synth_cyclical`(사인)은 끝에서 위상이 수십 도 어긋나 "재무는 바닥인데 가격은 이미 반등" 같은 의도치 않은 그림이 생길 수 있다. 데모의 이야기 서술이 흐려질 뿐 파이프라인 정확성과는 무관하다. `t` 를 달력 기준으로 맞추면 사라진다.
- **위험 (VERIFIED)** — `build_store` 는 `root/store.duckdb` 를 묻지 않고 지운다(`db.unlink(missing_ok=True)`). `msa demo --out <dir>` 에 실수로 다른 용도의 디렉터리를 주면 거기 있던 같은 이름의 파일이 사라진다. 실제 스토어 이름(`us_micro.duckdb`)과는 다르므로 실제 스토어를 지울 가능성은 낮다.
- **위험 (VERIFIED)** — `_pointed_at` 은 프로세스 전역 `os.environ` 을 바꾼다. 같은 프로세스에서 다른 스레드가 `paths()` 를 읽으면 데모 경로를 본다. CLI 단일 실행에서는 문제가 없지만, 테스트를 병렬 스레드로 돌리거나 라이브러리로 부를 때는 주의가 필요하다. `MSA_TELEGRAM_*` 는 지우지 않는다 — `send=False` 로 막고 있으므로 지금은 안전하다.
- **개선 (VERIFIED)** — `_run_in` 은 파이프라인이 쓴 `digest.md` 를 배너를 붙인 본문으로 덮어쓰지만 `digest.json`·`report.txt` 에는 배너가 없다. 합성 표기는 `store_note` 로 들어가므로(테스트 `test_demo_runs_daily_pipeline_and_marks_output_synthetic`) 기계 산출물에도 출처가 남지만, 사람이 `digest.json` 만 보면 배너 문구는 없다.
- **좋은 점** — 하드 제외 예시(`…0` 부채 과다, `…1` 런웨이 부족)를 테마마다 넣어 L4 하드 제외가 실제로 도는 것을 보여 준다. 티커에 숫자를 섞어(`SY00`) 실제 보통주와 겹치지 않게 했다.
- **좋은 점** — 시드·기간 고정으로 결정론적이다(`test_synthetic_store_is_deterministic`). FRED 키가 있어도 부르지 않는다는 약속을 테스트가 고정한다(`test_demo_never_fetches_fred_even_with_a_key`).

## 테스트

- `tests/test_demo.py` — 스토어 자기 선언, 결정론, 일일 파이프라인 실행과 합성 표기, FRED 미호출.
- `tests/test_doctor.py`·`tests/test_store_source.py` — `build_store` 를 픽스처로 쓴다.
- 공백: `--out` 을 기존 디렉터리에 줄 때의 동작(덮어쓰기·이전 다이제스트와의 diff), 예외 시 환경변수 복원을 직접 보는 테스트가 없다.
