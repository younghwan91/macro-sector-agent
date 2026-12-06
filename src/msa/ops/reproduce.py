"""`msa ops reproduce <scan-date>` — 저장된 `state/scans/<date>/` 에서 리포트를 다시 만든다.

재계산하지 않는다. `scoreboard.csv` · `indicator_pct.csv` · `coverage.csv` · `meta.json` 만으로
`msa.l1.scan.render_report` 를 다시 호출하고, 저장된 `report.txt` 와 같은지 대조한다.
"몇 달 뒤 '그때 왜 이 테마가 3위였나' 를 답할 수 없으면 캘리브레이션이 불가능하다" (`docs/09` §4) —
이 명령이 그 답을 스냅샷만으로 낼 수 있음을 증명한다.
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

REQUIRED = ("scoreboard.csv", "indicator_pct.csv", "coverage.csv", "meta.json", "report.txt")


@dataclass(frozen=True)
class Reproduction:
    """스냅샷에서 다시 그린 리포트와 저장된 리포트의 대조 결과.

    Attributes:
        scan_dir: 대조한 스냅샷 디렉터리 (`state/scans/<date>/`).
        rendered: 스냅샷만으로 다시 그린 리포트 본문.
        stored: 저장돼 있던 `report.txt` 본문.
        identical: 두 본문이 글자 그대로 같으면 True.
    """

    scan_dir: Path
    rendered: str
    stored: str
    identical: bool

    def diff_lines(self) -> list[str]:
        """저장본 → 재생성본의 unified diff (앞뒤 문맥 1줄).

        Returns:
            diff 줄 목록. 같으면 빈 리스트.
        """
        return list(
            difflib.unified_diff(
                self.stored.splitlines(),
                self.rendered.splitlines(),
                "stored report.txt",
                "re-rendered",
                lineterm="",
                n=1,
            )
        )


def reproduce(scan_dir: Path) -> Reproduction:
    """저장된 스냅샷 파일만으로 L1 리포트를 다시 그리고 저장된 `report.txt` 와 대조한다.

    재계산하지 않는다. CSV 왕복으로 NaN 이 된 빈 `flags` 는 "" 로 되돌리고, `bucket` 키가
    없는 옛 스냅샷은 `asof` 로 대신한다 (헤더가 달라지면 `identical=False` 로 드러난다).

    Args:
        scan_dir: 스냅샷 디렉터리 (`state/scans/<date>/`). `REQUIRED` 파일이 다 있어야 한다.

    Returns:
        재생성본·저장본·일치 여부를 담은 `Reproduction`.

    Raises:
        FileNotFoundError: `REQUIRED` 중 하나라도 없을 때.
    """
    missing = tuple(f for f in REQUIRED if not (scan_dir / f).exists())
    if missing:
        raise FileNotFoundError(
            f"{scan_dir}: 스냅샷 파일 누락 {missing} — 재현 불가 (조용히 건너뛰지 않는다)"
        )
    from msa.l1.scan import render_report
    from msa.l1.scoreboard import Scoreboard

    meta = json.loads((scan_dir / "meta.json").read_text(encoding="utf-8"))
    table = pd.read_csv(scan_dir / "scoreboard.csv", index_col=0)
    if "flags" in table.columns:
        # CSV 왕복에서 빈 flags 가 NaN 이 된다 — 저장 시점의 "" 로 되돌린다 (L1 이 이 열을 유지한다)
        table["flags"] = table["flags"].fillna("").astype(str)
    ipct = pd.read_csv(scan_dir / "indicator_pct.csv", index_col=0)
    cov = pd.read_csv(scan_dir / "coverage.csv", index_col=0)
    if "bucket" not in meta:
        # M3 초기 스냅샷(2026-07-31)은 bucket 키가 없다 — asof 로 대신하고, 그 결과 헤더가 달라지면
        # identical=False 로 드러난다 (조용히 맞추지 않는다)
        meta = {**meta, "bucket": meta["asof"]}
    sb = Scoreboard(date=pd.Timestamp(meta["bucket"]), table=table, indicator_pct=ipct, meta={})
    rendered = render_report(sb, cov, meta)
    stored = (scan_dir / "report.txt").read_text(encoding="utf-8")
    return Reproduction(scan_dir, rendered, stored, rendered == stored)
