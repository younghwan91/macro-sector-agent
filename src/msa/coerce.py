"""느슨한 입력(CSV 셀·YAML 값·pandas 셀) → 선택적 스칼라.

`l3/contracts._f/_i/_b/_s`·`l5/inputs._opt_float/_opt_bool`·`ops/state_files._d` 가 같은 일을
조금씩 다른 꼴로 하고 있었다. 여기 것은 **"모르면 None"** 이 기본이고, 틀린 값을 거부해야 하는
호출자는 `require()` 로 빈 값을 예외로 바꾼다 (빈 값과 틀린 값은 다른 일이다).

`NA_TOKENS` 는 l5 가 CSV 에서 결측으로 치던 문자열 집합이다 — 값을 바꾸지 않았다.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import date, datetime
from typing import Any

import pandas as pd

#: 결측으로 읽는 문자열 (소문자 비교). `l5/inputs._opt_float` 의 집합 그대로.
NA_TOKENS: frozenset[str] = frozenset({"", "na", "nan", "none", "null", "—"})

_TRUE = frozenset({"true", "1", "1.0", "yes", "y"})
_FALSE = frozenset({"false", "0", "0.0", "no", "n", ""})


def _is_nan(v: Any) -> bool:
    """NaN 계열 결측 — `float("nan")` 뿐 아니라 `pd.NaT`·`pd.NA`·numpy NaN 도 포함한다.

    스칼라만 본다. 배열류에 `pd.isna` 를 걸면 배열이 돌아와 `if` 가 터진다.

    Args:
        v: 아무 값. None·문자열·bytes·bool·int 는 결측이 아니다.

    Returns:
        NaN 계열 스칼라면 True.
    """
    if isinstance(v, float):
        return math.isnan(v)
    if v is None or isinstance(v, str | bytes | bool | int):
        return False
    return bool(pd.api.types.is_scalar(v) and pd.isna(v))


def opt_str(v: Any) -> str | None:
    """None/NaN/공백 → None, 아니면 `str(v).strip()`.

    Args:
        v: 느슨한 입력 값.

    Returns:
        앞뒤 공백을 지운 문자열, 비면 None.
    """
    if v is None or _is_nan(v):
        return None
    s = str(v).strip()
    return s or None


def opt_float(v: Any) -> float | None:
    """`float(v)` 가 되면 그 값(NaN 은 None), 아니면 None. `NA_TOKENS` 문자열도 None.

    Args:
        v: 느슨한 입력 값 (숫자·문자열·pandas 셀).

    Returns:
        실수 값, 결측이거나 변환할 수 없으면 None.
    """
    if v is None or _is_nan(v):
        return None
    if isinstance(v, str) and v.strip().lower() in NA_TOKENS:
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def opt_int(v: Any) -> int | None:
    """`opt_float` 로 읽은 뒤 `int()` 로 자른다 (소수부는 버린다).

    Args:
        v: 느슨한 입력 값.

    Returns:
        정수 값, 결측이거나 변환할 수 없으면 None.
    """
    x = opt_float(v)
    return None if x is None else int(x)


def opt_bool(v: Any) -> bool | None:
    """true/1/yes/y · false/0/no/n/"" 문자열과 bool/숫자를 받는다. 모르는 문자열은 None.

    Args:
        v: 느슨한 입력 값. 문자열이 아닌 값은 `bool(v)` 로 읽는다.

    Returns:
        불리언 값, 결측이거나 모르는 문자열이면 None.
    """
    if v is None or _is_nan(v):
        return None
    if isinstance(v, str):
        s = v.strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
        return None
    return bool(v)


def opt_date(v: Any, formats: Sequence[str] = ("%Y-%m-%d",)) -> date | None:
    """`date` 는 그대로(`datetime`·`Timestamp` 은 `.date()`), 문자열은 `formats` 순서로 시도.

    실패/빈 값이면 None.

    Args:
        v: 날짜류 값 또는 문자열.
        formats: `strptime` 포맷. 앞에서부터 시도한다.

    Returns:
        `date`, 결측이거나 어느 포맷에도 맞지 않으면 None.
    """
    if v is None or _is_nan(v):
        return None
    if isinstance(v, datetime):  # datetime·pd.Timestamp 은 date 의 하위형이라 먼저 본다
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    if not s:
        return None
    for fmt in formats:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return None


def require(d: Mapping[str, Any], key: str, ctx: str, exc: type[Exception] = ValueError) -> Any:
    """`d[key]` 가 없거나 비었으면 `exc` (문구는 `ops/state_files._req` 와 같다). 있으면 값.

    빈 값 = 없음 · None · 빈 문자열(공백만인 것 포함) · NaN 계열. 빈 문자열을 통과시키면
    `ticker: ""` 같은 행이 필수 필드를 갖춘 것처럼 지나간다 (`CLAUDE.md` §2).

    Args:
        d: 행·레코드 매핑.
        key: 필수 필드 이름.
        ctx: 오류 문구 앞에 붙일 위치 설명 (파일·행).
        exc: 던질 예외 형. 기본 `ValueError`.

    Returns:
        `d[key]` 값 (변환하지 않는다).

    Raises:
        Exception: `key` 가 없거나 값이 비었을 때 — 형은 `exc`.
    """
    if key not in d:
        raise exc(f"{ctx}: 필수 필드 없음 `{key}`")
    v = d[key]
    if v is None or _is_nan(v) or (isinstance(v, str) and not v.strip()):
        raise exc(f"{ctx}: 필수 필드 없음 `{key}`")
    return v
