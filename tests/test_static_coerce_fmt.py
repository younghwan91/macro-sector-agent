"""Edge cases for `msa.coerce` and `msa.fmt` not covered by `test_foundation.py`."""

from __future__ import annotations

import math
from datetime import date, datetime

import numpy as np
import pandas as pd
import pytest

from msa import coerce, fmt

# ---------------------------------------------------------------- coerce: NaN-like scalars


@pytest.mark.parametrize("missing", [pd.NaT, pd.NA, np.float64("nan"), float("nan"), None])
def test_nan_like_scalars_are_none_for_every_optional_reader(missing: object) -> None:
    # coerce.py:28-37 `_is_nan` treats pd.NaT / pd.NA / numpy NaN as missing
    assert coerce.opt_str(missing) is None
    assert coerce.opt_float(missing) is None
    assert coerce.opt_int(missing) is None
    assert coerce.opt_bool(missing) is None
    assert coerce.opt_date(missing) is None


def test_opt_float_na_tokens_are_case_and_space_insensitive() -> None:
    for tok in (" NaN ", "None", "NULL", "  ", "na"):
        assert coerce.opt_float(tok) is None, tok


def test_opt_float_keeps_infinity_and_rejects_non_scalars() -> None:
    x = coerce.opt_float("inf")
    assert x is not None and math.isinf(x) and x > 0
    assert coerce.opt_float([1.0]) is None  # float([1.0]) -> TypeError -> None
    assert coerce.opt_float("-0.25") == -0.25


def test_opt_int_truncates_toward_zero() -> None:
    assert coerce.opt_int("2.9") == 2
    assert coerce.opt_int("-2.9") == -2
    assert coerce.opt_int("nan") is None


def test_opt_bool_strings_numbers_and_unknowns() -> None:
    assert coerce.opt_bool(" TRUE ") is True
    assert coerce.opt_bool("y") is True
    assert coerce.opt_bool("1.0") is True
    assert coerce.opt_bool("N") is False
    assert coerce.opt_bool("0.0") is False
    assert coerce.opt_bool("2") is None  # unknown string
    assert coerce.opt_bool(0.0) is False  # non-string -> bool(v)
    assert coerce.opt_bool(2) is True
    assert coerce.opt_bool(False) is False


def test_opt_date_datetime_like_and_bad_strings() -> None:
    assert coerce.opt_date(pd.Timestamp("2026-01-02 15:30")) == date(2026, 1, 2)
    assert coerce.opt_date(datetime(2026, 1, 2, 23, 59)) == date(2026, 1, 2)
    assert coerce.opt_date(" 2026-01-02 ") == date(2026, 1, 2)
    assert coerce.opt_date("   ") is None
    assert coerce.opt_date("2026-13-01") is None
    assert coerce.opt_date(20260102) is None  # "20260102" does not match %Y-%m-%d
    assert coerce.opt_date("20260102", formats=("%Y%m%d",)) == date(2026, 1, 2)


def test_opt_str_converts_non_strings() -> None:
    assert coerce.opt_str(0) == "0"
    assert coerce.opt_str(False) == "False"
    assert coerce.opt_str(" a b ") == "a b"


# ---------------------------------------------------------------- coerce.require


@pytest.mark.parametrize("empty", [None, "", "   ", float("nan"), pd.NaT])
def test_require_refuses_every_kind_of_empty(empty: object) -> None:
    with pytest.raises(ValueError, match="필수 필드 없음"):
        coerce.require({"k": empty}, "k", "ctx")


def test_require_refuses_missing_key_with_default_value_error() -> None:
    with pytest.raises(ValueError, match="ctx: 필수 필드 없음 `k`"):
        coerce.require({}, "k", "ctx")


def test_require_keeps_falsy_but_present_values() -> None:
    # coerce.py:104-110 only None / NaN / blank strings are empty; 0 and False are values
    assert coerce.require({"k": 0}, "k", "ctx") == 0
    assert coerce.require({"k": False}, "k", "ctx") is False
    assert coerce.require({"k": " x "}, "k", "ctx") == " x "


# ---------------------------------------------------------------- fmt.pct / num / ratio


def test_pct_zero_negative_and_string_inputs() -> None:
    assert fmt.pct(0) == "+0.0%"
    assert fmt.pct(-0.05) == "-5.0%"
    assert fmt.pct("0.1") == "+10.0%"
    assert fmt.pct("abc") == "n/a"
    assert fmt.pct(float("nan"), na="—") == "—"


def test_pct_unsigned_variants() -> None:
    assert fmt.pct(0.5, sign=False, nd=0) == "50%"
    assert fmt.pct(-0.25, sign=False) == "-25.0%"


def test_num_width_precision_and_overflow() -> None:
    assert fmt.num(0) == " 0.000"
    assert fmt.num("x") == "   nan"
    assert fmt.num(-1.5, w=8, p=2) == "   -1.50"
    # width is a minimum, not a cap
    assert fmt.num(123456.789, w=6, p=1) == "123456.8"


def test_ratio_missing_non_numeric_and_plain_values() -> None:
    assert fmt.ratio(None) == "n/a"
    assert fmt.ratio(float("nan"), "x") == "n/a"
    assert fmt.ratio("abc") == "abc"  # fmt.py:42-45 non-numeric -> str(x)
    assert fmt.ratio("1.5") == "1.5"
    assert fmt.ratio(3, "x") == "3.0x"
    assert fmt.ratio(-2.0, "x") == "-2.0x"
    assert fmt.ratio(0, "%", digits=0) == "0%"
    assert fmt.ratio(1.26, "x") == "1.3x"
