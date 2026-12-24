"""같은 규칙을 두 곳에서 구현한 자리 — 두 답이 갈라지면 여기서 걸린다."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pandas as pd
import pytest

from conftest import make_thesis
from msa import sector
from msa.l3.contracts import MemberSummary, find_prior_thesis, members_from_store
from msa.l3.pipeline import count_contested
from msa.l35 import balance
from msa.ops import readme_block, resolutions
from msa.pipeline.assemble import AssembleError, assemble_inputs
from msa.pipeline.daily import _balance_block
from msa.pipeline.run import _record_from_path
from msa.thesis import UNTRUSTED_REASON, dump_thesis_yaml, thesis_filename, thesis_head
from test_l35_balance import _doc

ASOF = "2026-08-14"


def _save(root: Path, day: str, **patch: Any) -> Path:
    t = {**make_thesis(), **patch}
    return dump_thesis_yaml(root / day / thesis_filename("uranium"), t)


# ---------------------------------------------------------------- 논지 편입 — 일간 · 월간 · L5


def test_unattributed_thesis_is_refused_on_every_path(tmp_path: Path) -> None:
    """2026-08-23 `commodity_chem` 은 손으로 쓴 0.70 이다. 일간만 막고 월간은 통과시켰다."""
    f = _save(tmp_path, ASOF)
    assert not thesis_head("uranium", ASOF, tmp_path).eligible
    rec = _record_from_path("uranium", f, "l3-prior", "found")
    assert not rec.eligible and rec.reason == UNTRUSTED_REASON
    with pytest.raises(AssembleError, match="cycle_confidence_by"):
        assemble_inputs(
            asof=ASOF, themes=["uranium"], picks_root=tmp_path, theses_root=tmp_path, write=False
        )
    assert _record_from_path("uranium", f, "human", "found").eligible  # 사람이 산출 주체다
    # 손으로 적은 `referee` 는 기계 기록이 아니다. `human` 이라고 밝힌 것은 받는다
    f = _save(tmp_path, ASOF, cycle_confidence_source="referee")
    assert not _record_from_path("uranium", f, "l3-prior", "found").eligible
    f = _save(tmp_path, ASOF, confidence_provenance="human")
    assert _record_from_path("uranium", f, "l3-prior", "found").eligible
    assert thesis_head("uranium", ASOF, tmp_path).eligible


@pytest.mark.parametrize("status", ["rejected", "contested"])
def test_gate_status_outranks_the_eligible_flag_on_both_paths(tmp_path: Path, status: str) -> None:
    f = _save(
        tmp_path,
        ASOF,
        cycle_confidence_by="referee-pipeline",
        cycle_confidence_terms={},
        gate_result={"status": status, "portfolio_eligible": True, "rule": "x"},
    )
    assert not thesis_head("uranium", ASOF, tmp_path).eligible
    assert not _record_from_path("uranium", f, "l3-prior", "found").eligible


def test_backup_directories_are_not_rounds(tmp_path: Path) -> None:
    contested = {"status": "contested", "portfolio_eligible": False, "rule": "x"}
    f = _save(tmp_path, "2026-08-10", gate_result=contested)
    _save(tmp_path, "2026-08-10.bak")
    assert find_prior_thesis(tmp_path, "uranium", ASOF) == f
    assert count_contested(tmp_path, ASOF, "cobalt", "passed").carried_over_themes == ["uranium"]


# ---------------------------------------------------------------- L3 구성원 재무의 PIT 규칙


def _member(monkeypatch: pytest.MonkeyPatch, quarters: list[str], **cols: Any) -> MemberSummary:
    cd = pd.to_datetime(quarters)
    base = {
        "revenue": 100.0,
        "capex": -20.0,
        "depamor": 10.0,
        "ebitda": 30.0,
        "debt": 200.0,
        "debtc": 50.0,
        "debtnc": 150.0,
        "cashneq": 40.0,
    }
    fund = pd.DataFrame(
        {
            "ticker": "X",
            "dimension": "ARQ",
            "calendardate": cd,
            "datekey": cd + pd.Timedelta(days=30),
            **{**base, **cols},
        }
    )
    con = duckdb.connect()
    con.register("fund", fund)
    con.execute("create table fundamentals as select * from fund")
    for c in base:
        con.execute(f"alter table fundamentals alter {c} type double")
    con.execute("create table tickers as select 'X' as ticker, 'X Corp' as name")

    class Fake:
        def latest_mcap(self, *_: Any) -> pd.Series:
            return pd.Series([1000.0], index=pd.Index(["X"], name="ticker"), name="mcap")

        def query(self, sql: str, *, frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
            for k, v in frames.items():
                con.register(k, v)
            return con.execute(sql).df()

    members = SimpleNamespace(members=lambda _t: ["X"])
    monkeypatch.setattr("msa.themes.membership_from_store", lambda *_: members)
    return members_from_store(Fake(), "t", SimpleNamespace(), "2026-06-30")[0]  # type: ignore[arg-type]


FULL = ["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"]


def test_member_ratios_need_four_quarters_in_a_row(monkeypatch: pytest.MonkeyPatch) -> None:
    ok = _member(monkeypatch, FULL)
    assert ok.net_debt_to_ebitda == pytest.approx(160 / 120)
    assert ok.ebitda_margin == pytest.approx(0.3)
    gap = _member(monkeypatch, ["2024-06-30", "2024-12-31", "2025-09-30", "2026-03-31"])
    assert (gap.revenue_ttm, gap.capex_to_da, gap.net_debt_to_ebitda, gap.ebitda_margin) == (
        None,
        None,
        None,
        None,
    )


def test_member_amounts_are_converted_to_dollars(monkeypatch: pytest.MonkeyPatch) -> None:
    """차입금 합 200 이 달러로 20 이면 보고 통화 10 이 1달러다. 시총은 달러라 섞으면 10배 틀린다."""
    m = _member(monkeypatch, FULL, debt=20.0)
    assert m.revenue_ttm == pytest.approx(400 / 10)
    assert m.debt_current_to_mcap == pytest.approx(50 / 10 / 1000)


def test_missing_debt_is_not_net_cash(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _member(monkeypatch, FULL, debt=None, debtc=None, debtnc=None)
    assert m.net_debt_to_ebitda is None and m.debt_current_to_mcap is None
    free = _member(monkeypatch, FULL, debt=0.0, debtc=None, debtnc=None)
    assert free.net_debt_to_ebitda == pytest.approx(-40 / 120)
    assert free.debt_current_to_mcap == 0.0


# ---------------------------------------------------------------- 대장 · 수급 · 낙폭 문구


def test_unresolvable_evidence_is_not_finished_and_bad_ledgers_stay_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def effective(_root: Path, theme: str) -> list[Any]:
        if theme == "broken":
            raise ValueError("bad yaml")
        return [
            SimpleNamespace(evidence_id=17, verdict="unresolvable"),
            SimpleNamespace(evidence_id=3, verdict="confirmed"),
        ]

    monkeypatch.setattr(resolutions, "effective", effective)
    digest = {"evidence_audit": {"broken": {}, "uranium": {}}}
    got = readme_block._resolved_ids(digest)
    assert got == {"uranium": {3}}
    assert sector._read_ledgers(["uranium"])["uranium"].handled == got["uranium"]


def test_surveys_made_after_the_run_date_are_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MSA_STATE", str(tmp_path))
    balance.write(tmp_path / "balance", _doc(theme="old", asof="2026-08-01"))
    balance.write(tmp_path / "balance", _doc(theme="later", asof="2026-12-20"))
    block = _balance_block({"asof": "2026-08-29", "judged": []})
    assert block["surveyed"] == ["old"] and set(block["verdicts"]) == {"old"}
    assert "28일 전" in block["lines"][0]


def test_entry_gate_does_not_call_unjudged_names_near_their_high() -> None:
    rows = [{"theme": "t", "partition": "II", "ticker": "A"}]
    assert "I-B" not in sector._entry("t", rows).why
    assert "I-B" in sector._entry("t", [{**rows[0], "partition": "I-B"}]).why
