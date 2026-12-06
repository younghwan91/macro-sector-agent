"""문서 안의 상대 링크가 실제 파일을 가리키는지 확인한다 (#18).

문서끼리 서로를 많이 가리킨다(README → docs/, docs/NN → docs/MM, 이슈 폼 → docs/). 파일 이름이
바뀐 적이 있고, 옛 저장소 경로가 없는 디렉터리로 안내한 적도 있다. 네트워크 없이 도는 검사라
일반 CI job 에 들어간다. 앵커(`#section`) 검증은 범위 밖이다.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# `[text](target)` 와 `![alt](target)`. 뒤의 `"title"` 은 버리고, `<...>` 로 감싼 경로도 받는다.
_INLINE = re.compile(r"!?\[[^\]]*\]\(\s*(<[^>]+>|[^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
# 참조 정의 `[label]: target`
_REFDEF = re.compile(r"^\s{0,3}\[[^\]]+\]:\s+(<[^>]+>|\S+)", re.MULTILINE)
# 코드 블록·인라인 코드 안의 링크 모양 문자열은 링크가 아니다.
_FENCE = re.compile(r"^(```|~~~).*?^\1", re.MULTILINE | re.DOTALL)
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_SCHEME = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
# 저장소 자신의 main 을 가리키는 절대 URL — 이슈 폼처럼 상대 경로를 쓸 수 없는 곳이 쓴다.
_SELF_URL = re.compile(
    r"https://github\.com/younghwan91/macro-sector-agent/(?:blob|tree)/main/([^\s)\"'>#?]+)"
)


def markdown_files(root: Path) -> list[Path]:
    """저장소 루트의 `*.md` 와 `docs/` 아래 `*.md` 전부."""
    return sorted([*root.glob("*.md"), *(root / "docs").rglob("*.md")])


def _strip_code(text: str) -> str:
    return _CODE_SPAN.sub("", _FENCE.sub("", text))


def relative_targets(text: str) -> list[str]:
    """검사할 상대 링크 대상(프래그먼트 제거 전). 외부 URL·mailto·순수 앵커는 뺀다."""
    body = _strip_code(text)
    out: list[str] = []
    for m in [*_INLINE.finditer(body), *_REFDEF.finditer(body)]:
        target = m.group(1).strip("<>")
        if target.startswith("#") or _SCHEME.match(target):
            continue
        out.append(target)
    return out


def broken_links(root: Path) -> list[str]:
    """`파일 → 대상` 형태로 깨진 링크 전부."""
    broken: list[str] = []
    for md in markdown_files(root):
        for target in relative_targets(md.read_text(encoding="utf-8")):
            path = target.split("#", 1)[0].split("?", 1)[0]
            if not path:
                continue
            resolved = (root / path.lstrip("/")) if path.startswith("/") else (md.parent / path)
            if not resolved.exists():
                broken.append(f"{md.relative_to(root).as_posix()} → {target}")
    return broken


def broken_self_urls(root: Path) -> list[str]:
    """이슈 폼·문서가 `github.com/.../blob/main/<path>` 로 가리키는 파일이 있는지."""
    files = [*markdown_files(root), *sorted((root / ".github").rglob("*.yml"))]
    broken: list[str] = []
    for f in files:
        for m in _SELF_URL.finditer(f.read_text(encoding="utf-8")):
            if not (root / m.group(1)).exists():
                broken.append(f"{f.relative_to(root).as_posix()} → {m.group(0)}")
    return broken


def test_relative_links_resolve() -> None:
    broken = broken_links(ROOT)
    assert not broken, "깨진 상대 링크:\n" + "\n".join(broken)


def test_self_urls_resolve() -> None:
    broken = broken_self_urls(ROOT)
    assert not broken, "저장소 main 을 가리키는데 없는 경로:\n" + "\n".join(broken)


def test_checker_sees_markdown_files() -> None:
    """검사기가 조용히 0개 파일을 보면 통과해 버린다 — 실제로 문서를 읽는지 확인한다."""
    files = markdown_files(ROOT)
    assert ROOT / "README.md" in files
    assert any(f.parent.name == "docs" for f in files)
    assert sum(len(relative_targets(f.read_text(encoding="utf-8"))) for f in files) > 50


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("[a](docs/x.md) [b](https://e.com) [c](#top) [d](mailto:a@b)", ["docs/x.md"]),
        ('![img](images/p.png "title")', ["images/p.png"]),
        ("[a](<with space.md>)", ["with space.md"]),
        ("```\n[a](inside-fence.md)\n```\n`[b](inline-code.md)`", []),
        ("[ref]: ../other.md#sec", ["../other.md#sec"]),
    ],
)
def test_relative_targets_parsing(text: str, expected: list[str]) -> None:
    assert relative_targets(text) == expected


def test_detects_renamed_doc(tmp_path: Path) -> None:
    """링크된 문서 이름을 바꾸면 그 링크를 이름으로 짚어 실패한다."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("[b](b.md#x) [img](../img.png)\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("[a](docs/a.md)\n", encoding="utf-8")
    (tmp_path / "docs" / "b.md").write_text("ok\n", encoding="utf-8")
    (tmp_path / "img.png").write_bytes(b"")
    assert broken_links(tmp_path) == []

    (tmp_path / "docs" / "b.md").rename(tmp_path / "docs" / "b2.md")
    assert broken_links(tmp_path) == ["docs/a.md → b.md#x"]


def test_detects_broken_self_url(tmp_path: Path) -> None:
    (tmp_path / ".github").mkdir()
    url = "https://github.com/younghwan91/macro-sector-agent/blob/main/docs/gone.md"
    (tmp_path / ".github" / "form.yml").write_text(f"see {url}\n", encoding="utf-8")
    assert broken_self_urls(tmp_path) == [f".github/form.yml → {url}"]
