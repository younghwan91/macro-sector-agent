"""`regime`·`balance`·`stock-notes` 의 `--dry-run` 은 실제 `state/` 에 쓰지 않는다 (#39).

MockProvider 의 합성 판정이 같은 주의 실제 레짐 문서나 테마의 실제 수급 조사를 덮어쓰면
`regime.latest()`·관문 ④ 가 합성 판정을 읽는다 — 실제 판정이 보고 없이 가려진다(CLAUDE.md §2).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from msa.cli import app
from msa.config import REPO_ROOT

runner = CliRunner()

_REAL = "real: true  # 사람이 돌린 실제 조사 — dry-run 이 건드리면 안 된다\n"


def _snapshot(root: Path) -> dict[str, str]:
    """디렉터리 아래 파일 전부의 상대 경로 → 내용."""
    return {
        str(f.relative_to(root)): f.read_text(encoding="utf-8")
        for f in sorted(root.rglob("*"))
        if f.is_file()
    }


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "state"
    root.mkdir()
    shutil.copy(REPO_ROOT / "state" / "themes.yaml", root / "themes.yaml")
    monkeypatch.setenv("MSA_STATE", str(root))
    return root


def test_regime_dry_run_does_not_write_state(state: Path) -> None:
    real = state / "regime" / "2026-W50.yaml"  # 2026-12-07 이 속한 주 — 덮어쓰기 시나리오
    real.parent.mkdir(parents=True)
    real.write_text(_REAL, encoding="utf-8")
    before = _snapshot(state)

    r = runner.invoke(app, ["regime", "--dry-run", "--asof", "2026-12-07"])

    assert r.exit_code == 0, r.output
    assert _snapshot(state) == before
    assert "dry-run" in r.output


def test_regime_dry_run_on_empty_state_creates_nothing(state: Path) -> None:
    r = runner.invoke(app, ["regime", "--dry-run", "--asof", "2026-12-07"])

    assert r.exit_code == 0, r.output
    assert not (state / "regime").exists()


def test_balance_dry_run_does_not_write_state(state: Path) -> None:
    real = state / "balance" / "silver_miners.balance.yaml"
    real.parent.mkdir(parents=True)
    real.write_text(_REAL, encoding="utf-8")
    before = _snapshot(state)

    r = runner.invoke(app, ["balance", "silver_miners", "--dry-run", "--asof", "2026-12-07"])

    assert r.exit_code == 0, r.output
    assert _snapshot(state) == before
    assert "dry-run" in r.output


def test_balance_dry_run_on_empty_state_creates_nothing(state: Path) -> None:
    r = runner.invoke(app, ["balance", "silver_miners", "--dry-run", "--asof", "2026-12-07"])

    assert r.exit_code == 0, r.output
    assert not (state / "balance").exists()


def _seed_digest(state: Path) -> None:
    """구획 I-A 에 두 종목이 있는 다이제스트 — `stock-notes` 가 읽는 최소 모양."""
    day = state / "daily" / "2026-12-07"
    day.mkdir(parents=True)
    rows = [
        {"ticker": "TOP", "theme": "t1", "partition": "I-A", "triage": 0.9},
        {"ticker": "NEW", "theme": "t1", "partition": "I-A", "triage": 0.5},
    ]
    digest = {"asof": "2026-12-07", "triage": {"rows": rows}, "themes": []}
    (day / "digest.json").write_text(json.dumps(digest), encoding="utf-8")


def test_stock_notes_dry_run_does_not_write_state(state: Path) -> None:
    _seed_digest(state)
    real = state / "stock_notes" / "TOP.yaml"
    real.parent.mkdir(parents=True)
    real.write_text(_REAL, encoding="utf-8")
    before = _snapshot(state)

    # --refresh: 노트가 있는 TOP 도 다시 부른다 — 덮어쓰기 시나리오
    r = runner.invoke(app, ["stock-notes", "--dry-run", "--refresh"])

    assert r.exit_code == 0, r.output
    assert _snapshot(state) == before
    assert "dry-run" in r.output


def test_stock_notes_dry_run_on_empty_notes_creates_nothing(state: Path) -> None:
    _seed_digest(state)

    r = runner.invoke(app, ["stock-notes", "--dry-run"])

    assert r.exit_code == 0, r.output
    assert not (state / "stock_notes").exists()
