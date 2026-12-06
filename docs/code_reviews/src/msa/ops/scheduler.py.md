# src/msa/ops/scheduler.py

케이던스 표(월간·주간·일간·분기)를 crontab 텍스트와 systemd `--user` 타이머 텍스트로 출력하고, cron 이 표현하지 못하는 "그 달 1영업일" 을 `msa ops due <cadence>` 의 종료코드로 거른다. 아무것도 설치하지 않는다.
파이프라인에서는 모든 케이던스의 바깥에 있는 시계다. 출력은 사람이 `crontab -e` 에 붙인다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `CADENCES` | 4개 이름 | — | — | `cli.py`(`ops_due`) |
| `Job` | frozen `(cadence, when, on_calendar, commands, gate, note)` + `command_chain(runner)` | `str` | — | 내부 |
| `JOBS` | 4개 Job | — | — | `cron_lines`, `systemd_units`, tests |
| `first_business_day(d)` | 그 달 첫 평일(공휴일 미고려) | `date` | — | `is_due`, tests |
| `is_due(cadence, today)` | 실행일인가 | `bool` | `ValueError` | `cli.py`(`ops_due`), tests |
| `BASE_PATH`, `PATH_EXECUTABLES` | `/usr/local/bin:/usr/bin:/bin`, `uv`·`claude` | — | — | 내부 |
| `job_path(which=shutil.which)` | (PATH 값, 못 찾은 실행 파일) | `tuple[str, list[str]]` | — | `cron_lines`, `systemd_units`, tests |
| `cron_lines(repo=None, runner="uv run", log_dir="state/logs", which=…)` | crontab 텍스트 | `str` | — | `cli.py`(`ops_schedule --print-cron`) |
| `systemd_units(repo=None, runner="uv run", which=…)` | systemd 텍스트 | `str` | — | `cli.py`(`ops_schedule --systemd`) |

## 데이터 흐름

- 입력: `shutil.which("uv")`, `shutil.which("claude")` — 출력을 만드는 순간의 PATH 를 본다. `REPO_ROOT`.
- 변환: 각 Job 에 대해 `cd "$MSA_REPO" && mkdir -p state/logs && [uv run msa ops due <gate> &&] uv run <cmd> [&& …] >> state/logs/<cadence>.log 2>&1` 줄을 만든다. systemd 는 `ExecStart=/bin/sh -lc 'export PATH=…; <chain>'` 와 `OnCalendar=…`, `Persistent=true` 를 쓴다.
- 출력: 표준출력 텍스트뿐이다. 파일·crontab 은 건드리지 않는다. 멱등이다.
- env: 텔레그램 변수는 주석 자리(`# MSA_TELEGRAM_TOKEN=...`)만 찍는다. 값은 사람이 넣는다.

## 불변식·규칙

- §8 의 정신: 아무것도 설치하지 않는다(docstring·출력 머리).
- 텔레그램 발신: 일간 행만 `--send` 를 붙인다(`msa run daily --send`). 주간 `msa run weekly` 는 `--send` 없이 돌아 알림 파일만 남긴다.
- §1: 시각(07:00·07:30·18:30)과 "1~3일 + due 게이트" 는 선언이다. 미 공휴일을 보지 않는다는 한계를 docstring 이 밝힌다.
- CLAUDE.md "`msa research` 는 한 번에 하나씩": 스케줄 자체는 동시 실행을 막지 않는다(아래 2번).

## 심층 리뷰

1. **버그 의심 · VERIFIED** — systemd `Persistent=true` 와 `due` 게이트가 충돌한다. `Persistent=true` 는 놓친 타이머를 **부팅 뒤 바로** 실행한다. 1~3일 내내 기계가 꺼져 있다가 4일에 켜지면 서비스는 돌지만 `msa ops due monthly` 가 `today == first_business_day(today)` 거짓으로 1 을 반환하고 `&&` 체인이 멈춘다. 그 달 월간 실행이 통째로 빠지고 남는 것은 로그(systemd journal)뿐이다. 분기도 같다. cron 경로에는 애초에 따라잡기가 없으므로 같은 결과가 더 조용하게 난다. `last_run.json`(`vendor.scheduler.RunTracker`) 같은 "마지막 성공" 기준으로 due 를 판정하면 따라잡을 수 있다.
2. **위험 · SUSPECTED** — 겹치는 실행을 막는 잠금이 없다. 그 달 1영업일이 월요일이면 07:00 월간(스캔 → L3 → L4 → L5, 수십 분)과 07:30 주간(전수 스캔)이 겹친다. 둘 다 `run_scan(write=True, out_root=state/scans)` 로 같은 `state/scans/<asof>/` 에 쓴다. `run_json_name` 으로 단계 표 덮어쓰기만 막았다(`pipeline/run.py`). cron 줄에 `flock -n` 을 넣거나 실행 단위 잠금을 두는 것이 싸다. 월간을 `--provider claude_code` 로 돌리면서 18:30 일간의 `research` 가 겹치는 경우, CLAUDE.md 가 경고한 속도 제한 실패가 다시 날 수 있다.
3. **위험 · VERIFIED** — 시간대가 명시돼 있지 않다. cron·systemd 시각은 호스트 로컬 시각이고 `is_due` 도 `asof_or_today`(로컬 날짜)로 판정한다. 일간 18:30 은 KST 기준이면 미 동부 04:30~05:30 이라 그날 미 세션이 없다(`last_possible_us_session` 과는 일관된다). 그러나 출력에는 이 전제가 적혀 있지 않아 다른 시간대의 호스트에 붙이면 의미가 바뀐다.
4. **개선 · VERIFIED** — 분기 체인 `msa ops calibration && msa ops rejections-update` 는 앞 명령이 실패하면 뒤 명령이 돌지 않는다. 두 작업은 독립이므로 `;` 로 잇거나 줄을 나누는 편이 맞다.
5. **좋은 점 · VERIFIED** — 만든 순간의 `uv`·`claude` 디렉터리를 `PATH=` 앞에 박고, 못 찾으면 경고 주석을 찍는다. 2026-08-28 의 "research 가 매번 skipped" 사고를 구조적으로 막는다. systemd 에서는 `-l` 로그인 셸이 PATH 를 덮어쓰지 않게 명령 안에서 `export` 한다.
6. **좋은 점 · VERIFIED** — `job_path` 가 `PurePosixPath` 로 POSIX 구분자를 유지한다. Windows 에서 텍스트를 만들어도 cron 용 경로가 깨지지 않는다.

## 테스트

- `tests/test_ops_scheduler.py` — 네 케이던스와 미설치, 첫 평일, due 게이트, `RunTracker` 성공 시에만 기록, PATH 에 `uv`·`claude`, `claude` 미발견 경고.
- 빈 곳: (1) 따라잡기(`Persistent`) 실행일에 due 가 거부하는 경우. (2) 월간·주간 동시 실행. (3) 분기 체인에서 첫 명령이 실패한 경우.
