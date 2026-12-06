"""`ensure_utf8_stdio` — 한국어 출력이 로캘 코드페이지에서 죽지 않는다 (#19)."""

from __future__ import annotations

import io
import sys

import pytest

from msa.console import ensure_utf8_stdio


def _stream(encoding: str) -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(), encoding=encoding)


def test_cp1252_pipe_switches_to_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    """영문 Windows 에서 파이프로 갈 때의 stdout — 바꾸지 않으면 한국어에서 죽는다."""
    out, err = _stream("cp1252"), _stream("cp1252")
    with pytest.raises(UnicodeEncodeError):
        out.write("환경 점검")
    out = _stream("cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    ensure_utf8_stdio()

    out.write("환경 점검 · ≥ →")
    out.flush()
    assert out.buffer.getvalue().decode("utf-8") == "환경 점검 · ≥ →"  # type: ignore[attr-defined]
    assert err.encoding == "utf-8"


def test_cp949_also_switches(monkeypatch: pytest.MonkeyPatch) -> None:
    """한국어 Windows 의 cp949 는 한글은 쓰지만 리포트의 줄표 `—` 를 못 쓴다."""
    with pytest.raises(UnicodeEncodeError):
        _stream("cp949").write("판정 — 편입 가능")
    out = _stream("cp949")
    monkeypatch.setattr(sys, "stdout", out)
    ensure_utf8_stdio()
    assert out.encoding == "utf-8"


def test_utf8_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    out = _stream("UTF-8")
    monkeypatch.setattr(sys, "stdout", out)
    ensure_utf8_stdio()
    assert out.encoding == "UTF-8"


def test_non_textiowrapper_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    """pytest 캡처·CliRunner 처럼 TextIOWrapper 가 아닌 스트림은 그대로 둔다."""
    buf = io.StringIO()
    monkeypatch.setattr(sys, "stdout", buf)
    ensure_utf8_stdio()
    assert sys.stdout is buf
