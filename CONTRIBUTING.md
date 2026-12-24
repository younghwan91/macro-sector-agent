# 기여 안내

버그 제보, 문서 수정, 데이터원 제안, 코드 기여 모두 반갑습니다. 이슈와 PR은 영어로 써도 됩니다 (Issues and PRs in English are welcome).

## 개발 환경

Python 3.12 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다. 패키지는 uv로만 관리합니다(`pip install`을 쓰지 않습니다).

```bash
uv sync                                    # 의존성 설치
uv run msa doctor                          # 이 머신에서 무엇을 돌릴 수 있는지 점검
uv run pytest -m "not data and not net"    # 테스트 (스토어·네트워크가 필요한 테스트 제외)
```

PR 전에 CI와 같은 검사를 돌립니다. `make`가 있으면 `make check` 한 줄이고, 없으면 아래 네 줄입니다.

```bash
uv run ruff check src tests
uv run ruff format --check src tests       # 고치려면 uv run ruff format src tests (make fmt)
uv run mypy src/
uv run pytest -m "not data and not net"
```

커밋할 때마다 같은 검사를 돌리고 싶으면 [pre-commit](https://pre-commit.com/) 설정(`.pre-commit-config.yaml`)을 씁니다. 설치는 선택입니다 — `uvx pre-commit install`, 또는 설치 없이 `uvx pre-commit run --all-files`. `journal/`의 기존 파일을 고친 커밋도 여기서 막힙니다.

실제 DuckDB 스토어가 필요한 테스트에는 `@pytest.mark.data`를, 네트워크가 필요한 테스트에는 `@pytest.mark.net`을 붙입니다. CI는 두 마커를 제외하고 돌립니다.

## 어디서 시작하나

- [`good first issue`](https://github.com/younghwan91/macro-sector-agent/labels/good%20first%20issue) 라벨이 붙은 이슈
- 문서의 오류나 영문화
- 무료 데이터로 돌리기 — [접근성 로드맵](docs/superpowers/plans/2026-12-06-accessibility-roadmap.md) P2

구조를 먼저 보려면 [가이드](docs/guide.md)의 구조 절과 [규칙 전문](docs/rules.md)을 읽습니다.

## 받지 않는 변경

이 저장소에는 지켜야 하는 규칙이 여덟 개 있습니다([`CLAUDE.md`](CLAUDE.md), 근거는 [`docs/rules.md`](docs/rules.md)). 기여에서 자주 부딪히는 것만 쉬운 말로 옮깁니다.

1. **성과가 좋아지는 방향으로 가중치·임계값을 바꾸는 변경.** 표본이 사실상 미국 시장 한 경로뿐이라 그렇게 고른 값은 과거에만 맞습니다. 구조를 바꾸고 싶다면 결과를 보기 **전에** 후보와 합격 기준을 문서로 고정하는 사전 등록부터 합니다([예시](docs/12-design-question-a-block.md)). 이슈의 "설계 변경 제안" 양식이 그 재료를 모읍니다.
2. **덜 받은 데이터를 조용히 버리는 코드.** 요청보다 적게 받으면 예외를 던지거나 경고를 남기고, 제외한 것은 세어서 보고합니다.
3. **LLM이 종목 명단을 만드는 변경.** LLM은 테마만 판별하고, 종목은 결정론적 코드가 고릅니다.
4. **출처나 무효화 조건 없이 저장되는 논지.** 스키마가 거부합니다.
5. **`journal/`의 기존 파일 수정.** 결정 저널은 덧붙이기만 합니다.
6. **기대수익률·승률·전략 CAGR·Sharpe 같은 성과 수치.** README와 리포트에 싣지 않습니다.
7. **자동 주문 기능.** 집행은 사람이 합니다.

새 필터 상수를 추가하면 `src/msa/basis.py`에 근거를 등록합니다. 근거가 없으면 `NoBasis`로 없다고 적습니다 — 그것도 규칙을 지킨 것입니다(`uv run msa ops why --missing`).

## PR

- `develop`에서 브랜치를 만들어 `develop`으로 PR을 엽니다(GitHub 기본값은 `main`이니 바꿔 주세요). CI(린트·포맷·타입·테스트)를 통과해야 머지합니다.
- `Commit Identity Guard` 검사는 저장소 소유자의 이메일만 허용하므로 외부 기여자의 PR에서는 실패합니다. 커밋 이메일을 바꾸지 말고 그대로 두세요.
- 새 동작에는 테스트를 붙입니다.
- 커밋 메시지는 영어 [Conventional Commits](https://www.conventionalcommits.org/)(`fix(l4): ...`)로 쓰고, 본문에 **왜** 바꿨는지 적습니다.
