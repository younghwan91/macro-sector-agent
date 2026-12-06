# src/msa/ops/charts.py

유니코드 블록 문자(`█` 와 1/8 단위 `▏…▉`)로 가로 막대를 그리는 순수 렌더링 도우미다. 같은 줄이 `digest.md`, README 블록, 터미널, 텔레그램에서 똑같이 보이도록 만든 것이다.
파이프라인에서는 일간 다이제스트의 마지막 렌더링 단계에 붙는다. 실제 호출 경로는 `readme_block._dip_lines` → `block("52주 고점 대비", …)` 하나뿐이다.

## 공개 인터페이스

| 이름 | 시그니처(요약) | 반환 | 예외 | 호출자 |
|---|---|---|---|---|
| `WIDTH` | `24` | — | — | 기본 폭 |
| `bar(value, *, vmax, width=WIDTH)` | `0..vmax` → 막대 문자열 | `str` | — | `hbar_rows` |
| `hbar_rows(rows, *, width, fmt="{:+.0%}", label_width=6)` | `(라벨, 값)` → `라벨 값 막대` 줄 | `list[str]` | `ValueError`(fmt 가 값에 안 맞을 때) | `block` |
| `block(title, rows, *, note="", **kw)` | 제목 + 코드펜스 + 막대 + `<sub>` 주석 | `list[str]` | — | `ops/readme_block.py`(`_dip_lines`) |

## 데이터 흐름

- 입력: 메모리의 `(str, float)` 목록. 파일·DB·env·네트워크는 쓰지 않는다.
- 변환: `vmax = max(|v|) or 1.0` → 값마다 `min(1, |v|/vmax) × width` 칸을 채우고 남은 소수부를 1/8 문자 하나로 표시한다.
- 출력: 마크다운 줄 목록. 부작용이 없고 멱등이다.

## 불변식·규칙

- 숫자를 대체하지 않는다. 각 줄에 `fmt.format(v)` 숫자가 막대 옆에 함께 찍힌다 (docstring "그래프만 남기면 정확한 값을 잃는다").
- 부호는 숫자가 갖고, 막대는 절댓값 크기만 그린다. 낙폭(음수)을 그리기 위한 선언이다.
- CLAUDE.md 규칙과 직접 닿는 곳은 없다. 순서는 호출자(`_dip_lines`)가 정한다.

## 심층 리뷰

1. **버그 의심(잠재) · VERIFIED** — `bar` 의 `if vmax <= 0 or value <= 0: return ""` 은 NaN 을 걸러내지 못한다(NaN 비교는 모두 거짓이다). 이어지는 `min(1.0, value / vmax)` 는 첫 인자 `1.0` 을 돌려주므로 **NaN 이 꽉 찬 막대**가 된다. `hbar_rows` 의 `vmax = max(abs(v) for _, v in rows) or 1.0` 도 NaN 을 걸러내지 못한다(NaN 은 참으로 평가된다). 오늘 유일한 호출자는 `isinstance(h, int|float) and h <= PULLBACK_MARK` 로 거른 값만 넘기므로 NaN 이 도달하지 않는다. 다만 다른 호출자가 생기면 "가장 큰 값"으로 그려진다.
2. **개선 · VERIFIED** — `block` 이 `**kw: object` 를 받아 `hbar_rows(rows, **kw)  # type: ignore[arg-type]` 로 넘긴다. 키워드 오타(`widht=`)가 런타임 `TypeError` 가 될 때까지 드러나지 않는다. 명시적 키워드 세 개로 충분하다.
3. **개선 · VERIFIED** — `fmt` 기본값 `"{:+.0%}"` 는 ±0.5% 미만을 `+0%`/`-0%` 로 찍는다. 다이제스트 맥락(−15% 이하만 그림)에서는 문제가 없다.
4. **좋은 점 · VERIFIED** — 순수 함수이고 산출물 파일을 늘리지 않는다. 막대는 크기만 보여 준다는 원칙이 docstring 과 코드에서 일치한다.

## 테스트

- 이 모듈을 직접 import 하는 테스트가 없다 (`grep charts tests/` 결과 0건). `tests/test_ops_readme_block.py` 의 `_dip_lines` 경로가 간접으로 지나간다.
- 빈 곳: `bar` 경계값(0, 음수, `vmax=0`, 1/8 단위 반올림, NaN)과 `hbar_rows` 의 음수 정렬을 확인하는 단위 테스트가 없다.
