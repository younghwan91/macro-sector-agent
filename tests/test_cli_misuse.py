"""명령을 잘못 쓰거나 끊었을 때 — 남의 파일을 덮지 않고, 실패를 성공으로 적지 않는다."""

from __future__ import annotations

import json
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest
from typer.testing import CliRunner

from _synth_ops import ASOF
from _synth_ops import make_position as _pos
from conftest import make_thesis
from msa import demo
from msa.cli import app
from msa.config import REPO_ROOT
from msa.errors import RefusedInput
from msa.io import dump_yaml
from msa.l1.cache import FingerprintCache
from msa.ops import ingest
from msa.ops.check import DictPriceSource, run_check
from msa.ops.readme_block import BEGIN, END, OlderBlock, update_readme
from msa.ops.state_files import PositionsFile, load_watchlist, save_positions
from msa.pipeline import daily
from msa.pipeline.run import RunError, _asof_str
from msa.thesis import dump_thesis_yaml, is_trusted, thesis_filename

runner = CliRunner()


# ---------------------------------------------------------------- 덮어쓰기


def test_mock_theses_are_never_trusted() -> None:
    real = make_thesis(cycle_confidence_by="referee-pipeline", cycle_confidence_terms={})
    assert is_trusted(real) and not is_trusted({**real, "synthetic": True})


def test_demo_refuses_a_directory_it_did_not_make(tmp_path: Path) -> None:
    themes = tmp_path / "state" / "themes.yaml"
    themes.parent.mkdir()
    themes.write_text("themes: [real]\n", encoding="utf-8")
    with pytest.raises(RefusedInput, match="덮어쓰지 않는다"):
        demo.build_store(tmp_path)
    con = duckdb.connect(str(tmp_path / "store.duckdb"))
    con.execute("create table t (x int)")
    con.close()
    with pytest.raises(RefusedInput):
        demo.build_store(tmp_path)
    assert themes.read_text(encoding="utf-8") == "themes: [real]\n"


def test_demo_may_replace_its_own_output(tmp_path: Path) -> None:
    demo.build_store(tmp_path)
    demo.build_store(tmp_path)


def test_an_older_run_does_not_replace_the_published_conclusion(tmp_path: Path) -> None:
    doc = tmp_path / "guide.md"
    block = "{}\n\n## 오늘의 결론 · {}\n\n{}"
    doc.write_text(block.format(BEGIN, "2026-09-10", END), encoding="utf-8")
    with pytest.raises(OlderBlock):
        update_readme(doc, block.format(BEGIN, "2026-06-29", END))
    assert update_readme(doc, block.format(BEGIN, "2026-09-11", END))


def _run_check(root: Path, mode: str) -> Any:
    dump_yaml(root / "journal" / "x.thesis.yaml", make_thesis())
    pos = _pos()
    pos.thesis_snapshot = "journal/x.thesis.yaml"
    save_positions(root / "positions.yaml", PositionsFile(asof=ASOF, positions=[pos]))
    return run_check(
        asof=ASOF,
        mode=mode,
        prices=DictPriceSource({}),
        positions_path=root / "positions.yaml",
        journal_dir=root / "journal",
        repo_root=root,
        out_root=root / "checks",
    )


def test_a_position_without_prices_is_a_problem_and_edited_drafts_survive(tmp_path: Path) -> None:
    rep = _run_check(tmp_path, "weekly")
    assert any("CCJ" in x for x in rep.problems)
    draft = tmp_path / "checks" / ASOF.isoformat() / "journal-draft-uranium-weekly.yaml"
    draft.write_text("notes: 사람이 고침\n", encoding="utf-8")
    _run_check(tmp_path, "daily")
    _run_check(tmp_path, "weekly")
    assert draft.read_text(encoding="utf-8") == "notes: 사람이 고침\n"
    assert draft.with_name("journal-draft-uranium-daily.yaml").exists()


def test_overlapping_ingests_keep_both_watchlist_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """읽기와 쓰기 사이에 끼어들 수 없어야 한다 — 저장하는 동안 잠금이 잡혀 있는지 본다."""
    contested = {"status": "contested", "portfolio_eligible": False, "rule": "x"}
    f = tmp_path / "theses" / ASOF.isoformat() / thesis_filename("uranium")
    dump_thesis_yaml(f, make_thesis(gate_result=contested))
    held: list[bool] = []
    real_lock, real_save = ingest.dir_lock, ingest.save_watchlist

    def spy_lock(*a: Any, **k: Any) -> Any:
        held.append(True)
        return real_lock(*a, **k)

    def spy_save(*a: Any, **k: Any) -> None:
        assert held
        real_save(*a, **k)

    monkeypatch.setattr(ingest, "dir_lock", spy_lock)
    monkeypatch.setattr(ingest, "save_watchlist", spy_save)
    ingest.ingest_round(
        f.parent,
        asof=ASOF,
        scan_dir=None,
        journal_dir=tmp_path / "journal",
        rejections_path=tmp_path / "rejections.yaml",
        watchlist_path=tmp_path / "watchlist.yaml",
    )
    # 스캔 라벨이 없는 논지도 다시 읽히는 행으로 남는다 — 빈 값이면 다음 적재가 목록째 실패했다
    (row,) = load_watchlist(tmp_path / "watchlist.yaml")
    assert row.theme == "uranium" and row.scan == ingest.NO_SCAN


# ---------------------------------------------------------------- 끊긴 실행


def test_an_interrupted_cache_write_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fc = FingerprintCache.at("abc", tmp_path)
    fc.write_frame(fc.indicators, pd.DataFrame({"x": [1]}))

    def torn(self: pd.DataFrame, path: Path) -> None:
        Path(path).write_bytes(b"PAR1")
        raise KeyboardInterrupt

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(pd.DataFrame, "to_parquet", torn)
        fc.write_frame(fc.indicators, pd.DataFrame({"x": [2]}))
    assert pd.read_parquet(fc.indicators)["x"].tolist() == [1]
    assert not list(tmp_path.glob("*.tmp"))


def test_ctrl_c_is_not_recorded_as_a_finished_daily_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MSA_STATE", str(tmp_path))

    def interrupted(*_: Any, **__: Any) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(daily, "_daily_steps", interrupted)
    with pytest.raises(KeyboardInterrupt):
        daily.run_daily(asof="2026-08-29")
    (table,) = tmp_path.rglob("daily-run.json")
    got = json.loads(table.read_text(encoding="utf-8"))
    assert got["stopped"] is True and "KeyboardInterrupt" in got["stopped_reason"]


# ---------------------------------------------------------------- 잘못 준 값


def test_unpadded_dates_are_normalised() -> None:
    """`2026-6-5` 를 그대로 두면 글자 비교에서 06-30 보다 뒤가 되어 미래 자료를 읽는다."""
    assert _asof_str("2026-6-5") == "2026-06-05"
    assert _asof_str(date(2026, 6, 5)) == "2026-06-05"
    with pytest.raises(RunError):
        _asof_str("2026-13-01")


@pytest.mark.parametrize(
    "args",
    [
        ["scan", "--asof", "bad"],
        ["picks", "uranium", "--asof", "bad"],
        ["balance", "uranium", "--asof", "bad"],
        ["balance", "no_such_theme", "--dry-run"],
        ["regime", "--asof", "bad", "--dry-run"],
        ["regime", "--provider", "nope"],
        ["check", "--asof", "bad"],
        ["check", "--positions", "no/such/file.yaml"],
        ["research", "uranium", "--decision-date", "bad", "--dry-run"],
        ["portfolio", "--inputs", ".", "--cluster-cap", "foo"],
        ["portfolio", "--inputs", ".", "--cluster-cap", "foo=x"],
        ["ops", "why", "NOPE"],
        ["ops", "due", "monthly", "--asof", "bad"],
        ["journal", "diff", "uranium", "--journal", "no/such/dir"],
        ["journal", "verify", "--repo", "no/such/dir"],
    ],
    ids=" ".join,
)
def test_bad_values_are_refused_with_a_message(
    args: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MSA_STATE", str(tmp_path))
    shutil.copy(REPO_ROOT / "state" / "themes.yaml", tmp_path / "themes.yaml")
    before = sorted(tmp_path.rglob("*.yaml"))
    r = runner.invoke(app, args)
    assert isinstance(r.exception, SystemExit), r.exception  # 트레이스백이 아니다
    # `ops due` 의 1 은 "실행일이 아니다" 라는 뜻이라 잘못된 날짜는 2 다
    assert r.exit_code == (2 if args[:2] == ["ops", "due"] else 1)
    assert r.output.strip()
    assert sorted(tmp_path.rglob("*.yaml")) == before


def test_unknown_theme_message_has_no_stray_quotes() -> None:
    from msa.themes import load_themes

    with pytest.raises(RefusedInput) as e:
        load_themes().get("nope")
    assert str(e.value) == "모르는 테마 id: 'nope'"
