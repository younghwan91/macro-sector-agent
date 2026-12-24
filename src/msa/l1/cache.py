"""L1 지문 캐시 경로 — 패널·재무·지표 parquet 과 메타 JSON 의 **파일 이름을 한 곳에** 둔다.

지문(`panel._fingerprint` = 구성원 배정 + 스토어 최종일 + 위생 상수 + 집계 SQL 본문 해시)이
같으면 세 계층의 캐시를 전부 같은 접미어로 찾는다.
이름 규칙은 바꾸지 않았다 (`state/cache/l1_<종류>_<지문>.parquet`).
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from msa.config import paths
from msa.io import dump_json


@dataclass(frozen=True)
class FingerprintCache:
    """한 지문의 캐시 파일 묶음. `panel`·`fund`·`indicators` 가 각자 자기 파일만 읽고 쓴다.

    Attributes:
        cache_dir: 캐시 파일이 놓이는 디렉터리.
        fingerprint: 파일 이름 접미어로 쓰는 지문 문자열.
    """

    cache_dir: Path
    fingerprint: str

    @classmethod
    def at(cls, fingerprint: str, cache_dir: Path | None = None) -> FingerprintCache:
        """지문 하나의 캐시 묶음을 만든다. 디렉터리가 없으면 만든다.

        Args:
            fingerprint: 파일 이름 접미어로 쓸 지문.
            cache_dir: 캐시 디렉터리. None 이면 `paths().cache` 를 쓴다.

        Returns:
            디렉터리가 준비된 `FingerprintCache`.
        """
        cdir = cache_dir if cache_dir is not None else paths().cache
        cdir.mkdir(parents=True, exist_ok=True)
        return cls(cache_dir=cdir, fingerprint=fingerprint)

    def _p(self, stem: str, ext: str = "parquet") -> Path:
        """`l1_<stem>_<지문>.<ext>` 경로를 만든다.

        Args:
            stem: 캐시 종류 이름 (`panel`, `fund` 등).
            ext: 확장자. 기본은 `parquet`.

        Returns:
            캐시 디렉터리 아래의 파일 경로. 존재 여부는 보지 않는다.
        """
        return self.cache_dir / f"l1_{stem}_{self.fingerprint}.{ext}"

    # ---- 패널
    @property
    def panel(self) -> Path:
        """테마 지수 패널 parquet 경로."""
        return self._p("panel")

    @property
    def spy(self) -> Path:
        """SPY 벤치마크 parquet 경로."""
        return self._p("spy")

    @property
    def panel_meta(self) -> Path:
        """패널 메타 JSON 경로."""
        return self._p("panel", "json")

    # ---- 재무
    @property
    def fund(self) -> Path:
        """재무 집계 프레임(`frame`) parquet 경로."""
        return self._p("fund")

    @property
    def fund_ss(self) -> Path:
        """재무 동일 구성원(`same_store`) 비율 프레임 parquet 경로."""
        return self._p("fund_ss")

    @property
    def fund_actions(self) -> Path:
        """재무 액션 카운트(`actions`) 프레임 parquet 경로."""
        return self._p("fund_actions")

    @property
    def fund_meta(self) -> Path:
        """재무 메타 JSON 경로."""
        return self._p("fund", "json")

    # ---- 지표
    @property
    def indicators(self) -> Path:
        """지표 parquet 경로."""
        return self._p("indicators")

    @property
    def indicators_meta(self) -> Path:
        """지표 메타 JSON 경로."""
        return self._p("indicators", "json")

    # ---- 공용
    @staticmethod
    def write_frame(path: Path, frame: pd.DataFrame) -> None:
        """parquet 을 임시 파일에 쓰고 바꿔 끼운다 — 끊겨도 잘린 캐시가 남지 않는다.

        Args:
            path: 대상 parquet 경로.
            frame: 쓸 프레임.
        """
        tmp = path.with_name(f"{path.stem}.{os.getpid()}.tmp")
        try:
            frame.to_parquet(tmp)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)

    def has(self, *files: Path) -> bool:
        """주어진 파일이 전부 있는지 본다.

        Args:
            *files: 확인할 경로들. 비면 True.

        Returns:
            모든 경로가 존재하면 True.
        """
        return all(f.exists() for f in files)

    @staticmethod
    def read_meta(path: Path) -> dict[str, Any]:
        """메타 JSON 을 UTF-8 로 읽는다.

        Args:
            path: 메타 JSON 경로.

        Returns:
            파싱한 딕셔너리.
        """
        out: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return out

    @staticmethod
    def write_meta(path: Path, meta: dict[str, Any]) -> None:
        """메타 JSON 을 `dump_json` 으로 쓴다.

        Args:
            path: 쓸 경로.
            meta: 저장할 딕셔너리.
        """
        dump_json(path, meta)

    @staticmethod
    def read_frame(path: Path) -> pd.DataFrame:
        """캐시 parquet 을 읽는다.

        Args:
            path: parquet 경로.

        Returns:
            읽은 프레임.
        """
        return pd.read_parquet(path)


def newest_fingerprint(cache_dir: Path, stem: str = "panel") -> str | None:
    """`l1_<stem>_<지문>.parquet` 중 수정시각이 가장 최근인 것의 지문. 없으면 None.

    Args:
        cache_dir: 찾을 캐시 디렉터리.
        stem: 캐시 종류 이름. 기본은 `panel`.

    Returns:
        가장 최근에 수정된 파일의 지문 문자열. 일치하는 파일이 없으면 None.
    """
    cands = sorted(cache_dir.glob(f"l1_{stem}_*.parquet"), key=lambda p: p.stat().st_mtime)
    if not cands:
        return None
    return cands[-1].stem.removeprefix(f"l1_{stem}_")
