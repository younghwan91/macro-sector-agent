# src/msa/console.py

stdout·stderr 가 UTF-8 이 아니면 UTF-8 로 다시 설정한다. 한국어 메시지와 줄표 `—` 가 Windows 코드페이지(cp1252·cp949)에서 `UnicodeEncodeError` 로 죽는 것을 막는다(#19).
CLI 진입점 `msa.cli.main` 과 `scripts/demo.py` 가 프로그램 시작 시 한 번 부른다. 파이프라인 계층과 무관한 실행 환경 보정 모듈이다.

## 공개 인터페이스

| 이름 | 시그니처 | 반환 | 던지는 것 | 호출자 |
|---|---|---|---|---|
| `ensure_utf8_stdio` | `() -> None` | 없음 | 없음(정상 경로) | `src/msa/cli.py`(`main`), `scripts/demo.py` |
| `_is_utf8` (비공개) | `(encoding: str \| None) -> bool` | 코덱 이름이 `utf-8` 인가 | `LookupError` 를 삼켜 `False` | 같은 파일 |

## 데이터 흐름

- 입력: `sys.stdout`·`sys.stderr` 객체와 그 `.encoding`.
- 변환: 스트림이 `io.TextIOWrapper` 이고 `codecs.lookup(encoding).name != "utf-8"` 이면 `stream.reconfigure(encoding="utf-8")`.
- 출력: 부작용(스트림 재설정)뿐이다. 파일·네트워크 없음.

## 불변식·규칙

- `CLAUDE.md` 번호 규칙과 직접 연결은 없다. 이유는 독스트링의 사건 기록(2026-12-06 windows-latest CI 에서 `msa doctor` 가 죽음)이다.
- `TextIOWrapper` 가 아닌 스트림(pytest 캡처, `StringIO`)은 건드리지 않는다.

## 심층 리뷰

사소한 파일이다(28줄).

- **좋은 점 (VERIFIED)** — `codecs.lookup(...).name` 으로 정규화해서 비교하므로 `UTF8`·`utf_8` 같은 별칭도 UTF-8 로 인정한다. `_is_utf8` 이 `LookupError` 를 삼켜 모르는 코덱 이름이면 재설정 쪽으로 간다.
- **개선 (SUSPECTED)** — `reconfigure(encoding="utf-8")` 는 `errors` 를 기존 값(보통 `strict`)으로 둔다. UTF-8 로는 모든 유니코드를 인코딩할 수 있으니 실제 문제는 거의 없지만, 서로게이트 문자가 섞인 경로 이름(Windows 의 잘못된 파일명)을 찍을 때는 여전히 `UnicodeEncodeError` 가 날 수 있다. `errors="backslashreplace"` 를 함께 주는 선택지가 있다.
- **개선** — stdin 은 다루지 않는다. 현재 CLI 가 stdin 을 읽지 않으므로 문제는 없다.

## 테스트

- `tests/test_console.py` — cp1252 파이프, cp949, 이미 UTF-8, `TextIOWrapper` 아님의 네 경우.
- `tests/test_explicit_encoding.py` — 저장소 전체가 파일 입출력에 `encoding=` 을 명시하는지 검사(이 모듈과 짝을 이루는 Windows 대책).
- 공백: 없음에 가깝다.
