"""표준 출력·오류를 UTF-8 로 맞춘다.

CLI 메시지와 리포트는 한국어다. Windows 에서 출력이 파이프·파일로 갈 때 파이썬은 로캘 코드페이지를
쓰고, 그러면 첫 한국어 글자에서 `UnicodeEncodeError` 로 죽는다 — 2026-12-06 windows-latest CI
(cp1252)에서 `msa doctor` 가 그렇게 죽었다(#19). 한국어 Windows 의 cp949 도 안전하지 않다:
리포트가 쓰는 줄표 `—` 가 cp949 에 없다. 그래서 UTF-8 이 아니면 전부 UTF-8 로 바꾼다.
콘솔에 직접 쓸 때는 파이썬이 이미 UTF-8 로 보고하므로 바뀌는 것이 없다.
"""

from __future__ import annotations

import codecs
import io
import sys


def _is_utf8(encoding: str | None) -> bool:
    """인코딩 이름이 UTF-8 을 가리키는지 본다 (`utf8`·`UTF-8` 같은 별칭 포함).

    Args:
        encoding: 스트림이 보고한 인코딩 이름. `None`·빈 문자열이면 UTF-8 이 아니다.

    Returns:
        코덱 정규 이름이 `utf-8` 이면 True. 모르는 이름(`LookupError`)도 False.
    """
    try:
        return bool(encoding) and codecs.lookup(encoding or "").name == "utf-8"
    except LookupError:
        return False


def ensure_utf8_stdio() -> None:
    """stdout·stderr 가 UTF-8 이 아니면 UTF-8 로 다시 설정한다. TextIOWrapper 가 아니면 둔다.

    `sys.stdout`·`sys.stderr` 를 제자리에서 `reconfigure` 한다 — 이미 UTF-8 이면 아무것도
    바꾸지 않는다.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not _is_utf8(stream.encoding):
            stream.reconfigure(encoding="utf-8")
