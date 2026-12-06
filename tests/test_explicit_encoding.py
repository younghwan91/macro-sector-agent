"""텍스트 파일·하위 프로세스 입출력은 인코딩을 명시한다 (#19).

인코딩을 빼면 파이썬은 로캘 인코딩을 쓴다 — Linux 에서는 UTF-8 이라 아무 일도 없고, Windows 에서는
cp1252 라서 한국어 YAML·리포트·저널을 읽고 쓰다가 죽는다. 2026-12-06 windows-latest CI 에서 이것으로
테스트 15개가 깨졌다. ruff `PLW1514` 도 켜 두었지만 타입을 추론할 수 있는 호출만 본다
(`x.read_text()` 의 `x` 가 주석 없는 변수면 놓친다) — 그래서 이름만으로 보는 이 검사를 둔다.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_FILE_CALLS = {"read_text", "write_text", "open"}
# `.open` 이지만 텍스트 파일이 아닌 것 — zip 멤버, DuckDB 연결 등.
_NOT_TEXT_FILE_OWNERS = {"zf", "zipfile", "tarfile", "gzip", "duckdb", "webbrowser", "os"}
_SUBPROCESS_CALLS = {"run", "check_output", "Popen"}


def _const_str(node: ast.expr | None) -> str | None:
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _is_binary_open(call: ast.Call) -> bool:
    mode: ast.expr | None = None
    if isinstance(call.func, ast.Name) and len(call.args) > 1:  # open(path, mode)
        mode = call.args[1]
    elif isinstance(call.func, ast.Attribute) and call.func.attr == "open" and call.args:
        mode = call.args[0]  # Path.open(mode)
    for kw in call.keywords:
        if kw.arg == "mode":
            mode = kw.value
    m = _const_str(mode)
    return m is not None and "b" in m


def _has_kw(call: ast.Call, name: str) -> bool:
    # `**kwargs` 로 넘기면 알 수 없다 — 그건 통과시킨다.
    return any(k.arg == name or k.arg is None for k in call.keywords)


def _truthy_kw(call: ast.Call, name: str) -> bool:
    return any(
        k.arg == name and isinstance(k.value, ast.Constant) and k.value.value is True
        for k in call.keywords
    )


def offenders(source: str) -> list[tuple[int, str]]:
    """인코딩 없이 텍스트를 읽고 쓰는 호출의 (줄, 코드)."""
    out: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
        if name in _FILE_CALLS:
            if (
                name == "open"
                and isinstance(f, ast.Attribute)
                and isinstance(f.value, ast.Name)
                and f.value.id in _NOT_TEXT_FILE_OWNERS
            ):
                continue
            if _has_kw(node, "encoding") or _is_binary_open(node):
                continue
        elif name in _SUBPROCESS_CALLS:
            text_mode = _truthy_kw(node, "text") or _truthy_kw(node, "universal_newlines")
            if not text_mode or _has_kw(node, "encoding"):
                continue
        else:
            continue
        out.append((node.lineno, ast.unparse(node)[:100]))
    return out


def test_all_text_io_names_an_encoding() -> None:
    files = sorted(p for d in ("src", "tests", "scripts") for p in (ROOT / d).rglob("*.py"))
    assert len(files) > 100  # 검사기가 0개 파일을 보고 통과하지 않게
    bad = [
        f"{p.relative_to(ROOT).as_posix()}:{line}: {code}"
        for p in files
        for line, code in offenders(p.read_text(encoding="utf-8"))
    ]
    assert not bad, 'encoding="utf-8" 이 없다 (Windows 에서 cp1252 로 읽고 쓴다):\n' + "\n".join(
        bad
    )


@pytest.mark.parametrize(
    ("src", "n"),
    [
        ("p.read_text()", 1),
        ("p.write_text(s)", 1),
        ("open(p)", 1),
        ("open(p, 'w')", 1),
        ("p.open('a+')", 1),
        ("subprocess.run(a, text=True)", 1),
        ("subprocess.run(a, capture_output=True, universal_newlines=True)", 1),
        ("p.read_text(encoding='utf-8')", 0),
        ("open(p, 'rb')", 0),
        ("p.open(mode='wb')", 0),
        ("p.read_bytes()", 0),
        ("zf.open(name)", 0),
        ("subprocess.run(a)", 0),
        ("subprocess.run(a, text=True, encoding='utf-8')", 0),
        ("p.write_text(s, **kw)", 0),
    ],
)
def test_offenders_detection(src: str, n: int) -> None:
    assert len(offenders(src)) == n
