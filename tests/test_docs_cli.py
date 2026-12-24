"""문서와 CLI 의 대조 — 명령·옵션이 바뀌면 레퍼런스가 조용히 낡는다."""

from __future__ import annotations

import re
from typing import Any

import typer.main

from msa.cli import app
from msa.config import REPO_ROOT

REFERENCE = REPO_ROOT / "docs" / "cli-reference.md"


def _commands(cmd: Any, prefix: str = "msa") -> dict[str, Any]:
    if not hasattr(cmd, "commands"):
        return {prefix: cmd}
    out: dict[str, Any] = {}
    for name, sub in cmd.commands.items():
        if not sub.hidden:
            out |= _commands(sub, f"{prefix} {name}")
    return out


def test_every_command_is_in_the_reference() -> None:
    text = REFERENCE.read_text(encoding="utf-8")
    missing = [
        c
        for c in _commands(typer.main.get_command(app))
        if c not in text and " ".join(c.split()[1:]) not in text
    ]
    assert not missing


def test_reference_options_exist() -> None:
    """레퍼런스에 적힌 `--옵션` 은 어느 명령엔가 실제로 있어야 한다."""
    real = {
        o
        for c in _commands(typer.main.get_command(app)).values()
        for p in c.params
        for o in (*p.opts, *p.secondary_opts)
    }
    written = set(
        re.findall(r"(?<![\w-])--[a-z][a-z-]*[a-z]", REFERENCE.read_text(encoding="utf-8"))
    )
    assert written <= real | {"--help"}
