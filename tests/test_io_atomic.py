"""원자적 쓰기 (#35) — 쓰는 도중 끊겨도 원래 파일이 그대로 남는다.

사람 대장(`rejections.yaml`·증거 처리 대장)과 상태 파일(`last_run.json`)이 제자리 `write_text`
로 쓰이면, 끊긴 쓰기가 행이 적은 채로 파싱되는 잘린 파일을 남긴다 — 그 판을 "이전" 으로 삼는
append-only 검사는 사라진 행을 보지 못한다 (`CLAUDE.md` §2·§6). 끊김은 `os.replace`(교체 직전)와
`os.fsync`(임시 파일을 다 쓴 직후)에 예외를 넣어 흉내 낸다.
"""

from __future__ import annotations

import ast
import os
from datetime import date
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

import msa
from conftest import make_thesis
from msa.io import atomic_write_text, dump_json, dump_yaml, write_snapshot
from msa.ops import resolutions as res
from msa.ops.journal import JournalImmutable, RejectRecord, write_record
from msa.ops.state_files import Rejection, load_rejections, save_rejections
from msa.thesis import AXES
from msa.vendor.scheduler import LastRunStore


class _Crash(Exception):
    """쓰기 도중의 Ctrl-C·OOM·전원 차단 대역."""


def _boom(*_a: Any, **_k: Any) -> None:
    raise _Crash("쓰기 도중 끊김")


def _leftovers(d: Path) -> list[str]:
    return sorted(p.name for p in d.iterdir() if p.name.endswith(".tmp"))


# ---------------------------------------------------------------------------
# atomic_write_text 자체
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("hook", ["replace", "fsync"])
def test_atomic_write_keeps_original_when_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hook: str
) -> None:
    p = tmp_path / "ledger.yaml"
    p.write_text("rows:\n- a\n- b\n", encoding="utf-8")
    monkeypatch.setattr(os, hook, _boom)
    with pytest.raises(_Crash):
        atomic_write_text(p, "rows:\n- a\n- b\n- c\n")
    assert p.read_text(encoding="utf-8") == "rows:\n- a\n- b\n"
    assert _leftovers(tmp_path) == []


def test_atomic_write_replaces_and_creates_parents(tmp_path: Path) -> None:
    p = tmp_path / "a" / "b" / "x.txt"
    assert atomic_write_text(p, "하나\n") == p
    atomic_write_text(p, "둘\n")
    assert p.read_text(encoding="utf-8") == "둘\n"
    assert _leftovers(p.parent) == []


def test_atomic_write_exclusive_never_overwrites(tmp_path: Path) -> None:
    p = tmp_path / "entry.md"
    atomic_write_text(p, "첫 판\n", exclusive=True)
    with pytest.raises(FileExistsError):
        atomic_write_text(p, "덮어쓰기\n", exclusive=True)
    assert p.read_text(encoding="utf-8") == "첫 판\n"
    assert _leftovers(tmp_path) == []


def test_snapshot_csv_bytes_match_to_csv_path(tmp_path: Path) -> None:
    """`msa ops reproduce` 가 바이트로 대조한다 — 원자적 쓰기로 바꿔도 CSV 바이트는 같다."""
    df = pd.DataFrame({"테마": ["우라늄", "석탄"], "score": [0.5, 1 / 3]}, index=["a", "b"])
    df.to_csv(tmp_path / "direct.csv")
    d = write_snapshot(tmp_path / "snap", frames={"scoreboard.csv": df})
    assert (d / "scoreboard.csv").read_bytes() == (tmp_path / "direct.csv").read_bytes()


def test_dump_helpers_keep_original_when_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    j = dump_json(tmp_path / "m.json", {"a": 1})
    y = dump_yaml(tmp_path / "m.yaml", {"a": 1})
    t = write_snapshot(tmp_path / "snap", texts={"r.txt": "원본\n"}) / "r.txt"
    before = {q: q.read_bytes() for q in (j, y, t)}
    monkeypatch.setattr(os, "replace", _boom)
    for call in (
        lambda: dump_json(j, {"a": 2}),
        lambda: dump_yaml(y, {"a": 2}),
        lambda: write_snapshot(tmp_path / "snap", texts={"r.txt": "새것\n"}),
    ):
        with pytest.raises(_Crash):
            call()
    assert {q: q.read_bytes() for q in before} == before


# ---------------------------------------------------------------------------
# 이슈가 꼽은 쓰기 자리 — 끊겨도 원래 대장이 남는다
# ---------------------------------------------------------------------------


def _rej(theme: str, d: str) -> Rejection:
    return Rejection(
        theme=theme,
        rejected_at=date.fromisoformat(d),
        path="conf_floor",
        reason="c=0.2",
        cycle_confidence=0.2,
        scoreboard_rank=9,
        journal=f"journal/{d}-{theme}-reject.md",
        scan=f"state/scans/{d}",
    )


def test_save_rejections_interrupted_keeps_every_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = tmp_path / "rejections.yaml"
    rows = [_rej("coal", "2026-07-01"), _rej("steel", "2026-07-01")]
    save_rejections(p, rows)
    before = p.read_bytes()
    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(_Crash):
        save_rejections(p, [*rows, _rej("uranium", "2026-08-01")])
    assert p.read_bytes() == before
    assert len(load_rejections(p)) == 2
    assert _leftovers(tmp_path) == []


def test_resolutions_append_interrupted_keeps_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    e = res.Resolution(evidence_id=1, resolved_by="human", date="2026-08-30", verdict="confirmed")
    p = res.append(tmp_path, "managed_care", e)
    before = p.read_bytes()
    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(_Crash):
        res.append(tmp_path, "managed_care", res.Resolution(2, "human", "2026-08-31", "confirmed"))
    assert p.read_bytes() == before
    assert _leftovers(p.parent) == []


def test_last_run_interrupted_keeps_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = LastRunStore(tmp_path / "last_run.json")
    store.set_meta("daily", "2026-08-01T00:00:00")
    before = store.path.read_bytes()
    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(_Crash):
        store.set_meta("daily", "2026-08-02T00:00:00")
    assert store.path.read_bytes() == before
    assert store.get_meta("daily") == "2026-08-01T00:00:00"


def _reject_rec(theme: str = "coal") -> RejectRecord:
    return RejectRecord(
        date=date(2026, 8, 1),
        theme=theme,
        path="conf_floor",
        axis_verdicts={a: "cycle" for a in AXES},
        cycle_confidence=0.2,
        scoreboard_rank=9,
        scan="state/scans/2026-08-01",
        reason="c=0.2",
        thesis=make_thesis(theme_id=theme),
    )


def test_write_record_interrupted_leaves_no_partial_entry_and_rerun_completes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """스냅샷은 썼고 마크다운을 쓰다 끊긴 경우 — 재실행이 같은 스냅샷을 받아들이고 항목을 쓴다."""
    jdir = tmp_path / "journal"
    rec = _reject_rec()
    real_fsync = os.fsync
    calls = {"n": 0}

    def fsync_crash_on_second(fd: int) -> None:
        calls["n"] += 1
        if calls["n"] == 2:  # 첫째는 스냅샷, 둘째는 마크다운
            raise _Crash("마크다운 쓰는 중 끊김")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fsync_crash_on_second)
    with pytest.raises(_Crash):
        write_record(rec, jdir)
    monkeypatch.setattr(os, "fsync", real_fsync)
    md = jdir / "2026-08-01-coal-reject.md"
    snap = jdir / "2026-08-01-coal-reject.thesis.yaml"
    assert not md.exists() and snap.exists()
    assert _leftovers(jdir) == []
    snap_before = snap.read_bytes()

    w = write_record(rec, jdir)  # 재실행 — 고아 스냅샷이 같은 바이트면 그대로 쓴다
    assert w.markdown == md and md.exists()
    assert snap.read_bytes() == snap_before
    with pytest.raises(JournalImmutable):
        write_record(rec, jdir)


def test_write_record_refuses_orphan_snapshot_with_different_bytes(tmp_path: Path) -> None:
    jdir = tmp_path / "journal"
    jdir.mkdir()
    snap = jdir / "2026-08-01-coal-reject.thesis.yaml"
    snap.write_text("theme_id: coal\nother: 1\n", encoding="utf-8")
    with pytest.raises(JournalImmutable):
        write_record(_reject_rec(), jdir)
    assert snap.read_text(encoding="utf-8") == "theme_id: coal\nother: 1\n"
    assert not (jdir / "2026-08-01-coal-reject.md").exists()


# ---------------------------------------------------------------------------
# 가드 — 사람 대장·상태 파일 쓰기 자리에 제자리 쓰기가 다시 생기지 않는다
# ---------------------------------------------------------------------------

#: 원자적 쓰기만 써야 하는 모듈 → 제자리 쓰기를 허용하는 함수(근거를 적는다).
_GUARDED: dict[str, frozenset[str]] = {
    "io.py": frozenset(),
    "ops/state_files.py": frozenset(),
    "ops/resolutions.py": frozenset(),
    "ops/ingest.py": frozenset(),
    "vendor/scheduler.py": frozenset(),
    # git 훅 설치 — 상태 파일이 아니고, 셔뱅 줄바꿈(`newline="\n"`)과 실행 비트가 필요하다
    "ops/journal.py": frozenset({"install_hook"}),
}
_IN_PLACE = {"write_text", "write_bytes", "to_csv", "to_parquet"}


def _in_place_writes(src: Path) -> list[tuple[str, int, str]]:
    tree = ast.parse(src.read_text(encoding="utf-8"))
    out: list[tuple[str, int, str]] = []

    def visit(node: ast.AST, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            is_def = isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef)
            name = child.name if is_def else func
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr in _IN_PLACE
                and (child.args or child.keywords or child.func.attr != "to_csv")
            ):
                out.append((func, child.lineno, child.func.attr))
            visit(child, name)

    visit(tree, "<module>")
    return out


@pytest.mark.parametrize("rel", sorted(_GUARDED))
def test_ledger_and_state_writers_do_not_write_in_place(rel: str) -> None:
    src = Path(msa.__file__).parent / rel
    bad = [w for w in _in_place_writes(src) if w[0] not in _GUARDED[rel]]
    assert bad == [], f"{rel}: 제자리 쓰기 — msa.io.atomic_write_text 를 거쳐라: {bad}"


def test_guard_sees_in_place_writes() -> None:
    """가드가 실제로 잡는지 — 빈 결과가 '검사 안 함' 이 아니라는 확인."""
    found = _in_place_writes(Path(msa.__file__).parent / "ops" / "journal.py")
    assert any(f == "install_hook" and a == "write_text" for f, _, a in found)
