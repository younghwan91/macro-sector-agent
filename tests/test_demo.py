"""`msa demo` — 합성 스토어로 실제 일일 파이프라인(스캔 → 명단 → 트리아지 → 다이제스트)을 돌린다.

키·네트워크·실제 스토어 없이 돈다. 합성 스토어는 `msa.data.schema` 계약 그대로라 실제 코드 경로를
탄다 — 데모용 우회 경로가 없다.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from typer.testing import CliRunner

from msa.config import REPO_ROOT
from msa.data.store import Store
from msa.demo import BANNER, DEMO_END, build_store


def _prices_digest(db: Path) -> str:
    with Store(db) as s:
        df = s.query("select * from prices order by ticker, date")
    return hashlib.sha256(df.to_csv(index=False).encode()).hexdigest()


def test_synthetic_store_declares_itself(tmp_path: Path) -> None:
    db, state = build_store(tmp_path)
    with Store(db) as s:
        meta = s.meta()
        n = len(s.tickers_meta(min_rows=s.tickers_min_rows()))
        assert s.store_end() == DEMO_END
    assert meta["source"] == "synthetic"
    assert int(meta["min_tickers"]) == n
    assert (state / "themes.yaml").exists()


def test_synthetic_store_is_deterministic(tmp_path: Path) -> None:
    a, _ = build_store(tmp_path / "a")
    b, _ = build_store(tmp_path / "b")
    assert _prices_digest(a) == _prices_digest(b)


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, str | None]:
    """사용자 환경 값이 데모에 새지 않고, 데모 값이 사용자 환경에 남지 않는지 보려는 기준값."""
    monkeypatch.setenv("MSA_DUCKDB", str(tmp_path / "user.duckdb"))
    monkeypatch.setenv("MSA_STATE", str(tmp_path / "user-state"))
    monkeypatch.delenv("MSA_SHARADAR_RAW", raising=False)
    return {k: os.environ.get(k) for k in ("MSA_DUCKDB", "MSA_STATE", "MSA_SHARADAR_RAW")}


def test_demo_runs_daily_pipeline_and_marks_output_synthetic(
    tmp_path: Path, clean_env: dict[str, str | None]
) -> None:
    from msa.cli import app

    readme_before = (REPO_ROOT / "README.md").read_bytes()
    out = tmp_path / "demo"
    r = CliRunner().invoke(app, ["demo", "--out", str(out)])
    assert r.exit_code == 0, r.output

    digest = out / "state" / "daily" / str(DEMO_END) / "digest.md"
    text = digest.read_text(encoding="utf-8")
    assert text.startswith(BANNER)
    assert "synth_" in text
    assert "런웨이" in text and "순부채/EBITDA" in text  # 두 하드 제외가 각각 보인다
    assert "스토어 출처: synthetic" in text  # 리포트가 자기 데이터 출처를 말한다 (docs/28 §3.6)
    assert BANNER in r.output

    # 사용자 README·환경을 건드리지 않는다
    assert (REPO_ROOT / "README.md").read_bytes() == readme_before
    assert {k: os.environ.get(k) for k in clean_env} == clean_env
    assert not (tmp_path / "user-state").exists()


def test_demo_never_fetches_fred_even_with_a_key(
    tmp_path: Path, clean_env: dict[str, str | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """키가 있는 머신에서도 데모는 네트워크를 쓰지 않는다.

    스캔은 CPI 가 캐시에 없으면 키로 받으러 간다.
    """
    import msa.data.fred as fred
    from msa.demo import run

    calls: list[object] = []

    def _no_network(*a: object, **kw: object) -> None:
        calls.append((a, kw))
        raise RuntimeError("network")

    # FRED 의 유일한 HTTP 지점 (`FredClient` 가 키를 확인한 뒤 만든다)
    monkeypatch.setattr(fred.httpx, "Client", _no_network)
    monkeypatch.setenv("FRED_API_KEY", "not-a-real-key")

    assert run(tmp_path / "demo").exit_code == 0
    assert calls == []
    assert os.environ["FRED_API_KEY"] == "not-a-real-key"  # 끝나면 사용자 값으로 돌아온다
