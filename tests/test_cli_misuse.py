"""명령을 잘못 쓰거나 끊었을 때 — 남의 파일을 덮지 않고, 실패를 성공으로 적지 않는다."""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import duckdb
import pandas as pd
import pytest
from typer.testing import CliRunner

from _l3_synth import write_scan_dir
from _synth_ops import ASOF
from _synth_ops import make_position as _pos
from conftest import make_thesis
from msa import demo
from msa.cli import app
from msa.config import REPO_ROOT
from msa.errors import RefusedInput
from msa.io import dump_yaml, load_yaml
from msa.l1 import scan
from msa.l1.blocks import Indicators
from msa.l1.cache import FingerprintCache
from msa.l3.contracts import assemble_inputs
from msa.l3.pipeline import run_research
from msa.l3.providers import MockProvider
from msa.ops import check as check_mod
from msa.ops import ingest
from msa.ops.check import DictPriceSource, run_check
from msa.ops.readme_block import BEGIN, END, OlderBlock, render_block, update_readme
from msa.ops.state_files import PositionsFile, load_watchlist, save_positions
from msa.pipeline import daily
from msa.pipeline.run import RunError, RunReport, _asof_str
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
    # 일간 실행은 그 거부를 단계로 적고, 제목에는 실행의 기준일이 들어간다
    digest = {"asof": "2026-06-29", "themes": []}
    assert "## 오늘의 결론 · 2026-06-29" in render_block(digest)
    rep = RunReport(cadence="daily", asof="2026-06-29", started_at="", write=True, state_root="")
    daily._update_readme(rep, digest, readme=doc)
    assert [(x.name, x.status) for x in rep.steps] == [("readme", "skipped")]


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

    @contextmanager
    def spy_lock(*a: Any, **k: Any) -> Iterator[None]:
        with real_lock(*a, **k):
            held.append(True)
            yield
            held.clear()

    def spy_save(*a: Any, **k: Any) -> None:
        assert held, "저장할 때 잠금이 풀려 있다"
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


def test_an_untouched_draft_follows_the_new_judgement(tmp_path: Path) -> None:
    """고치지 않은 초안을 두면 리포트와 다른 상태가 저널로 확정된다."""
    path = tmp_path / "journal-draft-x-daily.yaml"
    assert check_mod._write_draft(path, {"after": "pending"}) is None
    assert check_mod._write_draft(path, {"after": "fired"}) is None
    assert "fired" in path.read_text(encoding="utf-8")
    edited = path.read_text(encoding="utf-8") + "notes: 사람\n"
    path.write_text(edited, encoding="utf-8")
    assert check_mod._write_draft(path, {"after": "fired"}) is None  # 판정이 그대로다
    assert "덮지 않았다" in str(check_mod._write_draft(path, {"after": "met"}))
    assert path.read_text(encoding="utf-8") == edited


def test_mock_research_never_reaches_the_real_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_scan_dir(tmp_path, "2026-08-14", ("uranium",))
    monkeypatch.setenv("MSA_STATE", str(tmp_path))
    r = runner.invoke(app, ["research", "uranium", "--provider", "mock", "--no-store"])
    assert r.exit_code == 0, r.output
    assert not (tmp_path / "theses").exists()
    # 예전 실행이 남긴 합성 논지도 적재하지 않는다
    inp = assemble_inputs("uranium", state_dir=tmp_path, with_store=False)
    res = run_research(inp, MockProvider(), theses_root=tmp_path / "old", write=True)
    assert res.thesis["synthetic"] is True and res.thesis_path is not None
    rep = ingest.ingest_round(
        res.thesis_path.parent,
        asof=ASOF,
        scan_dir=None,
        journal_dir=tmp_path / "journal",
        rejections_path=tmp_path / "rejections.yaml",
        watchlist_path=tmp_path / "watchlist.yaml",
    )
    assert [x.action for x in rep.rows] == ["unknown_status"] and "합성" in rep.rows[0].detail
    assert not list(res.thesis_path.parent.glob("journal-draft-*"))


# ---------------------------------------------------------------- 끊긴 실행


def test_an_interrupted_demo_can_be_run_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    frames = demo._frames()
    with monkeypatch.context() as m, pytest.raises(AttributeError):
        m.setattr(demo, "_frames", lambda: (frames[0], frames[1], None, frames[3]))
        demo.build_store(tmp_path)
    demo.build_store(tmp_path)


def test_indicator_cache_is_swapped_in_and_knows_the_store_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`store_end` 가 없으면 과거 기준일에 끝나지 않은 달의 값을 내준다."""
    fc = FingerprintCache.at("abc", tmp_path)
    written: list[Path] = []
    real = FingerprintCache.write_frame

    def spy(path: Path, frame: pd.DataFrame) -> None:
        written.append(path)
        real(path, frame)

    monkeypatch.setattr(FingerprintCache, "write_frame", staticmethod(spy))
    made = Indicators(monthly=pd.DataFrame({"x": [1.0]}), meta={"vcp_computed": False})
    monkeypatch.setattr(scan, "compute_indicators", lambda *_, **__: made)
    ind = scan.load_or_build_indicators(
        SimpleNamespace(built_from={"store_end": "2026-09-10"}),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        SimpleNamespace(status_signature=lambda: "s"),  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        fc,
        force=False,
        compute_vcp=False,
    )
    assert written == [fc.indicators]
    assert ind.meta["store_end"] == fc.read_meta(fc.indicators_meta)["store_end"] == "2026-09-10"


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


DATE = "날짜 형식이 아니다"


@pytest.mark.parametrize(
    ("args", "says"),
    [
        (["scan", "--asof", "bad"], DATE),
        (["picks", "uranium", "--asof", "bad"], DATE),
        (["balance", "uranium", "--asof", "bad"], DATE),
        (["balance", "no_such_theme", "--dry-run"], "no_such_theme"),
        (["regime", "--asof", "bad", "--dry-run"], DATE),
        (["regime", "--provider", "nope"], "알 수 없는 provider"),
        (["check", "--asof", "bad"], DATE),
        (["check", "--positions", "no/such/file.yaml"], "파일이 없다"),
        (["research", "uranium", "--decision-date", "bad", "--dry-run"], DATE),
        (["portfolio", "--inputs", ".", "--cluster-cap", "foo"], "name=cap"),
        (["portfolio", "--inputs", ".", "--cluster-cap", "foo=x"], "숫자가 아니다"),
        (["ops", "why", "NOPE"], "등록된 상수가 아니다"),
        (["ops", "due", "monthly", "--asof", "bad"], "bad"),
        (["stock-notes", "--asof", "bad"], DATE),
        (["journal", "diff", "uranium", "--journal", "no/such/dir"], "디렉터리가 없다"),
        (["journal", "verify", "--repo", "no/such/dir"], "디렉터리가 없다"),
    ],
)
def test_bad_values_are_refused_with_a_message(
    args: list[str], says: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MSA_STATE", str(tmp_path))
    shutil.copy(REPO_ROOT / "state" / "themes.yaml", tmp_path / "themes.yaml")
    before = sorted(tmp_path.rglob("*.yaml"))
    r = runner.invoke(app, args)
    assert isinstance(r.exception, SystemExit), r.exception  # 트레이스백이 아니다
    # `ops due` 의 1 은 "실행일이 아니다" 라는 뜻이라 잘못된 날짜는 2 다
    assert r.exit_code == (2 if args[:2] == ["ops", "due"] else 1)
    # 문구까지 본다 — 스토어가 없어서 난 1 을 값 검사로 착각하지 않게
    assert says in r.output, r.output
    assert sorted(tmp_path.rglob("*.yaml")) == before


def test_unknown_theme_message_has_no_stray_quotes() -> None:
    from msa.themes import load_themes

    with pytest.raises(RefusedInput) as e:
        load_themes().get("nope")
    assert str(e.value) == "모르는 테마 id: 'nope'"


def test_yaml_merge_keys_still_load(tmp_path: Path) -> None:
    f = tmp_path / "x.yaml"
    f.write_text("a: &a {x: 1, y: 2}\nb:\n  <<: *a\n  x: 3\n", encoding="utf-8")
    assert load_yaml(f)["b"] == {"x": 3, "y": 2}
