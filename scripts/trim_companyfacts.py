"""SEC `companyfacts` JSON 을 테스트 픽스처 크기로 줄인다 (`tests/fixtures/edgar/`).

`msa.data.edgar.concepts()` 가 읽는 개념만, 기간 말이 [시작, 끝] 인 사실만 남긴다. 값·공시일·접수번호는
원본 그대로다.

    uv run python scripts/trim_companyfacts.py 원본.json 픽스처.json [--start 2022-06-01 --end 2025-03-31]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from msa.data.edgar import concepts


def trim(payload: dict, start: str, end: str) -> dict:
    keep = set(concepts())
    out: dict = {"cik": payload["cik"], "entityName": payload["entityName"], "facts": {}}
    for tax, body in payload["facts"].items():
        for name, concept in body.items():
            if name not in keep:
                continue
            units = {
                u: [f for f in fs if start <= f["end"] <= end]
                for u, fs in concept["units"].items()
            }
            units = {u: fs for u, fs in units.items() if fs}
            if units:
                out["facts"].setdefault(tax, {})[name] = {"units": units}
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src", type=Path)
    ap.add_argument("dst", type=Path)
    ap.add_argument("--start", default="2022-06-01")
    ap.add_argument("--end", default="2025-03-31")
    a = ap.parse_args()
    payload = json.loads(a.src.read_text(encoding="utf-8"))
    a.dst.write_text(
        json.dumps(trim(payload, a.start, a.end), separators=(",", ":"), sort_keys=True),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
