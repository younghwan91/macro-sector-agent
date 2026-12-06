"""`msa.doctor` units without a store: Report.runnable/exit_code, render, single checks."""

from __future__ import annotations

from pathlib import Path

import pytest

from msa.doctor import Check, Report, _check_fred, _check_llm, _check_state, render

BASE = ["msa demo", "uv run python scripts/demo.py", "make check"]
JOURNAL = "msa journal template <type>"


def _rep(store: str, llm: str, fred: str = "missing", state: str = "ok") -> Report:
    return Report(
        checks=(
            Check("state", "state", state, "d"),  # type: ignore[arg-type]
            Check("store", "store", store, "d"),  # type: ignore[arg-type]
            Check("llm", "llm", llm, "d"),  # type: ignore[arg-type]
            Check("fred", "fred", fred, "d"),  # type: ignore[arg-type]
        )
    )


def _cmds(rep: Report) -> list[str]:
    return [cmd for cmd, _ in rep.runnable()]


@pytest.fixture
def no_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- exit_code


@pytest.mark.parametrize(
    ("statuses", "code"),
    [
        (("ok", "ok", "ok", "ok"), 0),
        (("ok", "missing", "missing", "missing"), 0),
        (("ok", "warn", "warn", "ok"), 0),
        (("fail", "ok", "ok", "ok"), 1),
        (("ok", "fail", "missing", "missing"), 1),
    ],
)
def test_only_fail_changes_the_exit_code(statuses: tuple[str, ...], code: int) -> None:
    state, store, llm, fred = statuses
    assert _rep(store, llm, fred, state).exit_code == code


# ---------------------------------------------------------------- runnable


def test_nothing_available_still_offers_demo_and_journal() -> None:
    assert _cmds(_rep("missing", "missing")) == [*BASE, JOURNAL]


def test_failed_store_unlocks_nothing_store_based() -> None:
    cmds = _cmds(_rep("fail", "ok", "ok"))
    assert "msa scan" not in cmds and "msa research <theme>" not in cmds
    assert cmds == [*BASE, "msa data fred-fetch", JOURNAL]


def test_stale_store_still_counts_as_usable() -> None:
    cmds = _cmds(_rep("warn", "ok"))
    assert {"msa scan", "msa run daily", "msa research <theme>", "msa run monthly"} <= set(cmds)


def test_api_key_only_offers_the_anthropic_provider_line() -> None:
    cmds = _cmds(_rep("ok", "warn"))
    assert "msa research <theme> --provider anthropic" in cmds
    assert "msa research <theme>" not in cmds and "msa run monthly" not in cmds


def test_llm_without_store_unlocks_no_research() -> None:
    for llm in ("ok", "warn"):
        cmds = _cmds(_rep("missing", llm))
        assert not any(c.startswith("msa research") for c in cmds), llm


def test_journal_template_is_always_last() -> None:
    for store, llm, fred in [("ok", "ok", "ok"), ("missing", "missing", "missing")]:
        assert _cmds(_rep(store, llm, fred))[-1] == JOURNAL


# ---------------------------------------------------------------- render


def test_render_hides_hints_of_ok_checks_and_shows_the_rest() -> None:
    rep = Report(
        checks=(
            Check("state", "S", "ok", "fine", "HINT-OK"),
            Check("store", "T", "missing", "none", "HINT-MISSING"),
            Check("llm", "L", "warn", "cli", None),
            Check("fred", "F", "fail", "broken", "HINT-FAIL"),
        )
    )
    out = render(rep)
    assert "HINT-OK" not in out
    assert "        → HINT-MISSING" in out and "        → HINT-FAIL" in out
    assert "[없음] T: none" in out and "[경고] L: cli" in out and "[오류] F: broken" in out
    assert "[ok]   S: fine" in out  # doctor.py `_MARK["ok"]` is padded to 6 chars


def test_render_aligns_command_column() -> None:
    lines = render(_rep("missing", "missing")).splitlines()
    width = max(len(c) for c in [*BASE, JOURNAL])
    demo = next(ln for ln in lines if ln.startswith("  msa demo"))
    assert demo.startswith("  " + "msa demo".ljust(width) + "  ")


# ---------------------------------------------------------------- single checks


def test_llm_auth_token_alone_is_a_warning(
    monkeypatch: pytest.MonkeyPatch, no_llm_env: None
) -> None:
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "t")
    assert _check_llm(lambda _n: None).status == "warn"


def test_llm_nothing_is_missing(no_llm_env: None) -> None:
    c = _check_llm(lambda _n: None)
    assert c.status == "missing" and c.hint is not None


def test_llm_cli_wins_over_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    c = _check_llm(lambda n: f"/opt/bin/{n}")
    assert c.status == "ok" and "/opt/bin/claude" in c.detail


def test_blank_fred_key_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FRED_API_KEY", "   ")
    c = _check_fred()
    assert c.status == "missing" and c.hint is not None and "FRED_API_KEY" in c.hint
    monkeypatch.setenv("FRED_API_KEY", "abc")
    assert _check_fred().status == "ok"


def test_state_that_does_not_exist_yet_is_ok_if_parent_is_writable(tmp_path: Path) -> None:
    c = _check_state(tmp_path / "a" / "b")
    assert c.status == "ok"
    assert c.detail.endswith("(첫 실행 때 만들어진다)")


def test_existing_state_detail_is_just_the_path(tmp_path: Path) -> None:
    c = _check_state(tmp_path)
    assert c.status == "ok" and c.detail == str(tmp_path)
