"""`msa check` 의 판정 규칙 — 경계값·연속일·저널 기억·러너 (`docs/07` §3–§5)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import pytest
import yaml

from _synth_ops import ASOF
from _synth_ops import make_position as _pos
from _synth_ops import series as _s
from conftest import make_thesis
from msa.ops import check as check_mod
from msa.ops.check import (
    DictPriceSource,
    PositionCheck,
    TpStatus,
    check_position,
    prior_statuses_by_theme,
    run_check,
)
from msa.ops.journal import CheckRecord, StatusChange, load_entries, write_record
from msa.ops.state_files import Position, PositionsFile

ABOVE_40 = "URA 종가 > 40 (5일 연속)"
BELOW_20 = "URA 종가 < 20 (3일 연속)"


def _px(ccj: list[float], ura: list[float], ura_end: date | None = None) -> DictPriceSource:
    return DictPriceSource({"CCJ": _s(ccj), "URA": _s(ura, ura_end) if ura_end else _s(ura)})


def _check(
    ccj: float, ura: list[float], pos: Position | None = None, thesis: dict[str, Any] | None = None
) -> PositionCheck:
    return check_position(pos or _pos(), thesis or make_thesis(), {}, _px([ccj] * 60, ura), ASOF)


def _status(pc: PositionCheck, observable: str) -> str:
    return next(c.status for c in pc.conditions if c.observable == observable)


def test_consecutive_days_need_every_day() -> None:
    """마지막 하루만 넘은 것으로 무효화가 발동하거나 사다리가 풀리면 안 된다."""
    assert _status(_check(50.0, [30.0] * 59 + [19.0]), BELOW_20) == "pending"
    assert _status(_check(50.0, [30.0] * 59 + [41.0]), ABOVE_40) == "pending"


def test_unmet_trigger_past_its_deadline_is_missed() -> None:
    th = make_thesis()
    th["triggers"][1]["by"] = "2026-12-14"
    assert _status(_check(50.0, [30.0] * 60, thesis=th), ABOVE_40) == "missed"


def test_stale_condition_price_is_reported_and_never_settles_a_deadline() -> None:
    """스토어가 멈추면 조건 종목의 가격도 묵는다. `missed` 는 되돌릴 수 없어 굳히지 않는다."""
    th = make_thesis()
    th["triggers"][1]["by"] = "2026-12-01"
    prices = _px([50.0] * 60, [30.0] * 60, date(2026, 9, 10))
    pc = check_position(_pos(), th, {}, prices, ASOF)
    assert _status(pc, ABOVE_40) == "pending"
    assert any("URA" in p and "2026-09-10" in p for p in pc.problems)


def test_third_step_needs_the_thesis_too() -> None:
    pos = _pos()
    pos.ladder[1].filled_price = 43.5
    pos.ladder[1].filled_date = date(2026, 11, 1)
    assert [x.step for x in _check(38.5, [41.0] * 60, pos).ladder if x.both] == [3]
    assert not any(x.both for x in _check(38.5, [30.0] * 60, pos).ladder)


def test_prices_exactly_on_the_line_count() -> None:
    assert _check(43.5, [41.0] * 60).ladder[1].both
    assert _check(32.5, [30.0] * 60).tier2_hit
    assert _check(85.0, [30.0] * 60).tp[0].met


def test_after_tp1_the_stop_is_the_average_and_tp1_is_quiet() -> None:
    pos = _pos()
    pos.tp[0].filled_price = 85.0
    pos.tp[0].filled_date = date(2026, 11, 1)
    pos.ladder[1].filled_price = 40.0
    pos.ladder[1].filled_date = date(2026, 10, 1)
    pc = _check(86.0, [30.0] * 60, pos)
    assert pc.tier2_stop_price == pytest.approx(46.25)
    assert pc.alerts == []


def _runner(closes: list[float]) -> TpStatus:
    pos = _pos()
    for t in pos.tp[:2]:
        t.filled_price, t.filled_date = 90.0, date(2026, 11, 1)
    pc = check_position(pos, make_thesis(), {}, _px(closes, [30.0] * len(closes)), ASOF)
    return next(t for t in pc.tp if t.level == "runner")


def test_runner_exits_on_the_average_and_ignores_peaks_before_entry() -> None:
    assert not _runner([100.0] * 100).met
    assert _runner([100.0] * 99 + [90.0]).met  # −10% 라 트레일(−25%)은 아니고 10주선 이탈이다
    assert not _runner([200.0] * 20 + [100.0] * 100).met


def test_latest_journal_ruling_is_kept_and_drafted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """사람이 적은 `met` 이 다음 실행에서 사라지면 사다리 조건이 되돌아간다."""
    jdir = tmp_path / "journal"
    jdir.mkdir()
    (jdir / "2026-09-01-uranium-entry.thesis.yaml").write_text(
        yaml.safe_dump(make_thesis()), encoding="utf-8"
    )
    entries = [
        {
            "theme": "uranium",
            "trigger_status": [{"observable": "Cameco 가이던스 상향", "after": after}],
        }
        for after in ("pending", "met")
    ]
    monkeypatch.setattr(check_mod, "load_entries", lambda *_: entries)
    rep = run_check(
        asof=ASOF,
        mode="daily",
        prices=_px([43.0] * 60, [30.0] * 60),
        positions_path=jdir,
        journal_dir=jdir,
        repo_root=tmp_path,
        out_root=tmp_path / "out",
        positions=PositionsFile(ASOF, [_pos()]),
    )
    assert rep.positions[0].triggers_met == 1
    draft = tmp_path / "out" / ASOF.isoformat() / "journal-draft-uranium-daily.yaml"
    rows = yaml.safe_load(draft.read_text(encoding="utf-8"))["trigger_status"]
    assert {r["after"] for r in rows} == {"met", "pending"}


def _journal_check(jdir: Path, day: date, status: str, suffix: str = "") -> None:
    rec = CheckRecord(
        date=day,
        theme="uranium",
        cadence="daily",
        trigger_status=[StatusChange(ABOVE_40, "pending", "pending")],
        invalidation_status=[StatusChange(BELOW_20, "pending", status)],
    )
    write_record(rec, jdir, suffix=suffix)


def test_a_same_day_correction_is_the_latest_entry(tmp_path: Path) -> None:
    """append-only 라 정정은 `--suffix` 뿐이다. 파일명 순으로는 `check-2.md` 가 원본 앞이었다."""
    day = date(2026, 10, 6)
    _journal_check(tmp_path, day, "pending")
    _journal_check(tmp_path, day, "fired", "2")
    assert prior_statuses_by_theme(tmp_path)["uranium"][("invalidation", BELOW_20)] == "fired"
    _journal_check(tmp_path, day, "pending", "10")  # 숫자로 센다 — 10 은 2 뒤다
    names = [Path(e["_path"]).name for e in load_entries(tmp_path, "check")]
    assert [n.removeprefix("2026-10-06-uranium-") for n in names] == [
        "check.md",
        "check-2.md",
        "check-10.md",
    ]


def test_a_new_position_does_not_inherit_the_closed_one(tmp_path: Path) -> None:
    """`fired`·`met` 는 되돌아가지 않는다. 옛 포지션 것을 물려받으면 추가 매수가 영영 막힌다."""
    _journal_check(tmp_path, date(2026, 10, 6), "fired")
    assert prior_statuses_by_theme(tmp_path, {"uranium": date(2027, 9, 1)}) == {}
    kept = prior_statuses_by_theme(tmp_path, {"uranium": date(2026, 10, 6)})
    assert kept["uranium"][("invalidation", BELOW_20)] == "fired"
