# EDGAR `companyfacts` 픽스처

SEC `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` 원본(2026-12-06 받음)에서 `msa.data.edgar` 가 읽는
개념만 남기고, 기간 말이 2022-06-01~2025-03-31 인 사실만 남겼다. 값·공시일·접수번호는 원본 그대로다.

    uv run python scripts/trim_companyfacts.py 원본.json tests/fixtures/edgar/companyfacts_CIK##########.json

개념 사슬을 바꾸면 원본을 다시 받아 이 명령으로 다시 만든다.

| 파일 | 회사 |
|---|---|
| `companyfacts_CIK0000320193.json` | Apple (AAPL) — 52/53주 회계연도, 9월 말 결산 |
| `companyfacts_CIK0001045810.json` | NVIDIA (NVDA) — 1월 말 결산, 운용리스가 재무상태표 본문에 있다 |
| `companyfacts_CIK0000021344.json` | Coca-Cola (KO) — 무형자산을 상표·기타로 나눠 보고한다 |

`tests/test_edgar.py` 는 이 파일에서 만든 분기 행을 동결 Sharadar 스토어의 같은 행 값(숫자 그대로 적음)과 대조한다.
대조 내역과 알고도 두는 차이는 `docs/28` §8.
