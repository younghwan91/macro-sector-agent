"""AUDIT_MASTER.md High 4건의 회귀 테스트 — 같은 종류가 다시 생기면 여기서 막힌다."""

from __future__ import annotations

import logging
from datetime import date, timedelta

import pandas as pd
import pytest

from _synth_ops import ASOF
from _synth_ops import make_position as _pos
from _synth_ops import series as _series
from conftest import make_thesis
from msa.config import REPO_ROOT
from msa.ops.check import PRICE_STALE_DAYS, DictPriceSource, check_position

# ---------------------------------------------------------------- H1 비밀이 담긴 URL 로그


@pytest.mark.parametrize("verbose", [False, True])
def test_http_client_loggers_never_log_request_urls(verbose: bool) -> None:
    """httpx 는 요청 URL(FRED `api_key=` · 텔레그램 `bot<토큰>`)을 INFO 로 남긴다."""
    from msa.cli import SECRET_BEARING_LOGGERS, _setup_logging

    _setup_logging(verbose)
    for name in SECRET_BEARING_LOGGERS:
        assert not logging.getLogger(name).isEnabledFor(logging.INFO), name


def test_httpx_request_line_is_not_emitted(caplog: pytest.LogCaptureFixture) -> None:
    import httpx

    from msa.cli import _setup_logging

    _setup_logging(False)

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    with caplog.at_level(logging.INFO), httpx.Client(transport=httpx.MockTransport(handler)) as c:
        c.get("https://api.stlouisfed.org/fred/series", params={"api_key": "SECRET123"})
    assert not any("SECRET123" in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------- H2 오래된 가격


def _prices(end: date) -> DictPriceSource:
    return DictPriceSource({"CCJ": _series([50.0] * 60, end), "URA": _series([30.0] * 60, end)})


def test_stale_last_close_is_reported_as_a_problem() -> None:
    stale = ASOF - timedelta(days=90)
    pc = check_position(_pos(), make_thesis(), {}, _prices(stale), ASOF)
    msgs = [p for p in pc.problems if "최종 종가" in p]
    # 포지션 자신(CCJ)과 조건이 보는 종목(URA)이 둘 다 묵었다
    assert [m.split(":")[0] for m in msgs] == ["CCJ", "URA"]
    last = pd.Timestamp(_series([1.0], stale).index[-1]).date()
    assert all(str(last) in m for m in msgs)


def test_fresh_close_raises_no_staleness_problem() -> None:
    pc = check_position(_pos(), make_thesis(), {}, _prices(ASOF), ASOF)
    assert not [p for p in pc.problems if "최종 종가" in p]


def test_staleness_threshold_is_the_doctor_store_lag() -> None:
    from msa.doctor import STORE_LAG_WARN_DAYS

    assert PRICE_STALE_DAYS == STORE_LAG_WARN_DAYS


# ---------------------------------------------------------------- H3 블록이 있는 문서


def test_daily_writes_the_document_that_holds_the_latest_block() -> None:
    from msa.ops.readme_block import BEGIN, END
    from msa.pipeline.daily import LATEST_BLOCK_PATH

    text = LATEST_BLOCK_PATH.read_text(encoding="utf-8")
    assert BEGIN in text and END in text
    assert text.index(BEGIN) < text.index(END)


# ---------------------------------------------------------------- H4 공개 저장소의 비밀


@pytest.mark.parametrize("pattern", [".env", ".env.*", "credentials.json", "state/positions.yaml"])
def test_gitignore_covers_secrets_and_private_holdings(pattern: str) -> None:
    lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert pattern in [x.strip() for x in lines]
