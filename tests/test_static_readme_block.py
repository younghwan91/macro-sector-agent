"""Small helpers of `msa.ops.readme_block` and marker edge cases of `update_readme`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from msa.ops.readme_block import (
    BEGIN,
    END,
    PULLBACK_MARK,
    TOP_N,
    MarkerMissing,
    _audit_line,
    _concentration_line,
    _fmt_money,
    _pullbacks,
    _sector_line,
    _triage_order,
    _verdict_rows,
    update_readme,
)

# ---------------------------------------------------------------- _fmt_money


@pytest.mark.parametrize(
    ("v", "want"),
    [
        (None, "—"),
        ("abc", "—"),
        (1.5e12, "$1.5T"),
        (2.5e9, "$2.5B"),
        (1e6, "$1.0M"),
        ("3000000", "$3.0M"),
        (-2e6, "$-2.0M"),
        (1000, "$1.0K"),
        (999, "$999"),
        (100, "$100"),
        (12.5, "$12.50"),
        (0, "$0.00"),
    ],
)
def test_fmt_money_units_and_small_values(v: Any, want: str) -> None:
    assert _fmt_money(v) == want


# ---------------------------------------------------------------- update_readme markers


def test_end_marker_before_begin_is_refused_and_file_untouched(tmp_path: Path) -> None:
    p = tmp_path / "README.md"
    text = f"head\n{END}\nmid\n{BEGIN}\ntail\n"
    p.write_text(text, encoding="utf-8")
    with pytest.raises(MarkerMissing):
        update_readme(p, f"{BEGIN}\nnew\n{END}")
    assert p.read_text(encoding="utf-8") == text


def test_only_begin_marker_is_refused(tmp_path: Path) -> None:
    p = tmp_path / "README.md"
    p.write_text(f"head\n{BEGIN}\n", encoding="utf-8")
    with pytest.raises(MarkerMissing):
        update_readme(str(p), "x")


def test_update_keeps_text_outside_markers_byte_for_byte(tmp_path: Path) -> None:
    p = tmp_path / "README.md"
    p.write_text(f"전\n{BEGIN}\nold\n{END}\n후\n", encoding="utf-8")
    assert update_readme(p, f"{BEGIN}\nnew\n{END}") is True
    assert p.read_text(encoding="utf-8") == f"전\n{BEGIN}\nnew\n{END}\n후\n"


# ---------------------------------------------------------------- _triage_order


def test_triage_order_skips_null_scores_and_stringifies_tickers() -> None:
    digest = {
        "triage": {
            "rows": [
                {"ticker": "A", "triage": 0.5},
                {"ticker": "B", "triage": None},
                {"ticker": 7, "triage": "0.25"},
            ]
        }
    }
    assert _triage_order(digest) == {"A": 0.5, "7": 0.25}


@pytest.mark.parametrize("digest", [{}, {"triage": None}, {"triage": {"rows": None}}])
def test_triage_order_absent_block_is_empty(digest: dict[str, Any]) -> None:
    assert _triage_order(digest) == {}


# ---------------------------------------------------------------- _pullbacks


def _themes() -> list[dict[str, Any]]:
    ok = {
        "theme": "ok",
        "thesis": {"portfolio_eligible": True},
        "picks": [
            {"ticker": "A", "from_52w_high": PULLBACK_MARK},  # exactly at the mark
            {"ticker": "B", "from_52w_high": PULLBACK_MARK + 0.001},
            {"ticker": "C", "from_52w_high": "x"},
            {"ticker": "D", "from_52w_high": -0.30},
            {"ticker": "E"},
        ],
    }
    no = {
        "theme": "no",
        "thesis": {"portfolio_eligible": False},
        "picks": [{"ticker": "F", "from_52w_high": -0.5}],
    }
    return [ok, no]


def test_pullback_mark_is_inclusive_and_needs_a_number() -> None:
    got = _pullbacks(_themes())
    assert [d["ticker"] for d in got] == ["D", "A"]  # deepest first without triage
    assert {d["theme"] for d in got} == {"ok"}


def test_pullbacks_with_triage_put_unscored_tickers_last() -> None:
    got = _pullbacks(_themes(), order={"A": 0.9})
    assert [d["ticker"] for d in got] == ["A", "D"]


# ---------------------------------------------------------------- one-line summaries


def test_concentration_line_reads_only_concentration_kinds_in_partition_one() -> None:
    other = {
        "risk": {
            "partitions": {
                "I-A": {"warnings": [{"kind": "liquidity", "text": "x — y"}]},
                "II": {"warnings": [{"kind": "theme_concentration", "text": "z — w"}]},
            }
        }
    }
    assert _concentration_line(other) == ""
    hit = {
        "risk": {
            "partitions": {
                "I-B": {"warnings": [{"kind": "cluster_concentration", "text": "Two — rest"}]}
            }
        }
    }
    assert _concentration_line(hit) == " ⚠ **Two — 사실상 한 베팅이다.**"


def test_sector_line_variants() -> None:
    assert _sector_line({}) == ""
    assert _sector_line({"sector": {"headline": "", "cleared": ["a"]}}) == ""
    cleared = _sector_line({"sector": {"headline": "H", "cleared": ["a", "b"]}})
    assert cleared == " ✅ **여섯 관문을 전부 통과한 섹터: `a` · `b`.**"
    assert _sector_line({"sector": {"headline": "H", "cleared": []}}) == " H"


def test_audit_line_is_empty_without_audit_or_checked_items() -> None:
    assert _audit_line({}) == ""
    zero = {"evidence_audit": {"t": {"counts": {"partial": 1}, "checked": 0}}}
    assert _audit_line(zero) == ""


# ---------------------------------------------------------------- _verdict_rows


def test_verdict_row_with_non_numeric_confidence_and_list_flags() -> None:
    t = {
        "rank": 2,
        "theme": "x",
        "score": 1,
        "thesis": {"found": True, "cycle_confidence": "high", "portfolio_eligible": False},
        "picks": [],
        "eligible_tickers": [],
        "flags": ["a", "b"],
    }
    assert _verdict_rows([t]) == ["| 2 | `x` | 1.00 | 편입 불가 · ? | 0 | a, b |"]


def test_verdict_row_for_an_empty_theme_uses_placeholders() -> None:
    assert _verdict_rows([{}]) == ["| — | `?` | — | **판별 안 함** | — | — |"]


def test_verdict_row_picks_error_is_unknown_not_zero() -> None:
    t = {"theme": "x", "picks": [], "eligible_tickers": [], "picks_error": "boom"}
    assert _verdict_rows([t])[0].split(" | ")[4] == "—"


def test_verdict_rows_are_capped_at_top_n() -> None:
    themes = [{"theme": f"t{i}", "rank": i} for i in range(TOP_N + 2)]
    assert len(_verdict_rows(themes)) == TOP_N
