"""`msa doctor` — 처음 온 사람이 무엇을 돌릴 수 있는지 한 번에 알려준다.

각 테스트는 실제 파일(임시 DuckDB·임시 state 디렉터리)과 실제 환경변수로 돈다.
바꿔 끼우는 것은 `claude` 실행 파일 탐색(`which`)과 오늘 날짜뿐이다.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest
from typer.testing import CliRunner

from msa.data.store import KNOWN_TABLES
from msa.doctor import STORE_LAG_WARN_DAYS, diagnose

TODAY = date(2026, 12, 7)


def _make_store(path: Path, end: date) -> Path:
    """`Store` 가 여는 최소 스토어 — 기대 테이블이 전부 있고 `prices` 에 한 행."""
    con = duckdb.connect(str(path))
    for t in KNOWN_TABLES:
        if t == "prices":
            con.execute("create table prices (ticker varchar, date date, close double)")
            con.execute("insert into prices values ('SPY', ?, 1.0)", [end])
        else:
            con.execute(f"create table {t} (dummy integer)")
    con.close()
    return path


def _found(_name: str) -> str | None:
    return "/usr/local/bin/claude"


def _not_found(_name: str) -> str | None:
    return None


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """스토어 경로·state 를 임시 디렉터리로, 키는 비운 상태에서 시작한다."""
    monkeypatch.setenv("MSA_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("MSA_DUCKDB", str(tmp_path / "store.duckdb"))
    for k in ("FRED_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    return tmp_path


def _status(rep: object, key: str) -> str:
    return next(c.status for c in rep.checks if c.key == key)  # type: ignore[attr-defined]


def _commands(rep: object) -> set[str]:
    return {cmd for cmd, _ in rep.runnable()}  # type: ignore[attr-defined]


def test_everything_present_unlocks_whole_pipeline(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_store(env / "store.duckdb", TODAY - timedelta(days=1))
    monkeypatch.setenv("FRED_API_KEY", "x")
    rep = diagnose(today=TODAY, which=_found)
    assert {c.key: c.status for c in rep.checks} == {
        "state": "ok",
        "store": "ok",
        "llm": "ok",
        "fred": "ok",
    }
    assert rep.exit_code == 0
    assert {"msa scan", "msa run daily", "msa research <theme>", "msa data fred-fetch"} <= (
        _commands(rep)
    )


def test_no_store_is_missing_not_failure_and_offers_demo(env: Path) -> None:
    """스토어가 없는 것은 처음 온 사람의 정상 상태다 — 오류(종료코드 1)가 아니다."""
    rep = diagnose(today=TODAY, which=_not_found)
    assert _status(rep, "store") == "missing"
    assert rep.exit_code == 0
    cmds = _commands(rep)
    assert "msa demo" in cmds
    assert "msa scan" not in cmds
    assert "msa research <theme>" not in cmds


def test_stale_store_warns_with_age(env: Path) -> None:
    end = TODAY - timedelta(days=STORE_LAG_WARN_DAYS + 1)
    _make_store(env / "store.duckdb", end)
    rep = diagnose(today=TODAY, which=_not_found)
    store = next(c for c in rep.checks if c.key == "store")
    assert store.status == "warn"
    assert str(end) in store.detail
    assert f"{STORE_LAG_WARN_DAYS + 1}일" in store.detail
    assert "msa scan" in _commands(rep)  # 뒤처져도 돌릴 수는 있다


def test_store_at_lag_limit_is_ok(env: Path) -> None:
    _make_store(env / "store.duckdb", TODAY - timedelta(days=STORE_LAG_WARN_DAYS))
    assert _status(diagnose(today=TODAY, which=_not_found), "store") == "ok"


def test_store_without_expected_tables_fails(env: Path) -> None:
    con = duckdb.connect(str(env / "store.duckdb"))
    con.execute("create table prices (ticker varchar, date date, close double)")
    con.close()
    rep = diagnose(today=TODAY, which=_not_found)
    assert _status(rep, "store") == "fail"
    assert rep.exit_code == 1
    assert "msa scan" not in _commands(rep)


def test_store_file_that_is_not_duckdb_fails(env: Path) -> None:
    (env / "store.duckdb").write_text("not a database", encoding="utf-8")
    rep = diagnose(today=TODAY, which=_not_found)
    assert _status(rep, "store") == "fail"
    assert rep.exit_code == 1


def test_no_claude_cli_blocks_research_but_not_scan(env: Path) -> None:
    _make_store(env / "store.duckdb", TODAY)
    rep = diagnose(today=TODAY, which=_not_found)
    assert _status(rep, "llm") == "missing"
    cmds = _commands(rep)
    assert "msa scan" in cmds
    assert not any(c.startswith("msa research") for c in cmds)
    assert "msa run monthly" not in cmds


def test_api_key_without_cli_allows_research_via_anthropic(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_store(env / "store.duckdb", TODAY)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    rep = diagnose(today=TODAY, which=_not_found)
    assert _status(rep, "llm") == "warn"
    assert "msa research <theme> --provider anthropic" in _commands(rep)


def test_missing_fred_key_is_reported(env: Path) -> None:
    rep = diagnose(today=TODAY, which=_not_found)
    fred = next(c for c in rep.checks if c.key == "fred")
    assert fred.status == "missing"
    assert fred.hint is not None and "fred.stlouisfed.org" in fred.hint
    assert "msa data fred-fetch" not in _commands(rep)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="POSIX 권한으로만 재현된다")
def test_unwritable_state_fails(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    locked = env / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        monkeypatch.setenv("MSA_STATE", str(locked / "state"))
        rep = diagnose(today=TODAY, which=_not_found)
        assert _status(rep, "state") == "fail"
        assert rep.exit_code == 1
    finally:
        locked.chmod(0o700)


def test_cli_exit_code_follows_report(env: Path) -> None:
    from msa.cli import app

    runner = CliRunner()
    ok = runner.invoke(app, ["doctor"])
    assert ok.exit_code == 0, ok.output
    assert "msa demo" in ok.output

    (env / "store.duckdb").write_text("not a database", encoding="utf-8")
    bad = runner.invoke(app, ["doctor"])
    assert bad.exit_code == 1


def test_declared_store_source_is_shown(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """합성·무료 스토어를 Sharadar 스토어로 착각하지 않게 출처를 함께 보여 준다 (docs/28 §3.6)."""
    from msa.demo import build_store

    db, _ = build_store(env / "demo")
    monkeypatch.setenv("MSA_DUCKDB", str(db))
    store = next(c for c in diagnose(today=TODAY, which=_not_found).checks if c.key == "store")
    assert "스토어 출처: synthetic" in store.detail


@pytest.mark.parametrize(
    "windows,expected",
    [
        (False, "export FRED_API_KEY=..."),
        (True, '$env:FRED_API_KEY = "..."'),  # PowerShell — Windows 빠른 시작의 셸
    ],
)
def test_fred_hint_uses_the_shell_syntax_of_this_os(
    env: Path, monkeypatch: pytest.MonkeyPatch, windows: bool, expected: str
) -> None:
    """`export` 는 PowerShell 에서 명령을 못 찾는다 — Windows 에선 `$env:` 로 안내한다."""
    import msa.doctor

    monkeypatch.setattr(msa.doctor, "_WINDOWS", windows)
    rep = diagnose(today=TODAY, which=_not_found)
    fred = next(c for c in rep.checks if c.key == "fred")
    assert fred.hint is not None
    assert fred.hint.endswith(expected)
    other = "export " if windows else "$env:"
    assert other not in msa.doctor.render(rep)
