# src/msa/ops/reproduce.py

`msa ops reproduce <date>` 의 본체다. 저장된 `state/scans/<date>/` 스냅샷(`scoreboard.csv` · `indicator_pct.csv` · `coverage.csv` · `meta.json`)만으로 `msa.l1.scan.render_report` 를 다시 부르고, 보관본 `report.txt` 와 글자 단위로 대조한다. 재계산은 하지 않는다.
파이프라인에서는 감사 도구다. docs/09 §4 의 "몇 달 뒤 '그때 왜 이 테마가 3위였나' 를 답할 수 있어야 한다" 를 증명하는 장치다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `REQUIRED` | 필수 파일 5개 | — | — | 내부 |
| `Reproduction` | frozen `(scan_dir, rendered, stored, identical)` + `diff_lines()` | — | — | `cli.py` |
| `reproduce(scan_dir)` | 스냅샷 → 재렌더 → 대조 | `Reproduction` | `FileNotFoundError`(누락), `KeyError`(`meta["asof"]`), `pandas` 파싱 오류 | `cli.py`(`ops_reproduce`) |

## 데이터 흐름

- 입력: `state/scans/<date>/` 의 다섯 파일. DuckDB·env·네트워크·git 은 쓰지 않는다. 오늘의 **코드**(`msa.l1.scan.render_report`, `msa.l1.scoreboard.Scoreboard`)를 import 한다.
- 변환: CSV 왕복으로 NaN 이 된 `flags` 를 `""` 로 되돌린다. 초기 스냅샷에 `bucket` 이 없으면 `asof` 로 대체한다(헤더가 달라지면 `identical=False` 로 드러난다). `Scoreboard(date, table, indicator_pct, meta={})` 를 만들어 렌더한다.
- 출력: 메모리의 `Reproduction`. CLI 가 다르면 unified diff 앞 60줄을 찍고 종료코드 1 을 낸다. 파일을 쓰지 않으므로 멱등이다.

## 불변식·규칙

- §2: 파일이 하나라도 없으면 "재현 불가 (조용히 건너뛰지 않는다)" 로 예외를 던진다. 옛 스냅샷의 키 부족도 맞추지 않고 차이로 드러낸다.
- docs/09 §4 재현성: 스냅샷만으로 리포트를 다시 만든다.
- §6·§7·§8 과는 직접 관계가 없다.

## 심층 리뷰

1. **위험 · VERIFIED** — 이 명령이 증명하는 것은 "그때의 데이터 + **오늘의** 렌더 코드" 다. 스냅샷에 렌더 코드 버전(`code_fingerprint` 같은 것)이 없어서, `render_report` 의 문구나 열 순서가 바뀐 뒤에는 데이터가 같아도 `identical=False` 가 나온다. 반대로 렌더 코드가 순위를 다시 계산하지 않는다는 보장도 이 모듈 안에는 없다(`render_report` 의 계약에 기댄다). 문서가 말하는 "그때 왜 3위였나" 의 답은 `scoreboard.csv` 자체이고, 이 명령은 그 표가 보관된 리포트와 맞는지만 확인한다.
2. **개선 · VERIFIED** — `Scoreboard(..., meta={})` 로 스캔 메타를 비운 채 렌더한다. `render_report` 가 `sb.meta` 를 읽는 칸이 생기면 재현은 조용히 다른 리포트가 아니라 `identical=False` 로 드러나므로 안전한 쪽이다. 다만 의도를 주석으로 남길 가치가 있다.
3. **개선 · VERIFIED** — `meta["asof"]` 는 `bucket` 이 없을 때만 읽히는데, `asof` 도 없으면 `KeyError` 가 `FileNotFoundError` 와 다른 모양으로 올라간다. CLI 의 `cli_guard` 는 `MsaError` 만 다루므로 트레이스백이 난다.
4. **좋은 점 · VERIFIED** — 빈 `flags` 의 CSV 왕복 손실을 알고 되돌린다. 옛 스냅샷 호환을 위해 값을 맞추지 않고 차이를 드러내는 쪽을 택했다.

## 테스트

- `tests/test_ops_reproduce.py` — 스냅샷에서 재현하면 동일, 불완전 스냅샷 거부.
- 빈 곳: (1) `bucket` 없는 옛 스냅샷이 `identical=False` 와 diff 를 내는지. (2) `meta.json` 에 `asof` 가 없을 때. (3) 실제 저장된 스냅샷(`state/scans/`)을 대상으로 한 회귀 테스트는 없다(데이터 마커 테스트로 둘 만하다).
