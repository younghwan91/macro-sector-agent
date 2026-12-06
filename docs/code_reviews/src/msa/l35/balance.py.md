# src/msa/l35/balance.py

L3.5 수급 균형 조사(`docs/26`)의 **문서 계약**이다. 스키마·검증·저장·읽기·낡음 판정·회전 선정·요약을 담은 순수 모듈이고 네트워크를
모른다. LLM 호출은 `l35/analyst.py` 가 한다. 산출물은 테마별 "향후 3~5년 실물 수요 증가율이 공급 증가율을 앞지르는가" 논지이며,
트리아지 J·C·R 점수에 들어가지 않는다(`docs/26` §3.5). 다만 `msa.sector` 의 관문 ④(`balance`)가 `tightening` 만 통과시키므로
투자 메모의 관문 체인에는 영향을 준다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `DEMAND_VERDICTS`·`SUPPLY_VERDICTS`·`BALANCE_VERDICTS` | 판정 3값씩 | `tuple` | — | `l35/analyst.py`, `sector.py`(`BALANCE_VERDICTS`) |
| `RIGIDITY_KINDS` | 공급 경직성 5유형 | `tuple` | — | `l35/analyst.py`, 테스트 |
| `BALANCE_STALE_DAYS = 90` | 낡음 기준(선언) | `int` | — | 내부, `basis.py`(`NoBasis`) |
| `CAGR_PCT_MAX = 100.0`·`_SUSPICIOUS_RATIO = 0.1` | 단위 오류 탐지 위생 상수 | `float` | — | 내부 |
| `BalanceRejected` | `Rejected, ValueError` 하위 | — | — | 내부, 테스트 |
| `SCHEMA` | JSON 스키마(`unit`·`horizon_years`·`demand`·`supply`·`balance`·`evidence`) | `dict` | — | `l35/analyst.py`(요청의 `json_schema`), 테스트 |
| `validate(doc)` | 계약 검사, `cagr_pct` 정규화(입력 변경) | `None` | `BalanceRejected`, `ValueError`(심층 4) | `cli.py`(`balance`), 내부(`write`) |
| `path_for(root, theme)` | `<root>/<theme>.balance.yaml` | `Path` | — | 내부 |
| `write(root, doc)` | 검증 후 저장(덮어쓰기) | `Path` | `BalanceRejected`, IO | `cli.py` |
| `read(root, theme)` | 문서 또는 None | `dict \| None` | YAML 오류 | `cli.py`, `pipeline/daily.py`(`_balance_block`), `sector.py` |
| `is_stale(doc, *, today)` | 90일 초과·날짜 불명이면 True, 문서 없으면 False | `bool` | — | 내부(`rotation`), 테스트 |
| `rotation(root, themes, *, n, today)` | 조사 없는 것 → 가장 낡은 것 순 n개 | `list[str]` | — | `cli.py`(`balance`) |
| `summarize_theme(doc, *, today=None)` | 리포트 한 줄(없음 ≠ 중립) | `str` | — | `cli.py`, `pipeline/daily.py` |
| `declared_constants()` | 선언 묶음 | `dict` | — | 테스트 |
| `summarize(docs)` | 판정별 건수 한 줄 | `str` | — | `cli.py`(`--show`) |

## 데이터 흐름

- 입력: `l35/analyst.run` 이 만든 dict(`theme`·`asof` 는 코드가 채움), 디스크의 `state/balance/<theme>.balance.yaml`
  (`paths().balance`, `MSA_STATE`). `.gitignore` 25행이 `state/balance/` 를 제외한다. DuckDB·네트워크 접근 없음.
- 변환:
  - `validate` 의 검사 순서는 다음과 같다.
    1. `theme`·`unit` 이 비어 있지 않다.
    2. `evidence` 가 1건 이상이고, 증거마다 매핑·URL·`claim`·`reliability ∈ RELIABILITY` 를 갖추며, `id` 가 정수이고 중복되지 않는다.
    3. `demand.verdict` 를 확인하고 `_check_cagr` 를 거친다. `drivers` 가 1건 이상이다.
    4. `supply.verdict` 를 확인하고 `_check_cagr` 를 거친다. `constrained` 면 `rigidity` 가 1건 이상이다. 각 `rigidity` 는 `kind ∈ RIGIDITY_KINDS` 이고 `note` 가 비어 있지 않다.
    5. `balance.verdict` 를 확인하고 `invalidations` 가 1건 이상이다. `tightening` 이면 `who_captures_it`·`what_would_close_it` 가 필수다.
    6. driver·rigidity 의 `evidence_ids` 가 실재하는 `id` 를 가리킨다.
  - `_check_cagr` 는 None 을 허용하고, 그 외 값은 `float()` 로 바꾼다. `float` 가 아니던 값은 원본 dict 에 실수로 되써 넣는다. 그다음 `|v| ≤ 100` 과 `v == 0 or |v| ≥ 0.1` 을 검사한다.
  - `rotation` 은 `read` 로 테마마다 문서를 열어 없는 것(이름순), 낡은 것(asof 오름차순) 순으로 고른다.
- 출력: YAML 파일 하나(테마당). CLI 가 옆에 `<theme>.report.md` 를 쓴다.
- PIT: 해당 없음. 오늘 시점의 연구 문서이며 백테스트 경로가 없다. `asof` 는 `run` 이 넣는다. 증거 `date` 가 `asof` 이전인지는
  검사하지 않는다(심층 3).

## 불변식·규칙

- **§3**: 증거 0건, URL 이 아닌 출처, 빈 `claim`, L3 어휘 밖 `reliability` 를 저장 거부한다. driver·rigidity 가 없는 증거 번호를
  가리키면 거부한다(단, 빈 `evidence_ids` 는 통과 — 심층 2).
- **§5**: `balance.invalidations` 가 비면 거부한다.
- **§4·§7·§8**: 스키마에 가격·목표가·종목 칸이 없다(`additionalProperties: False`). "수급 타이트 ≠ 주가 상승" 을 머리말에 박았다.
- **§1**: `BALANCE_STALE_DAYS = 90` 은 근거 없음(`NoBasis`)으로 선언됐고 결과를 보고 옮기지 않는다. `RIGIDITY_KINDS` 다섯을
  늘리지 않는다(`docs/26` §5). `CAGR_PCT_MAX`·`_SUSPICIOUS_RATIO` 는 판정 임계가 아니라 단위 오류를 거부하는 위생 상수라고 주석이
  구분한다.
- **§2**: `summarize_theme` 와 `is_stale` 가 "없음" 과 "중립"·"낡음" 을 구분한다.

## 심층 리뷰

1. **위험 · VERIFIED** — CLI `msa balance --dry-run` 은 `kind = "mock" if dry_run else provider` 로 MockProvider 의 합성 문서
   (`synthetic: True`, `balance.verdict: "balanced"`)를 만든다. 그런 다음 `--no-write` 가 없으면 `_bal.write(root, doc)` 로 **실제 조사와
   같은 경로**(`<theme>.balance.yaml`)에 덮어쓴다. `write` 와 `validate` 는 `synthetic` 을 보지 않는다. 소비자도 그것을 거르지 않는다.
   - `pipeline/daily.py::_balance_block` 은 `verdicts[theme] = str(v)` 로 합성 판정을 관문 지도에 싣는다.
   - `sector.py::_balance` 는 그 지도를 읽어 실제로 `tightening` 이던 테마를 "수급 **balanced** — 벌어지지 않는다" 로 떨어뜨린다.
   - `sector.py` 474행 부근의 "무엇이 바뀌면" 목록에는 합성 `invalidations`("합성 응답이므로 무효화 조건도 합성이다")가 실린다.
   - `state/balance/` 는 gitignore 라 덮인 실제 조사를 되돌릴 이력이 없다.

   `l2/regime.py` 리뷰 심층 2 와 같은 결함이다. 레짐 쪽은 `tilts_by_theme` 가 합성 문서를 무시하지만 이쪽에는 그 방어도 없다.
2. **위험 · VERIFIED** — 프롬프트 규칙 7("모든 driver·rigidity 가 `evidence_ids` 로 실재하는 근거를 가리켜야 한다")은 **절반만
   집행된다.** `validate` 의 마지막 루프 `for rid in (r or {}).get("evidence_ids") or []:` 는 있는 번호만 확인한다. `evidence_ids: []`
   인 driver·rigidity 는 통과한다. 스키마도 `evidence_ids` 에 `minItems` 가 없다. 그래서 "출처 없는 주장" 이 개별 항목 수준에서 저장될
   수 있다(문서 전체에 증거 1건이 있으면 충분하다). §3 의 취지대로라면 항목마다 `evidence_ids` 가 1건 이상이어야 한다.
3. **개선 · VERIFIED** — 증거 검사가 `date` 를 보지 않는다. `SCHEMA` 는 `date` 를 `required` 로 두지만 `validate` 는 존재도, 형식도,
   `asof` 이전인지도 확인하지 않는다. `CLAUDE.md` §3 의 계약은 `{claim, source_url, date, reliability}` 넷이고 이 모듈은 그중
   `reliability` 까지 L3 와 같은 강도로 보면서 `date` 만 빠뜨렸다. 기본 제공자 `claude_code` 는 최상위 `required` 만 확인하므로 스키마가
   이를 대신하지 못한다.
4. **개선 · VERIFIED** — `validate` 마지막 루프의 `_need(int(rid) in ids, ...)` 는 `rid` 가 `"a"` 같은 비정수면 `BalanceRejected` 가
   아니라 맨 `ValueError` 를 던진다. 같은 함수가 증거 `id` 에서는 `try/except` 로 `BalanceRejected` 로 감쌌다. CLI 는 `except Exception`
   으로 잡으므로 지금은 영향이 없다. 다만 `msa research` 처럼 `Rejected` 로 스키마 거부(종료코드 2)를 가르는 호출자가 생기면 다른 종류의 실패로 보인다.
5. **개선 · VERIFIED** — 문서와 코드의 불일치가 두 가지 있다.
   - (a) 모듈 docstring "이 모듈이 지키는 것" 3번과 `docs/26` §3.3 규칙 3 은 "`what_would_close_it` 이 비면 저장 거부" 를 **무조건**으로
     적는다. 코드는 `if bal.get("verdict") == "tightening":` 안에서만 요구하고, `MOCK_OUTPUT` 은 `balanced` 에 빈 목록으로 통과한다
     (`tests/test_l35_balance.py::test_mock_output_is_labelled_and_valid`). 스키마 description("`tightening` 이면 필수")은 코드와 같으므로
     docstring 과 `docs/26` 쪽 문구가 낡은 것이다. `analyst.SYSTEM` 규칙 5 "반드시 채워라" 도 같은 어긋남이다.
   - (b) `docs/26` 54행은 경로를 `state/balance/<date>/<theme>.balance.yaml` 로 적는데, `path_for` 는 날짜 없는
     `<root>/<theme>.balance.yaml` 이고 `write` 는 덮어쓴다. `write` docstring 은 "이력은 `journal/` 이 진다" 고 하지만 조사 결과를 저널에
     남기는 경로는 이 모듈에 없다. 결과적으로 수급 판정의 이력이 남지 않는다.
6. **위험 · VERIFIED** — `is_stale` 는 `rotation` 과 요약 문구에만 쓰인다. 관문 ④(`sector.py::_balance`)와 `_balance_block` 의
   `verdicts` 는 나이를 보지 않으므로, 1년 전 `tightening` 조사도 관문을 통과한다. `summarize_theme` 는 "**(낡음)**" 을 붙이지만 관문
   결과 문장은 그렇지 않다. 낡음을 관문에서 어떻게 다룰지는 설계 결정이다(`docs/26` 에 규정 없음). 최소한 관문 문장에 나이를 싣는
   편이 §2 의 태도와 맞다.
7. **개선 · VERIFIED** — `_check_cagr` 는 `isinstance(raw, float)` 가 아니면 원본 dict 를 고쳐 쓴다. 정규화 자체는 의도다(주석:
   문자열 `"4.0"` 이 리포트 서식에서 죽던 사고). 다만 `bool` 은 걸러지지 않아 `True` 가 `1.0` 으로 저장된다. `validate` 라는 이름의
   함수가 입력을 바꾼다는 점은 docstring 한 줄(`_check_cagr` 에만 있음)에 기댄다. 영향은 작다.
8. **좋은 점 · VERIFIED** — `cagr_pct` 단위 사고(2026-08-29, `-0.9` 가 -90% 로 찍힘)를 필드 단위 변경과 양방향 위생 검사로 막았다.
   상한 100 은 비율 → %p 혼동의 반대 방향을 못 잡는다는 한계를 주석이 스스로 적고 `_SUSPICIOUS_RATIO` 로 보완했다. `0.0` 은 명시적
   판정으로 허용하고 "모르면 null" 을 분리했다.
9. **좋은 점 · VERIFIED** — `who_captures_it` 규칙은 실측 사례(managed_care: 공급 감소가 곧 산업 축소)에서 나왔고, 그 사례가 거부
   메시지에 그대로 실려 있다. `reliability` 는 `msa.thesis.RELIABILITY` 를 import 해 L3 와 같은 어휘를 쓴다. `rotation` 은 조사 없는
   테마를 먼저 고르고, 날짜를 못 읽는 문서를 낡은 것으로 본다(`is_stale` "날짜를 못 읽으면 믿지 않는다").

## 테스트

- `tests/test_l35_balance.py`(테스트 함수 33개):
  - 검증 규칙: 가격 칸 없음, 모르는 rigidity, `constrained` 의 rigidity, `tightening` 의 `what_would_close_it`·`who_captures_it`, 무효화·증거·URL, 없는 evidence id, unit 없음.
  - `cagr_pct` 단위 4종.
  - 왕복, 없음 → None, 낡음, 없음 ≠ 중립, 회전 3종.
  - 트리아지 점수 비편입, 요약, 프롬프트 금지문·5유형·기존 논지 전달, 합성 표시·보존, 보고서 문구, daily 블록 3종.
- `tests/test_sector_gates.py`: 관문 ④ 의 `tightening` 만 통과.
- 공백:
  - 빈 `evidence_ids` 의 driver·rigidity.
  - 비정수 `evidence_ids`.
  - 증거 `date` 누락·미래 날짜.
  - 합성 문서가 실제 조사를 덮어쓰는 경로와 그 문서가 관문 ④·"무엇이 바뀌면" 목록에 들어가는 경로.
  - 낡은 `tightening` 의 관문 통과.

  위 경우는 테스트가 없다.
