""" "마지막 성공 시점부터" 를 기억하는 실행기 — `fin-checkup` 에서 벤더링 (`docs/08` §5).

출처: https://github.com/younghwan91/fin-checkup
파일: src/fin_checkup/alerts/scheduler.py
커밋: df47aeecf9c1680e9989ae88cb493c68688ea08b
복사: 2026-08-23 (M8).

원본은 DART 공시 폴링 워커를 asyncio 루프로 돌리는 `AlertScheduler` 였다. 이 저장소의 케이던스는
cron 이 돌리므로(`msa.ops.scheduler`) 루프는 가져오지 않고, **놓친 구간이 없게 하는 부분**만 남겼다:

- `lookback_days()` — 마지막 성공 기록부터 며칠치를 다시 봐야 하는가 (원본 그대로. 기록이 없으면
  하루치, 최대 `MAX_LOOKBACK_DAYS`, `OVERLAP_DAYS` 만큼 겹침).
- `run_once()` — 작업을 한 번 돌리고 **성공했을 때만** 시각을 기록한다. 실패한 구간을 성공으로
  표시하면 그 사이의 무효화 발동이 영영 사라진다.

원본의 `Cache.get_meta/set_meta` 대신 JSON 파일 하나(`state/checks/last_run.json`)를 쓴다.
`msa check --daily` 가 이 기록을 읽어, 프로세스가 며칠 죽어 있었으면 그 구간의 가격을 소급해 본다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, TypeVar

from msa.io import atomic_write_text

logger = logging.getLogger(__name__)

LAST_POLL_KEY = "alerts.last_poll"
#: 마지막 성공 기록이 없거나 너무 오래됐을 때 거슬러 올라갈 최대 일수.
MAX_LOOKBACK_DAYS = 30
#: 늦게 반영되는 경우를 대비해 겹쳐서 조회한다. 중복은 호출자가 막는다.
OVERLAP_DAYS = 1

T = TypeVar("T")


class LastRunStore:
    """`Cache.get_meta/set_meta` 의 JSON 파일 대체물."""

    def __init__(self, path: Path) -> None:
        """기록 파일 경로를 잡는다. 파일은 첫 `set_meta` 때 만든다.

        Args:
            path: 키-값 기록을 담을 JSON 파일 경로 (예: `state/checks/last_run.json`).
        """
        self.path = path

    def _load(self) -> dict[str, Any]:
        """기록 파일을 읽는다.

        Returns:
            파일의 JSON 객체. 파일이 없거나, JSON 으로 읽을 수 없거나(경고 로그),
            최상위가 객체가 아니면 빈 dict.
        """
        if not self.path.exists():
            return {}
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            logger.warning("[scheduler] %s 를 읽을 수 없다 — 빈 기록으로 취급", self.path)
            return {}
        return d if isinstance(d, dict) else {}

    def get_meta(self, key: str) -> str | None:
        """`key` 의 기록값을 문자열로 읽는다.

        Args:
            key: 기록 키.

        Returns:
            기록값의 `str`. 키가 없거나 값이 null 이면 `None`.
        """
        v = self._load().get(key)
        return None if v is None else str(v)

    def set_meta(self, key: str, value: str) -> None:
        """`key` 에 `value` 를 기록한다. 다른 키는 그대로 두고 파일 전체를 다시 쓴다.

        상위 디렉터리가 없으면 만든다. 임시 파일 + `os.replace` 로 원자적으로 쓴다.

        Args:
            key: 기록 키.
            value: 기록할 값.
        """
        d = self._load()
        d[key] = value
        # 원자적 쓰기 — 잘린 기록은 `_load` 가 빈 dict 로 읽어 조회 창이 하루로 돌아간다 (#35)
        atomic_write_text(self.path, json.dumps(d, ensure_ascii=False, indent=1))


class RunTracker:
    """마지막 성공 시각을 기억하며 작업을 한 번씩 돌리는 실행기.

    성공했을 때만 시각을 기록하므로, 실패한 구간은 다음 실행의 조회 범위에 다시 들어간다.
    """

    def __init__(self, store: LastRunStore, key: str = LAST_POLL_KEY) -> None:
        """기록 저장소와 키를 잡고 연속 실패 수를 0 으로 둔다.

        Args:
            store: 마지막 성공 시각을 담는 저장소.
            key: 저장소 안에서 이 실행기가 쓰는 키.
        """
        self.store = store
        self.key = key
        self.consecutive_failures = 0

    # ------------------------------------------------------------------
    # 놓친 구간 계산
    # ------------------------------------------------------------------

    def lookback_days(self, now: date | None = None) -> int:
        """마지막 성공 시점부터 며칠치를 조회해야 하는지.

        기록이 없으면 하루치만 본다. 처음 켠 워커가 한 달치 공시를 한꺼번에
        쏟아내면 그건 알림이 아니라 스팸이다.

        Args:
            now: 기준일. `None` 이면 오늘(로컬 날짜).

        Returns:
            (기준일 − 마지막 성공일) 일수 + `OVERLAP_DAYS` 를 [1, `MAX_LOOKBACK_DAYS`] 로
            자른 값. 기록이 없거나 시각을 읽을 수 없으면(경고 로그) 1.
        """
        today = now or date.today()
        last = self.store.get_meta(self.key)
        if not last:
            return 1
        try:
            last_date = datetime.fromisoformat(last).date()
        except ValueError:
            logger.warning("[scheduler] 마지막 폴링 시각을 읽을 수 없다: %r", last)
            return 1

        gap = (today - last_date).days + OVERLAP_DAYS
        return max(1, min(gap, MAX_LOOKBACK_DAYS))

    def mark_polled(self, when: datetime | None = None) -> None:
        """성공 시각을 ISO 문자열로 기록한다.

        Args:
            when: 기록할 시각. `None` 이면 지금(로컬, naive).
        """
        self.store.set_meta(self.key, (when or datetime.now()).isoformat())

    # ------------------------------------------------------------------
    # 한 번 실행
    # ------------------------------------------------------------------

    def run_once(self, job: Callable[[int], T], now: date | None = None) -> T | None:
        """한 주기를 실행한다. 실패하면 None 을 반환하고 기록은 갱신하지 않는다.

        `job` 이 던진 예외는 삼키고 예외 로그와 연속 실패 수만 남긴다. 성공하면 지금 시각을
        기록하고 연속 실패 수를 0 으로 되돌린다.

        Args:
            job: 조회할 일수(`lookback_days`)를 받아 한 주기를 도는 함수.
            now: 조회 일수 계산의 기준일. `None` 이면 오늘.

        Returns:
            `job` 의 반환값. `job` 이 예외를 던지면 `None`.
        """
        days = self.lookback_days(now)
        try:
            result = job(days)
        except Exception:
            self.consecutive_failures += 1
            logger.exception(
                "[scheduler] 실행 실패 (연속 %d회) — 마지막 성공 시점을 유지해 "
                "다음 실행에서 이 구간을 다시 본다",
                self.consecutive_failures,
            )
            return None

        # 성공했을 때만 갱신한다. 실패한 구간을 성공으로 표시하면 그 사이 사건이 영영 사라진다.
        self.mark_polled()
        self.consecutive_failures = 0
        logger.info("[scheduler] %d일치 확인 완료", days)
        return result
