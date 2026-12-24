<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/wordmark-dark.svg">
  <img alt="macro-sector-agent" src="docs/images/brand/wordmark-light.svg" width="327" height="52">
</picture>

# macro-sector-agent

**"뭘 사야 하나"가 아니라 "지금 어느 산업이 잊혔나"를 묻는 미국 주식 하향식 리서치 파이프라인**

잊힌 테마를 찾고 사이클 저점과 구조적 쇠퇴를 가른 뒤, 하드 제외를 통과한 종목을 판단 재료와 함께 정리합니다.

[![CI](https://github.com/younghwan91/macro-sector-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/younghwan91/macro-sector-agent/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-younghwan--chae-0A66C2?logo=linkedin&logoColor=white)](https://www.linkedin.com/in/younghwan-chae/)

[가이드](docs/guide.md) · [명령어](docs/cli-reference.md) · [일일 운영](docs/18-daily-run.md) · [English](README.en.md)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png">
  <img alt="연도별 시장 대비 상대성과 히트맵 — 미국 산업 테마 18개, 1999–2026" src="docs/images/hero-light.png" width="100%">
</picture>

<p align="center"><sub>미국 산업 테마 18개의 연도별 시장 대비 상대성과 히트맵 (1999–2026)</sub></p>

## 시작하기

Python 3.12 이상과 [uv](https://docs.astral.sh/uv/)가 필요합니다. 아래 명령은 `make` 없이 실행되며, CI가 Windows(PowerShell)에서 `uv sync` · `msa doctor` · 테스트를 매번 실행합니다.

```bash
git clone https://github.com/younghwan91/macro-sector-agent
cd macro-sector-agent
uv sync                          # 의존성 설치 (make install)
uv run msa doctor                # 이 머신에서 무엇을 돌릴 수 있는지 점검
uv run msa demo                  # 키·데이터 없이 합성 스토어로 일일 파이프라인 전체 실행
```

`msa demo`는 가짜 테마 6개와 종목 48개로 된 합성 스토어를 만들고, 실제 일일 실행과 같은 코드(스캔 → 상위 테마 → 하드 제외 → 트리아지 → 다이제스트)를 돌려 다이제스트를 출력합니다. LLM 판별과 네트워크 실사만 끕니다. `--out <dir>`을 주면 합성 스토어와 산출물을 남깁니다. LLM 판별 리포트의 형식은 `uv run python scripts/demo.py`가 녹화 응답으로 보여 줍니다. **두 데모 모두 데이터가 가짜**이며 형식을 보여 주는 용도입니다.

### 무엇이 있으면 무엇을 돌릴 수 있나

| 가진 것 | 돌릴 수 있는 것 | 참고 |
|---|---|---|
| Python과 uv만 | `msa doctor` · `msa demo` · L3 재생 데모 · 테스트(`uv run pytest -m "not data and not net"`) · `msa journal` | 데모의 데이터는 모두 가짜입니다 |
| + DuckDB 스토어 | `msa scan` · `msa picks` · `msa run daily --no-research --no-audit` · `msa backtest l1`(`l1-structures` · `l4` · `l4-structures`) | 스토어는 지금 Sharadar(유료) 구독으로만 만들 수 있습니다. 적재는 [portfolio-research](https://github.com/younghwan91/portfolio-research)의 `opt-factor ingest`가 합니다. 적재한 뒤의 확인 절차는 [데이터 계약 §6](docs/08-data-contract.md)에 있습니다. 무료 데이터 적재는 [준비 중](docs/superpowers/plans/2026-12-06-accessibility-roadmap.md)입니다 |
| + `claude` CLI 또는 `ANTHROPIC_API_KEY` | `msa research` · `msa regime` · `msa balance` · `msa stock-notes` · `msa run daily`(조사·증거 실사 포함) · `msa run monthly --provider claude_code` | 스토어가 함께 있어야 합니다. 기본값은 로컬 `claude` CLI(API 크레딧을 쓰지 않음)입니다. `run monthly`는 `--provider`를 주지 않으면 LLM을 부르지 않습니다. API 키만 있으면 각 명령에 `--provider anthropic`을 붙입니다. `run daily`의 조사는 `claude` CLI가 있어야 돕니다 |
| + `FRED_API_KEY`(무료) | `msa data fred-fetch` | 키가 있으면 `msa scan`·`msa picks`도 캐시에 없는 시리즈를 받습니다. 없으면 커밋된 캐시(`state/physical/fred/`)에 없는 시리즈만 `data_missing`으로 남습니다 |

`msa run daily`의 결과는 `state/daily/<date>/digest.md`에 테마 순위와 종목 명단으로 남습니다. 같은 폴더의 `triage.csv`가 읽는 순서 표이고, 단계별 결과는 `state/runs/<date>/daily-report.md`에 있습니다. 디렉터리 구조와 환경변수·`state/` 설정은 [가이드](docs/guide.md#디렉터리-구조)와 [아키텍처](ARCHITECTURE.md)에 있습니다.

## 하는 일

| 단계 | 역할 | 주체 |
|---|---|---|
| **L0 데이터** | Sharadar와 FRED 데이터를 PIT DuckDB로 적재합니다 | 코드 |
| **L1 스코어보드** | 134개 테마 버킷을 망각도와 자본사이클 기준으로 순위화합니다 | 코드 |
| **L3 가치함정 판별** | 상위 테마의 공급 파괴와 수요 지속성을 4개 역할로 검증합니다 | LLM |
| **L4 · P1 명단과 트리아지** | 런웨이·부채·만기벽 하드 제외 후 읽는 순서를 정리합니다 | 코드 |
| **L5 · L6 포트폴리오와 운영** | 사람이 고른 종목의 비중·사다리·스탑을 계산하고 저널을 기록합니다 | SOCP · 코드 |
| **최종 판단** | 명단에서 종목과 진입 시점을 차트로 결정합니다 | 사람 |

## 핵심 결과

사전 등록한 관문을 그대로 돌린 결과이며, 실패도 그대로 기록했습니다. 전략 수익률이 아니라 점수의 예측력(rank-IC)입니다.

- **L1 스코어보드: 실패.** 2011년 이후 12개월 rank-IC 평균 +0.048, 95% CI [−0.024, +0.123]로 0과 구분되지 않습니다. 순위 산출이 아닌 관찰 지표로 강등했습니다. ([docs/backtest-l1.md](docs/backtest-l1.md))
- **L4 종목 선정: 실패.** 같은 창에서 `rank_score`의 테마 내 IC는 +0.0144 [−0.0008, +0.0266]입니다. 축 단독으로는 S·M이 일하고 T는 반대로 일했습니다. 하드 필터는 알파가 아니라 생존 필터(사망률 차 확인)로 판정했습니다. ([docs/backtest-l4.md](docs/backtest-l4.md))
- 시도한 모든 칸을 센 DSR은 0.02 수준이어서, 가중치는 결과를 보고 바꾸지 않고 선언 그대로 두었습니다. ([docs/rules.md](docs/rules.md))

## 설계 원칙

- **가중치를 탐색으로 정하지 않습니다.** 모든 상수는 근거와 함께 `src/msa/basis.py`에 선언하며, 파라미터 스윕이나 그리드 서치를 금지합니다.
- **LLM은 테마 판별에만 참여합니다.** 종목 명단 생성에서 유명세 편향을 없애기 위해 종목 필터링과 정렬은 결정론적 코드가 맡습니다.
- **출처와 무효화 조건이 없으면 저장하지 않습니다.** `evidence`나 `invalidations`가 비어 있는 논지는 스키마 단계에서 거부합니다.

## 사용 시 주의사항

- **투자 조언이 아닙니다.** 산출물은 측정값과 명시된 가정일 뿐이며, 매매 판단과 집행은 사람이 직접 합니다.
- **성과 수치를 광고하지 않습니다.** 기대수익률, 승률, 전략 CAGR이나 Sharpe는 문서와 리포트에 싣지 않습니다.
- **사전 등록과 전향적 기록으로 검증합니다.** L1·L4는 사전 등록 백테스트로 예측력을 확인하고, L3·L5는 append-only `journal/`과 기각 대장으로 사후 검증합니다.

## 문서

| 문서 | 내용 |
|---|---|
| [아키텍처](ARCHITECTURE.md) | 데이터 흐름, 모듈 의존, 외부 API·환경변수 |
| [가이드](docs/guide.md) | 20,931종목 깔때기, 전체 아키텍처, 출력 예시, 실행 케이던스, 디렉터리 구조·설정 |
| [규칙 전문](docs/rules.md) | 절대 규칙 §1–§8 및 PIT 규약 상세 근거 |
| [명령어 레퍼런스](docs/cli-reference.md) | `msa` 하위 명령, 옵션, 산출물 경로, 종료코드 |
| [일일 운영 가이드](docs/18-daily-run.md) | 실전 운영 순서와 다이제스트 해석 방법 |
| [검증 관문](docs/10-validation.md) | DSR·PBO 백테스트 관문과 전향적 검증 기준 |
| [상수 근거 레지스트리](docs/24-basis-registry.md) | 코드에 선언된 임계값과 가중치의 근거 목록 |

## 같은 저자의 도구

- [kiwoom-client](https://github.com/younghwan91/kiwoom-client) — 키움 REST API를 파이썬과 AI 에이전트로 쓰는 비공식 클라이언트 (엔드포인트 182개, MCP 서버)
- [fin-checkup](https://github.com/younghwan91/fin-checkup) — 상장사 재무제표를 계산식·경계값과 함께 신호등으로 읽는 무료 도구
- [portfolio-research](https://github.com/younghwan91/portfolio-research) — 탐색 비용을 스스로 치르는 미국 주식 팩터 리서치 (DSR·PBO 관문, 기각 결과 공개)
- [sector-flow](https://github.com/younghwan91/sector-flow) — 투자 주체별 순매매를 섹터 지도 한 장으로 보기

## 기여 및 문의

- **버그 제보 및 제안:** [GitHub Issues](https://github.com/younghwan91/macro-sector-agent/issues)에 남겨 주세요.
- **코드 기여:** [기여 안내](CONTRIBUTING.md)에 개발 환경과 받지 않는 변경을 정리했습니다.
- **만든 사람:** **채영환 (Younghwan Chae)** · [GitHub @younghwan91](https://github.com/younghwan91) · [LinkedIn](https://www.linkedin.com/in/younghwan-chae/)

## 라이선스

MIT — [LICENSE](LICENSE).
