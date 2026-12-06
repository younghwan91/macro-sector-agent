# src/msa/l3/evidence_audit.py

저장된 thesis 의 증거 `claim` 에서 숫자를 뽑아, `source_url` 문서 본문에 그 숫자가 실제로 있는지 문자열 대조로 확인하는 실사 모듈이다. 결과는 `verified`·`partial`·`unreachable`·`unsupported`·`no_numbers` 다섯 상태이고, 판정이나 편입 여부를 바꾸지 않는다.
L3 산출 뒤의 운영 계층에 있다. `msa ops audit-evidence`(`cli.py`)와 `msa run daily` 의 편입 가능 테마 실사(`pipeline/daily.py`)가 부르고, 결과는 `evidence_triage` 와 `msa.triage`·`ops/readme_block`·`sector` 의 다이제스트 `evidence_audit` 로 흘러간다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `VERIFIED`·`PARTIAL`·`UNREACHABLE`·`UNSUPPORTED`·`NO_NUMBERS` | 상태 문자열 | 상수 | — | `evidence_triage`, `cli.py`, `triage.py` |
| `MAX_NUMBERS` | `12` | 상수 | — | `numbers_in` |
| `MAX_BYTES`·`FETCH_TIMEOUT_S`·`RETRY_STATUSES`·`RETRY_ATTEMPTS`·`RETRY_BACKOFF_S`·`MAX_WORKERS` | 네트워크 상수 | 상수 | — | `http_fetch`, `prefetch` |
| `EvidenceCheck` | frozen `(evidence_id, status, url, wanted, missing, truncated, note)` + `ok`·`as_dict()` | — | — | `evidence_triage`, `pipeline/daily.py` |
| `AuditResult` | `(checks, axis_refs)` + `by_id()`·`counts()`·`unverified_axes()` | — | — | `cli.py`, `pipeline/daily.py` |
| `numbers_in` | `(text, *, limit=12)` | `(tuple[str], 잘린 수)` | — | `check_one`, `fetch_urls`, 테스트 |
| `strip_html` | `(raw)` | `str` | — | `check_one`, 테스트 |
| `fetch_urls` | `(items)` | `set[str]` | — | `prefetch`, 테스트 |
| `check_one` | `(item, fetch)` | `EvidenceCheck` | — | `audit_thesis`, 테스트 |
| `audit_thesis` | `(thesis, fetch, *, only_axis_refs=True)` | `AuditResult` | — | `cli.py`(`ops audit-evidence`), `pipeline/daily.py` |
| `prefetch` | `(items, fetch)` | `dict[url, str \| None]` | — | `audit_thesis`, 테스트 |
| `http_fetch` | `(url, *, timeout_s=15)` | `str \| None` | 삼킨다(→ `None`) | `cli.py`, `pipeline/daily.py` |
| `render_audit` | `(theme, res)` | `str` | — | `cli.py` |

## 데이터 흐름

**입력**: thesis dict(`value_trap_axes.*.evidence_refs`, `evidence[]`), `fetch` 콜백. 운영 경로의 `fetch` 는 `http_fetch` 로, `httpx` GET(브라우저 UA, 리다이렉트 추적, 15초)을 403·429·5xx 에 대해 3회까지 백오프 재시도한다. 환경변수·DuckDB·LLM 은 쓰지 않는다.

**변환**
1. `audit_thesis` 가 축별 `evidence_refs` 를 모아(`axis_refs`), 기본으로 **판정을 만든 증거만** 고른다.
2. `prefetch` 가 `fetch_urls`(= `_early_verdict` 가 `None` 인 항목의 URL, 중복 제거)를 `ThreadPoolExecutor(min(8, n))` 로 받는다. 실패는 `None` 으로 남긴다.
3. `check_one` 이 claim 에서 날짜(`_DATE_LIKE`)를 지우고 `_NUM` 으로 숫자를 뽑는다. 연도(`^(19|20)\d{2}$`)·한 자리 수를 빼고 최대 12개, 초과분은 `truncated` 로 센다.
4. 조기 판정: http 가 아니거나 바이너리 확장자면 `unsupported`, 숫자가 없으면 `no_numbers`, 본문이 `None` 이면 `unreachable`.
5. 본문은 `strip_html` → `_loose`(천 단위 구분자 제거·공백 접기) → `_expanded_units`(`4.3k`·`0.6 million` 을 편 값 덧붙임)를 거친다.
6. 숫자마다 `_found`: 원표기·꼬리 0 제거(`_plain`)·한글 단위(만·억·조)를 1e3·1e6·1e9 로 나눈 후보(`_alternates`)를 숫자 경계 정규식(`_has_number`)으로 찾고, 없으면 영문 낱말(`_WORD_NUM`)을 단어 경계로 찾는다.
7. 전부 찾으면 `verified`, 하나라도 못 찾으면 `partial`(못 찾은 목록 포함).

**출력**: `AuditResult`(메모리). 파일 쓰기는 호출자(`pipeline/daily.py` 가 다이제스트에 `evidence_audit` 로 싣는다). `render_audit` 은 사람용 텍스트다.

**오류 경로**: 이 모듈은 도메인 예외를 던지지 않는다. 네트워크 실패는 `None` → `unreachable` 이다. 종료 코드에 관여하지 않는다.

## 불변식·규칙

- **§3 의 사후 보강**: 스키마는 출처의 **형식**만 본다. 이 모듈은 출처가 claim 의 숫자를 **담고 있는지**를 본다.
- **§2**: "문서를 못 읽었다" 와 "숫자가 없다" 를 구분한다(`http_fetch`·`prefetch` 가 빈 문자열이 아니라 `None` 을 돌려준다). 잘린 숫자 수를 `numbers_not_checked` 로 남긴다.
- **§1**: `verified` 는 "전부 찾음" 일 때만 난다. "70% 일치" 같은 비율 임계를 두지 않았다. `MAX_NUMBERS` 는 표시 상한이고 잘린 수가 기록된다.
- 판정·게이트·확신도를 바꾸지 않는다(`render_audit` 이 "판정을 바꾸지는 않는다" 고 적는다).

## 심층 리뷰

1. **[버그 의심 · VERIFIED] 한 자리 후보가 문서 안의 아무 `4` 에나 걸린다.** `_alternates("400", "만")` 은 `4000000`·`4000`·`4` 를 낸다(1 미만만 뺀다). `_has_number` 는 앞뒤가 숫자·`.`·`,` 가 아닌지만 보므로 `Q4`·`4 weeks`·`Item 4` 처럼 무관한 `4` 하나가 있어도 `400만` 이 `verified` 가 된다. `_word_forms("4")` 로 `four` 도 찾는다. `_has_number` 의 docstring 은 "이것이 있어야 한 자리 후보를 안전하게 쓸 수 있다" 라고 하지만, 경계가 막는 것은 `1400` 안의 `4` 뿐이다. 자리수를 옮긴 후보는 단위 낱말이 바로 뒤에 붙은 경우(`4 million`·`4m`)만 인정해야 "찾는 쪽만 넓힌다" 는 원칙에 맞는다. `test_scaling_does_not_make_the_check_toothless` 는 무관한 `4` 가 있는 본문을 재지 않는다.
2. **[버그 의심 · VERIFIED] 1900~2099 범위의 측정값이 조용히 빠진다.** `numbers_in` 은 쉼표를 지운 뒤 `_YEAR.match(bare)` 면 건너뛴다. 그래서 `2,000톤`·`1,950 MW`·`2,050만 명` 이 연도로 취급돼 검사 목록에서 빠지고 `truncated` 에도 세지 않는다. 그 증거의 숫자가 그것 하나뿐이면 `no_numbers` 가 되고, 다른 숫자가 맞으면 `verified` 가 된다. 쉼표가 있던 표기(`raw` 에 `,` 포함)나 뒤에 단위가 붙은 경우는 연도에서 제외하는 편이 맞다. §2 관점에서 최소한 "연도로 보고 뺀 수" 를 세어야 한다.
3. **[위험 · VERIFIED] `MAX_BYTES` 가 내려받기를 제한하지 않는다.** `r = c.get(url, headers=headers)` 는 본문 전체를 메모리에 읽은 뒤 `r.text[:MAX_BYTES]` 로 자른다. 주석은 "상한이 없으면 큰 문서 하나가 실사 전체를 붙잡는다" 고 하지만, 지금은 자르기 전에 이미 전부 받는다. 단위도 바이트가 아니라 문자다. `c.stream("GET", ...)` 으로 바이트를 세며 읽어야 의도대로 된다.
4. **[위험 · SUSPECTED] 확장자 없는 PDF 응답을 HTML 로 읽는다.** `_early_verdict` 는 URL 확장자로만 바이너리를 거른다. `/download?id=…` 처럼 확장자 없이 `application/pdf` 를 주는 URL 은 `r.text` 의 깨진 문자열에서 숫자를 찾고, 대개 `partial` 이 된다. `content-type` 을 보고 `unsupported` 로 돌리면 "틀린 증거" 오판이 줄어든다.
5. **[개선 · VERIFIED] `_ABBREV_UNIT` 은 대소문자를 무시한다.** `re.I` 때문에 `40m`(미터)도 `40000000` 으로 펴진다. docstring 은 띄어 쓴 `40 M` 만 걱정하지만 붙여 쓴 소문자 `m` 이 미터인 경우가 더 흔하다. 찾는 쪽만 넓히는 확장이라 피해는 오탐 `verified` 쪽이다.
6. **[좋은 점 · VERIFIED] 실패를 `None` 으로 보존한다.** `http_fetch` 와 `prefetch` 가 예외를 빈 문자열로 바꾸지 않아 `unreachable` 과 `partial` 이 섞이지 않는다. 일시 차단(403) 재시도도 실측(Commonwealth Fund)에 근거해 들어왔다.
7. **[좋은 점 · VERIFIED] 받는 목록과 판정 목록이 같은 규칙을 쓴다.** `fetch_urls` 와 `check_one` 이 모두 `_early_verdict` 를 거치므로, `audit_thesis` 의 `lambda u: cached[u]` 가 `KeyError` 를 낼 경로가 없다.

## 테스트

- `tests/test_l3_evidence_audit.py`(23개): 날짜·연도·한 자리 제외, 잘림 계수, verified/partial/unreachable/unsupported/no_numbers, 쉼표 표기, `strip_html`, 판정 증거만 실사, 확인 없는 축 표시, 한글 단위↔영문 표기, 확장의 이빨 유지, 꼬리 0, prefetch 중복 제거·재요청 없음, 숫자 경계, 영문 낱말·단어 경계, 영문 축약 단위, `2025년 12월` 날짜 제거.
- `tests/test_l3_evidence_triage.py`·`tests/test_triage.py` 등은 `EvidenceCheck`·다이제스트 형태로 간접 사용한다.
- **빈틈**: 무관한 단독 숫자가 있는 본문에서 축소 후보가 통과하는 경우(관찰 1), `2,000` 처럼 연도 범위에 드는 측정값(관찰 2), `http_fetch` 자체(네트워크 — 단위 테스트 없음), 확장자 없는 PDF(관찰 4).
