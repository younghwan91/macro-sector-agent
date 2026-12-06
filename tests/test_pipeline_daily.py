"""일간 후보 다이제스트 (`msa.pipeline.daily`, `msa run daily`).

각 계층 진입점을 가짜로 갈아끼우고(스토어 불필요) 다이제스트 구성·diff·첫 실행·no-write·
문구 규약·CLI 등록을 검사한다. 진짜 캐시 스모크 1건은 `@pytest.mark.data`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date as _d
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from msa.config import paths
from msa.ops import readme_block as RB
from msa.ops.alerts import assert_wording_ok
from msa.ops.check import CheckReport
from msa.pipeline import daily as D

ASOF1 = "2026-08-21"
ASOF2 = "2026-08-22"


# ---------------------------------------------------------------- 합성 입력


def _sb(rows: list[tuple[str, float, bool]], small: set[str] | None = None) -> pd.DataFrame:
    """(theme, score, eligible) → S2 스코어보드 꼴 (pool·블록 백분위 포함).

    `small` 에 든 테마는 소표본이다."""
    small = small or set()
    df = pd.DataFrame(
        [
            {
                "cycle_class": "commodity_supply",
                "score": sc,
                "pool": 0.5 if np.isnan(sc) else sc - 0.05,
                "eligible": el,
                "small_sample": _t in small,
                "secular": False,
                "flags": "",
                **{f"{b}_pct": 0.5 for b in "ABCDEF"},
            }
            for _t, sc, el in rows
        ],
        index=pd.Index([r[0] for r in rows], name="theme"),
    )
    df = df.sort_values("score", ascending=False, na_position="last")
    df.insert(0, "rank", np.where(df["score"].notna(), np.arange(1, len(df) + 1), np.nan))
    return df


def _ranking(tickers: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "rank": range(1, len(tickers) + 1),
            "group": ["anchor" if i < 2 else "torque" for i in range(len(tickers))],
            "composite": [0.9 - 0.1 * i for i in range(len(tickers))],
            "s_pct": 0.6,
            "t_pct": 0.5,
            "m_pct": 0.7,
            "price": 12.34,
            "adv20_usd": 3.2e6,
            "penalties": ["p1" if i == 0 else "" for i in range(len(tickers))],
            "red_flags": "",
        },
        index=pd.Index(tickers, name="ticker"),
    )


def _excluded(hard: list[str]) -> pd.DataFrame:
    return pd.DataFrame(
        {"stage": ["hard_filter"] * len(hard), "reason": ["runway<4q"] * len(hard)},
        index=pd.Index(hard, name="ticker"),
    )


@dataclass
class _Scan:
    scoreboard: Any
    meta: dict[str, Any]
    out_dir: Path | None = None


@dataclass
class _SBox:
    table: pd.DataFrame


@dataclass
class _Picks:
    ranking: pd.DataFrame
    excluded: pd.DataFrame


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """MSA_STATE 를 임시로 돌리고 scan·picks·check 진입점을 가짜로 바꾼다. `data` 를 바꾸면
    다음 호출부터 반영된다 — 이틀치 diff 테스트용."""
    state = tmp_path / "state"
    state.mkdir()
    monkeypatch.setenv("MSA_STATE", str(state))
    # **저장소 README 를 건드리지 않는다.** `run_daily` 의 기본 대상이 REPO_ROOT/README.md 라,
    # readme= 를 안 넘기면 테스트가 공개 문서를 합성 데이터(t_a·t_b·가짜 날짜)로 덮는다.
    # 2026-08-25 에 실제로 그 상태가 main 에 커밋됐다.
    readme = tmp_path / "README.md"
    readme.write_text(f"# 테스트용\n\n{RB.BEGIN}\n(비어 있음)\n{RB.END}\n", encoding="utf-8")
    data: dict[str, Any] = {
        "sb": [("t_a", 0.9, True), ("t_b", 0.8, True), ("t_c", 0.7, True)],
        "asof": ASOF1,
        "rank": {"t_a": ["AAA", "BBB", "CCC"], "t_b": ["DDD", "EEE"], "t_c": ["FFF"]},
        "hard": {"t_a": ["XXX"], "t_b": [], "t_c": []},
        "boom": {},  # theme → Exception
        "small": set(),  # 소표본 테마
    }
    calls: dict[str, list[Any]] = {"scan": [], "picks": [], "check": []}

    def scan(**kw: Any) -> _Scan:
        calls["scan"].append(kw)
        meta: dict[str, Any] = {
            "asof": data["asof"],
            "store_end": data["asof"],
            "bucket": "x",
            "asof_requested": data["asof"],
            "asof_clamped": False,
        }
        # asof > store_end 를 흉내내는 테스트가 여기에 덮어쓴다 (`run_scan` 의 계약과 같은 키).
        meta.update(data.get("scan_meta", {}))
        return _Scan(_SBox(_sb(data["sb"], data.get("small"))), meta)

    def picks(theme: str, **kw: Any) -> _Picks:
        calls["picks"].append((theme, kw))
        if theme in data["boom"]:
            raise data["boom"][theme]
        return _Picks(_ranking(data["rank"][theme]), _excluded(data["hard"].get(theme, [])))

    def check(asof_s: str, **kw: Any) -> tuple[CheckReport, dict[str, Any]]:
        calls["check"].append((asof_s, kw))
        rep = CheckReport(
            asof=_d.fromisoformat(asof_s),
            mode="daily",
            positions=[],
            alerts=[],
            out_dir=None,
            problems=["CCJ: thesis 스냅샷 없음"],
        )
        return rep, {"telegram": "not_configured", "lookback_days": 1}

    monkeypatch.setattr(D, "run_scan", scan)
    monkeypatch.setattr(D, "run_picks", picks)
    monkeypatch.setattr(D, "run_cadence_check", check)
    return {"state": state, "calls": calls, "data": data, "readme": readme}


# ---------------------------------------------------------------- 구성 · 첫 실행


def test_daily_first_run_writes_digest_and_marks_everything_new(env: dict[str, Any]) -> None:
    res = D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.exit_code == 0
    assert [s.name for s in res.report.steps] == list(D.DAILY_STEPS)
    assert res.report.statuses() == {
        "scan": "ok",
        "select": "ok",
        "picks": "ok",
        "diff": "ok",
        "check": "skipped",  # positions.yaml 없음
        "digest": "ok",
        # 합성 데이터에는 판별할 미판별 상위 테마가 없다 — research=False 로 껐다
        "research": "skipped",
        # 증거 실사 — 편입 가능 테마가 없으면 건너뛴다 (합성 테마엔 논지가 없다)
        "audit": "skipped",
        # 트리아지 — 합성 테마엔 판별이 없으므로 전부 구획 III 이지만, **단계는 돈다.**
        # 구획이 비어도 "안 돌았다" 와 "돌았는데 I-A 가 0개다" 는 다른 말이다.
        "triage": "ok",
        # README 블록 갱신 — 저장소 README 에는 마커가 있으므로 ok 다. 마커가 없으면
        # skipped 이고, 어느 쪽이든 **단계로 보고된다** (조용히 넘기지 않는다).
        "readme": "ok",
    }
    out = env["state"] / "daily" / ASOF1
    assert res.out_dir == out
    dj = json.loads((out / "digest.json").read_text(encoding="utf-8"))
    md = (out / "digest.md").read_text(encoding="utf-8")
    assert (out / "report.txt").read_text(encoding="utf-8") == md
    # 머리의 정직성 한 줄 + 후보 목록 선언
    assert D.HONESTY_HEADER in md and "docs/02 §7.1" in md
    # top_k=2 → t_a, t_b 만 (t_c 는 자격이어도 K 밖)
    assert [t["theme"] for t in dj["themes"]] == ["t_a", "t_b"]
    assert all(t["new_since_prev"] for t in dj["themes"])
    assert dj["diff"]["first_run"] and dj["diff"]["prev_asof"] is None
    assert "기준일 없음, 전부 신규" in md
    # `picks` 는 2026-08-24 부터 **적격 전부**다 (명단). per_theme 는 텔레그램·diff 의 상한이다
    ta = dj["themes"][0]
    assert [x["ticker"] for x in ta["picks"]] == ["AAA", "BBB", "CCC"]
    assert ta["eligible_tickers"] == ["AAA", "BBB", "CCC"]
    assert ta["hard_excluded_tickers"] == ["XXX"]
    # 제외는 사유와 함께 — "왜 이 종목이 명단에 없나"
    assert ta["excluded"] == [{"ticker": "XXX", "stage": "hard_filter", "reason": "runway<4q"}]
    assert ta["blocks"]["A_pct"] == 0.5
    # 논지가 없으면 없다고 적는다 (L3 미실행)
    assert ta["thesis"]["found"] is False
    assert D.NO_THESIS_NOTE in md
    # 명단 표: 판단 재료가 열로 나온다 (52주 고점 대비 · 시총 · ND/EBITDA · 런웨이 · RS)
    for h in ("52wH", "시총", "ND/EBITDA", "런웨이", "RS", "ADV20"):
        assert f"| {h} |" in md, h
    assert "AAA" in md and "$12.34" in md and "$3.2M" in md
    assert "감점[p1]" in md
    # 제외 사유가 명단 아래에 나온다
    assert "`XXX` [hard_filter] runway<4q" in md
    # 껐다는 사실이 리포트에 적힌다 (조용히 끄지 않는다)
    assert "감점 미적용" in md and "axes.PENALTY_ENABLED" in md
    # vcp_base 결함 표시
    assert "VCP*" in md
    # 고르면 다음
    assert "msa research" in md and "msa journal new --from" in md and "msa run monthly" in md


def test_daily_diff_against_previous_digest(env: dict[str, Any]) -> None:
    D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    data = env["data"]
    # 다음 날: t_c 가 t_b 를 제치고 2위(t_b 는 K 밖으로), t_a 상위에 NEW 진입 + 신규 통과/하드 제외
    data["sb"] = [("t_a", 0.9, True), ("t_c", 0.85, True), ("t_b", 0.8, True)]
    data["rank"]["t_a"] = ["NEW1", "AAA", "BBB", "CCC"]  # NEW1 이 1위로 등장
    data["hard"]["t_a"] = ["XXX", "CCC2"]  # CCC2 신규 하드 제외
    res = D.run_daily(asof=ASOF2, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    diff = res.digest["diff"]
    assert not diff["first_run"] and diff["prev_asof"] == ASOF1
    assert diff["themes_entered"] == ["t_c"] and diff["themes_left"] == ["t_b"]
    assert diff["rank_moves"] == {}  # t_a 1위 유지; t_c 는 신규라 이동이 아니다
    st = diff["stocks"]["t_a"]
    assert st["new_in_top"] == ["NEW1"]
    assert st["newly_passing"] == ["NEW1"]
    assert st["newly_hard_excluded"] == ["CCC2"]
    md = res.digest_md
    assert "테마 상위 K 진입: t_c" in md and "테마 상위 K 이탈: t_b" in md
    assert "상위 N 신규 NEW1" in md and "신규 하드 제외 CCC2" in md
    # 표의 변화 열: t_c 는 NEW
    assert "| t_c |" in md and "NEW" in md
    # 테마 자체가 신규인 t_c 는 new_since_prev
    by = {t["theme"]: t for t in res.digest["themes"]}
    assert by["t_c"]["new_since_prev"] and not by["t_a"]["new_since_prev"]


def test_daily_rank_moves_are_reported(env: dict[str, Any]) -> None:
    D.run_daily(asof=ASOF1, top_k=3, picks_per_theme=2, readme=env["readme"], research=False)
    env["data"]["sb"] = [("t_b", 0.9, True), ("t_a", 0.8, True), ("t_c", 0.7, True)]
    res = D.run_daily(asof=ASOF2, top_k=3, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.digest["diff"]["rank_moves"] == {"t_a": -1, "t_b": 1}
    assert "순위 이동: t_b ▲1" in res.digest_md and "순위 이동: t_a ▼1" in res.digest_md


def test_daily_no_write_leaves_state_untouched(env: dict[str, Any]) -> None:
    before = {x.name for x in env["state"].iterdir()}
    res = D.run_daily(asof=ASOF1, top_k=2, write=False, readme=env["readme"], research=False)
    after = {x.name for x in env["state"].iterdir()}
    assert after == before and res.out_dir is None
    assert res.digest["themes"] and res.digest_md  # 산출물은 객체로 돌아온다
    assert res.report.step("digest").status == "ok"  # type: ignore[union-attr]
    assert "no-write" in res.report.step("digest").reason  # type: ignore[union-attr]


def test_daily_picks_failure_is_isolated(env: dict[str, Any]) -> None:
    env["data"]["boom"]["t_a"] = RuntimeError("store down for t_a")
    res = D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.exit_code == 0
    by = {t["theme"]: t for t in res.digest["themes"]}
    assert "store down for t_a" in (by["t_a"]["picks_error"] or "")
    assert by["t_a"]["picks"] == [] and by["t_b"]["picks"]
    assert "picks 실패" in res.digest_md
    assert "t_a" in res.report.step("picks").reason  # type: ignore[union-attr]


def test_daily_scan_failure_stops_with_exit_1(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**kw: Any) -> Any:
        raise RuntimeError("커버리지 감사 실패")

    monkeypatch.setattr(D, "run_scan", boom)
    res = D.run_daily(asof=ASOF1, readme=env["readme"], research=False)
    assert res.exit_code == 1 and res.report.stopped
    assert res.report.step("scan").status == "failed"  # type: ignore[union-attr]
    assert not (env["state"] / "daily").exists()
    assert env["calls"]["picks"] == []


def test_daily_check_runs_only_when_positions_exist(env: dict[str, Any]) -> None:
    paths().positions.write_text("positions: []", encoding="utf-8")
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    # --send 없이 돌았으므로 점검 알림도 발신 금지로 내려간다 (발신은 --send 가 지배한다)
    assert env["calls"]["check"] == [(ASOF1, {"mode": "daily", "write": True, "send": False})]
    assert res.report.statuses()["check"] == "ok"
    pc = res.digest["positions_check"]
    assert pc["positions"] == 0 and pc["problems"] == ["CCJ: thesis 스냅샷 없음"]
    assert "보유 점검" in res.digest_md and "thesis 스냅샷 없음" in res.digest_md
    assert any("check 문제" in x for x in res.report.human_todo)


def test_daily_check_failure_reported_not_fatal(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    paths().positions.write_text("positions: []", encoding="utf-8")

    def boom(a: str, **k: Any) -> Any:
        raise RuntimeError("positions.yaml 깨짐")

    monkeypatch.setattr(D, "run_cadence_check", boom)
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    assert res.exit_code == 0 and res.report.statuses()["check"] == "failed"
    assert res.digest["positions_check"] is None


# ---------------------------------------------------------------- 텔레그램 · 문구 규약


def test_daily_send_without_env_is_not_configured(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("MSA_TELEGRAM_TOKEN", raising=False)
    monkeypatch.delenv("MSA_TELEGRAM_CHAT_ID", raising=False)
    res = D.run_daily(asof=ASOF1, top_k=2, send=True, readme=env["readme"], research=False)
    assert res.telegram == "not_configured"
    assert (env["state"] / "daily" / ASOF1 / "alerts.json").exists()  # 기록은 파일이다


def test_daily_send_requires_write(env: dict[str, Any]) -> None:
    res = D.run_daily(
        asof=ASOF1, top_k=2, send=True, write=False, readme=env["readme"], research=False
    )
    assert res.telegram is None
    assert any("--send" in n and "no-write" in n for n in res.report.notes)


def test_digest_alert_passes_wording_rule_and_caps_length(env: dict[str, Any]) -> None:
    D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    env["data"]["rank"]["t_a"] = [f"T{i:03d}" for i in range(300)]  # 새 항목 폭탄
    res = D.run_daily(asof=ASOF2, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    a = D.build_digest_alert(res.digest, _d.fromisoformat(ASOF2))
    assert_wording_ok(a.text)
    assert len(a.text) <= D.TELEGRAM_MAX_CHARS
    assert "[일간 후보 다이제스트]" in a.text and "후보 테마" in a.text
    # 테마·종목·플래그 뜻이 다 실린다 (사람이 알림만 보고 판단할 수 있어야 한다)
    assert "종합" in a.text and "전문:" in a.text
    assert "투자 조언이 아니다" in a.text and "docs/02 §7.1" in a.text
    if "… 외 " in a.text:  # 잘랐다면 자른 개수를 적는다 — 조용한 절단 금지
        assert "건" in a.text or "개" in a.text
    # 파일과 같은 L4 폐기 고지가 알림에도 있다 (7번)
    assert D.HONESTY_HEADER in a.text


def test_daily_broken_baseline_is_not_reported_as_first_run(env: dict[str, Any]) -> None:
    """깨진 직전 다이제스트는 "첫 실행" 이 아니다 — 산출물·알림에 손상 사실이 남는다 (4번)."""
    D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    (paths().daily / ASOF1 / "digest.json").write_text("{ 깨짐", encoding="utf-8")
    res = D.run_daily(asof=ASOF2, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    diff = res.digest["diff"]
    assert not diff["first_run"] and diff["baseline_broken"]
    assert diff["themes_entered"] == [] and diff["rank_moves"] == {}
    assert not any(t["new_since_prev"] for t in res.digest["themes"])
    md = res.digest_md
    assert "첫 실행 — 전부 신규" not in md and "기준일 없음, 전부 신규" not in md
    assert "손상" in md and "직전 기준" in D.new_item_lines(diff)[0]
    step = res.report.step("diff")
    assert step is not None and step.status == "failed" and "손상" in step.reason
    a = D.build_digest_alert(res.digest, _d.fromisoformat(ASOF2))
    assert "손상" in a.text
    assert res.exit_code == 0  # 후보 뷰 자체는 낸다


def test_daily_small_sample_demotion_is_named_in_digest_and_alert(env: dict[str, Any]) -> None:
    """스코어보드 1위가 소표본으로 빠지면 그 사실이 파일·알림에 남는다 (5번)."""
    env["data"]["sb"] = [("t_a", 0.9, True), ("t_b", 0.8, True), ("t_c", 0.7, True)]
    env["data"]["small"] = {"t_a"}
    res = D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.digest["demoted"] == [{"theme": "t_a", "rank": 1}]
    assert [t["theme"] for t in res.digest["themes"]] == ["t_b", "t_c"]
    assert "소표본이라 뒤로 밀려" in res.digest_md and "t_a" in res.digest_md
    a = D.build_digest_alert(res.digest, _d.fromisoformat(ASOF1))
    assert "소표본이라 뒤로 밀려 상위 K 에서 빠진 테마" in a.text and "t_a" in a.text


def test_daily_without_send_delivers_nothing_at_all(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--send` 없이는 다이제스트도 보유 점검 알림도 나가지 않는다 (1번)."""
    monkeypatch.setenv("MSA_TELEGRAM_TOKEN", "t")
    monkeypatch.setenv("MSA_TELEGRAM_CHAT_ID", "42")
    paths().positions.write_text("positions: []", encoding="utf-8")
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    assert res.telegram is None  # 다이제스트를 만들지도 않았다
    assert env["calls"]["check"][0][1]["send"] is False
    assert not (env["state"] / "daily" / ASOF1 / "alerts.json").exists()


def test_run_daily_rejects_bad_args(env: dict[str, Any]) -> None:
    from msa.pipeline.run import RunError

    with pytest.raises(RunError):
        D.run_daily(asof=ASOF1, top_k=-1, readme=env["readme"], research=False)
    with pytest.raises(RunError):
        D.run_daily(asof=ASOF1, picks_per_theme=0, readme=env["readme"], research=False)
    with pytest.raises(RunError):
        D.run_daily(asof="2026/08/21", readme=env["readme"], research=False)


# ---------------------------------------------------------------- CLI


def test_cli_run_daily_registered_and_passes_options(monkeypatch: pytest.MonkeyPatch) -> None:
    import msa.pipeline.daily as daily_mod
    from msa.cli import app
    from msa.pipeline.run import RunReport

    seen: dict[str, Any] = {}

    def fake(**kw: Any) -> D.DailyResult:
        seen.update(kw)
        rep = RunReport(
            cadence="daily", asof=ASOF1, started_at="t", write=kw["write"], state_root="s"
        )
        return D.DailyResult(report=rep, digest={}, digest_md="(다이제스트)")

    monkeypatch.setattr(daily_mod, "run_daily", fake)
    r = CliRunner().invoke(
        app,
        [
            "run",
            "daily",
            "--asof",
            ASOF1,
            "--top-k",
            "3",
            "--themes",
            "t_x,t_y",
            "--per-theme",
            "2",
            "--no-write",
            "--send",
        ],
    )
    assert r.exit_code == 0, r.output
    assert seen == {
        "asof": ASOF1,
        "top_k": 3,
        "extra_themes": ["t_x", "t_y"],
        "picks_per_theme": 2,
        "write": False,
        "send": True,
        "audit": True,  # 기본은 실사 — 끄려면 --no-audit
        # 기본은 판별 — 편입 가능이 나올 때까지 위에서부터. 끄려면 --no-research
        "research": True,
        "update_readme": True,  # 기본은 갱신 — 끄려면 --no-readme
    }
    assert "(다이제스트)" in r.output


# ---------------------------------------------------------------- 진짜 캐시 스모크


@pytest.mark.data
def test_daily_smoke_on_real_cache(tmp_path: Path) -> None:
    """진짜 캐시로 no-write 다이제스트 — state/ 에도 저장소 README 에도 쓰지 않는다."""
    p = paths()
    if not p.duckdb.exists() or not p.cache.exists():
        pytest.skip("스토어/캐시 없음")
    before = {x.name for x in p.state.iterdir()}
    res = D.run_daily(top_k=2, picks_per_theme=3, write=False, readme=tmp_path / "README.md")
    after = {x.name for x in p.state.iterdir()}
    assert after == before, f"write=False 인데 state/ 가 바뀌었다: {after - before}"
    assert res.exit_code == 0
    assert D.HONESTY_HEADER in res.digest_md
    for name in D.DAILY_STEPS:
        step = res.report.step(name)
        assert step is not None and (step.status == "ok" or step.reason), name
    # `top_k` 는 **스코어보드에서 몇 개를 볼지**이지 다이제스트의 총 개수가 아니다.
    # 편입 가능·지정 테마는 순위 밖이어도 실린다 — 그것이 실릴 이유가 순위가 아니기
    # 때문이다. 총 개수로 재면 편입 가능이 하나 늘 때마다 테스트가 깨진다 (2026-08-29 실측).
    ranked = [t for t in res.digest["themes"] if t["source"] == "scoreboard"]
    assert len(ranked) <= 2
    for t in res.digest["themes"]:
        # 2026-08-24: `picks` 는 **적격 전부**다. `--per-theme` 은 표시 컷이지
        # 명단을 자르는 값이 아니다 (docs/06 §5.1 — 선정 규칙을 버렸다).
        # diff 계약은 `diff_digests(top_n=picks_per_theme)` 가 앞 N 개만 보게 해 유지된다.
        assert t["picks"], "적격이 0 이면 테마가 다이제스트에 실리지 않아야 한다"
        assert all(p["group"] == "ELIGIBLE" for p in t["picks"])


# ---------------------------------------------------------------- 편입 불가 표시


def test_digest_marks_ineligible_themes_at_every_level() -> None:
    """편입 불가 테마의 명단이 무경고로 펼쳐지면 안 된다 (2026-08-25 검토 지적).

    README 만 고쳐서는 사고가 안 막힌다 — 매일 읽는 것은 digest.md 다.
    """
    digest = {
        "asof": "2026-08-14",
        "params": {"top_k": 1, "picks_per_theme": 5},
        "scan": {"asof": "2026-08-14", "store_end": "2026-08-14"},
        "diff": {"first_run": True},
        "themes": [
            {
                "theme": "trap",
                "source": "scan",
                "rank": 1,
                "score": 0.8,
                "pool": 0.7,
                "flags": [],
                "blocks": {},
                "picks": [{"ticker": "AAA", "rank": 1}],
                "eligible_tickers": ["AAA"],
                "excluded": [],
                "picks_error": None,
                "thesis": {
                    "found": True,
                    "gate": "passed",
                    "portfolio_eligible": False,
                    "cycle_confidence": 0.45,
                    "lines": ["논지: …"],
                },
            }
        ],
        "judged": [{"theme": "trap", "portfolio_eligible": False, "in_top_k": True}],
        "demoted": [],
        "positions_check": None,
        "note": D.HONESTY_HEADER,
    }
    md = D.render_digest_md(digest)
    assert "편입 가능 판정을 받은 테마가 없다" in md  # ① 머리 결론
    assert "| 불가 0.45 |" in md  # ② 상위 K 표의 편입 열
    assert "### ■ trap — **편입 불가**" in md  # ③ 테마 제목
    assert "⚠ **이 테마는 편입 불가 판정을 받았다.**" in md  # ④ 표 바로 위
    assert "선정이 아니다" in md
    assert "적격 1 종목 전부 · 동일가중" not in md, "탈락 테마를 '선정'이라 부르면 안 된다"


def test_listing_dump_is_folded_to_a_path() -> None:
    """폐지 티커 전문이 매일 읽는 문서를 덮으면 안 된다 — 수와 경로면 절단이 아니다."""
    ex = [{"ticker": f"D{i}", "stage": "listing", "reason": "폐지"} for i in range(160)]
    ex.append({"ticker": "SOC", "stage": "hard_filter", "reason": "런웨이 0.15분기 < 4"})
    lines = D.excluded_lines_md(ex, "media_streaming")
    text = "\n".join(lines)
    assert "160종목" in text and "excluded.csv" in text
    assert "`D0`" not in text and "`D159`" not in text
    assert "런웨이 0.15분기 < 4" in text, "hard_filter 사유는 인라인 유지"


def test_tests_never_touch_the_repository_readme(env: dict[str, Any]) -> None:
    """**이 테스트가 이 파일에서 가장 중요하다.**

    `run_daily(readme=None)` 의 기본 대상은 `REPO_ROOT/README.md` 다. 테스트가 `readme=` 를
    안 넘기면 pytest 가 공개 문서의 "오늘의 결론" 블록을 합성 데이터(`t_a`·`t_b`·존재하지
    않는 날짜)로 덮는다. 2026-08-25 에 실제로 그 상태가 main 에 커밋됐고, 저장소를 여는
    사람이 가장 먼저 보는 줄이 "아직 아무 테마도 판별하지 않았다" 라는 거짓이었다.
    """
    import hashlib

    from msa.config import REPO_ROOT

    real = REPO_ROOT / "README.md"
    before = hashlib.md5(real.read_bytes()).hexdigest()
    D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert hashlib.md5(real.read_bytes()).hexdigest() == before, "테스트가 저장소 README 를 고쳤다"
    # 대신 넘긴 쪽은 갱신됐다 — 기능이 죽은 것이 아니라 격리된 것이다
    assert "오늘의 결론" in env["readme"].read_text(encoding="utf-8")


# ---------------------------------------------------------------- asof > 스토어 최종일


def test_digest_says_when_asof_was_clamped_to_store_end(env: dict[str, Any]) -> None:
    """`--asof` 없이 오늘 날짜로 돌면 스토어보다 앞선다 — 제목은 오늘, 데이터는 스토어 최종일.

    그 갈라짐을 **단계 노트와 다이제스트 본문 양쪽이 말해야 한다** (`CLAUDE.md` §2).
    수치는 하나도 바뀌지 않는다 — 표시 문구뿐이다.
    """
    env["data"]["scan_meta"] = {"asof_requested": ASOF2, "asof_clamped": True}
    res = D.run_daily(asof=ASOF2, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.exit_code == 0

    step = next(s for s in res.report.steps if s.name == "scan")
    assert ASOF2 in step.reason and ASOF1 in step.reason
    assert step.details["asof_clamped"] is True
    assert step.details["asof_requested"] == ASOF2

    out = env["state"] / "daily" / ASOF2
    md = (out / "digest.md").read_text(encoding="utf-8")
    head = md.split("## 상위 K", 1)[0]
    assert ASOF2 in head and ASOF1 in head
    assert "스토어 최종일" in head
    digest = json.loads((out / "digest.json").read_text(encoding="utf-8"))
    assert digest["scan"]["asof_clamped"] is True
    assert digest["scan"]["asof_requested"] == ASOF2


def test_digest_stays_quiet_when_asof_is_within_the_store(env: dict[str, Any]) -> None:
    """내리지 않았으면 아무 말도 하지 않는다 — 없는 경고를 만들지 않는다."""
    res = D.run_daily(asof=ASOF1, top_k=2, picks_per_theme=2, readme=env["readme"], research=False)
    assert res.exit_code == 0
    step = next(s for s in res.report.steps if s.name == "scan")
    assert "스토어 최종일" not in step.reason
    md = (env["state"] / "daily" / ASOF1 / "digest.md").read_text(encoding="utf-8")
    assert "스토어 최종일" not in md.split("## 상위 K", 1)[0]


# ------------------------------------------------- 어느 테마를 판별할 것인가


def _digest(themes: list[tuple[str, float]], judged: dict[str, bool]) -> dict[str, Any]:
    return {
        "themes": [{"theme": t, "score": s} for t, s in themes],
        "judged": [{"theme": t, "portfolio_eligible": e} for t, e in judged.items()],
    }


def test_only_unjudged_themes_above_the_best_eligible_are_researched() -> None:
    """**134개 전수가 아니라, 답을 바꿀 수 있는 것만 판별한다.**

    사용자가 원하는 것은 "최고의 섹터 중 편입 가능한 것" 하나다 (2026-08-29). 그러면 지금
    최선의 편입 가능 테마보다 **위에 있는** 미판별 테마만 보면 된다 — 그 아래는 판별해도
    답이 안 바뀐다.

    2026-08-29 실측이 정확히 이 모양이었다: `life_science_tools`(0.78)가 편입 가능
    `shipping_container`(0.77) 위에서 판별을 안 받은 상태였다.
    """
    d = _digest(
        [
            ("health_it", 0.88),
            ("life_science_tools", 0.78),
            ("shipping_container", 0.77),
            ("pharma_generic", 0.69),
        ],
        {"health_it": False, "shipping_container": True},
    )
    assert D.unjudged_above_best(d) == ["life_science_tools"], (
        "0.69 는 편입 가능(0.77) 아래라 판별해도 답을 못 바꾼다"
    )


def test_higher_unjudged_themes_come_first() -> None:
    """위에서부터 본다 — 첫 편입 가능이 나오면 멈추므로 순서가 곧 결과다."""
    d = _digest(
        [("a", 0.90), ("b", 0.85), ("c", 0.80), ("eligible", 0.70)],
        {"eligible": True},
    )
    assert D.unjudged_above_best(d) == ["a", "b", "c"]


def test_with_no_eligible_theme_every_unjudged_one_is_a_candidate() -> None:
    """편입 가능이 하나도 없으면 비교할 바닥이 없다 — 전부 후보다."""
    d = _digest([("a", 0.9), ("b", 0.5)], {"a": False})
    assert D.unjudged_above_best(d) == ["b"]
    assert D.unjudged_above_best(_digest([("a", 0.9), ("b", 0.5)], {})) == ["a", "b"]


def test_already_judged_themes_are_never_researched_again() -> None:
    """편입 불가로 판별된 것을 다시 돌리지 않는다 — 시간만 쓰고 답이 같다."""
    d = _digest([("rejected", 0.95), ("eligible", 0.60)], {"rejected": False, "eligible": True})
    assert D.unjudged_above_best(d) == []


def test_readme_lists_the_real_daily_steps() -> None:
    """**문서는 드리프트한다** — `docs/24` §0 이 이미 같은 사고를 기록했다.

    2026-08-29 실측: `research` 단계를 넣었는데 README 의 케이던스 표는 그대로였다.
    코드가 아니라 표를 읽는 사람은 판별이 자동으로 도는 것을 모른다. 값을 두 곳에 적어야
    한다면 최소한 어긋났을 때 시끄러워야 한다.
    """
    from pathlib import Path

    from msa.pipeline.daily import DAILY_STEPS

    want = " · ".join(DAILY_STEPS)
    guide = Path(__file__).resolve().parents[1] / "docs" / "guide.md"
    assert want in guide.read_text(encoding="utf-8"), (
        f"docs/guide.md 의 `msa run daily` 단계 목록이 낡았다 — {want}"
    )


# ---------------------------------------------------------------- 트리아지 (P1)


def test_digest_carries_triage_block() -> None:
    from msa import triage as triage_mod

    digest = {
        "themes": [
            {
                "theme": "t1",
                "picks": [
                    {"ticker": "AAA", "from_52w_high": -0.40, "red_flags": ""},
                    {"ticker": "BBB", "from_52w_high": -0.02, "red_flags": ""},
                ],
            }
        ],
        "judged": [{"theme": "t1", "portfolio_eligible": True, "trusted": True, "gate": "passed"}],
        "evidence_audit": {
            "t1": {"counts": {"verified": 10}, "checked": 20, "unverified_axes": []}
        },
    }
    block = D.build_triage_block(digest)
    assert block["declared"]["triage_weights"] == {"J": 0.50, "C": 0.30, "R": 0.20}
    assert "읽는 순서" in block["claim_note"]
    by = {r["ticker"]: r for r in block["rows"]}
    assert by["AAA"]["partition"] == triage_mod.PARTITION_IA
    assert by["BBB"]["partition"] == triage_mod.PARTITION_IB


def test_triage_csv_has_reference_columns_but_they_are_not_inputs() -> None:
    rows = [
        {
            "ticker": "AAA",
            "theme": "t1",
            "partition": "I-A",
            "triage": 0.8,
            "j": 0.7,
            "c": 1.0,
            "r": 0.7,
            "note": "",
        }
    ]
    picks = {
        "AAA": {
            "ticker": "AAA",
            "s_pct": 0.5,
            "composite": 0.6,
            "rs_rating": 90.0,
            "price": 10.0,
            "adv20_usd": 1e7,
            "from_52w_high": -0.4,
        }
    }
    text = D.render_triage_csv(rows, picks)
    header = text.splitlines()[0].split(",")
    assert header[:8] == ["partition", "triage", "ticker", "theme", "j", "c", "r", "from_52w_high"]
    assert "s_pct" in header and "composite" in header and "rs_rating" in header
    body = text.splitlines()[1].split(",")
    assert body[0] == "I-A" and body[2] == "AAA"


def test_build_triage_block_survives_missing_evidence_audit() -> None:
    digest = {
        "themes": [{"theme": "t1", "picks": [{"ticker": "AAA", "from_52w_high": -0.40}]}],
        "judged": [{"theme": "t1", "portfolio_eligible": True, "trusted": True, "gate": "passed"}],
    }
    block = D.build_triage_block(digest)
    row = block["rows"][0]
    assert row["triage"] is None
    # 사유는 두 경우를 구분한다 — 여기는 실사 단계가 아예 안 돈 쪽이다.
    assert "실사 단계가 돌지 않았다" in row["note"]


def test_triage_csv_renders_none_as_empty_not_zero() -> None:
    """계산 불가가 0 으로 보이면 '가장 낮은 점수' 로 오해된다 (`CLAUDE.md` §2)."""
    rows = [
        {
            "ticker": "AAA",
            "theme": "t1",
            "partition": "I-A",
            "triage": None,
            "j": None,
            "c": 1.0,
            "r": 0.7,
            "note": "증거 실사 없음 — J 계산 불가",
        }
    ]
    text = D.render_triage_csv(rows, {})
    body = text.splitlines()[1].split(",")
    assert body[1] == "" and body[4] == ""


def test_triage_section_leads_with_partition_ia_and_claim_note() -> None:
    digest = {
        "triage": {
            "claim_note": "**triage 는 읽는 순서다. 수익률 순서가 아니다.**",
            "declared": {},
            "rows": [
                {
                    "ticker": "AAA",
                    "theme": "t1",
                    "partition": "I-A",
                    "triage": 0.81,
                    "j": 0.74,
                    "c": 1.0,
                    "r": 0.70,
                    "note": "",
                },
                {
                    "ticker": "BBB",
                    "theme": "t1",
                    "partition": "I-B",
                    "triage": 0.85,
                    "j": 0.74,
                    "c": 1.0,
                    "r": 0.85,
                    "note": "",
                },
            ],
        }
    }
    text = "\n".join(D.triage_section_md(digest))
    assert "읽는 순서다" in text
    assert text.index("I-A") < text.index("I-B"), "구획 순서가 점수보다 먼저다"
    assert text.index("AAA") < text.index("BBB"), "값이 낮아도 I-A 가 위다"


def test_triage_section_empty_when_no_block() -> None:
    assert D.triage_section_md({}) == []


def test_triage_section_renders_uncomputable_rows_with_note() -> None:
    digest = {
        "triage": {
            "claim_note": "x",
            "declared": {},
            "rows": [
                {
                    "ticker": "AAA",
                    "theme": "t1",
                    "partition": "I-A",
                    "triage": None,
                    "j": None,
                    "c": 1.0,
                    "r": 0.7,
                    "note": "증거 실사 없음 — J 계산 불가",
                },
            ],
        }
    }
    text = "\n".join(D.triage_section_md(digest))
    assert "—" in text and "증거 실사 없음" in text


def test_scan_pools_reads_the_theme_index_not_a_column() -> None:
    """스코어보드는 `theme` 을 **인덱스 이름**으로 만든다 (`msa.l1.scoreboard`).

    열로 찾던 예전 판은 언제나 빈 dict 를 돌려줬고, 상위 K 밖 테마의 관문 ①이
    통째로 "계산 안 됨" 으로 떨어졌다.
    """
    sb = pd.DataFrame(
        {"score": [0.9, 0.4], "pool": [0.8, 0.3]},
        index=pd.Index(["uranium", "copper"], name="theme"),
    )
    got = D._scan_pools(sb)
    assert got == {
        "uranium": {"pool": 0.8, "score": 0.9},
        "copper": {"pool": 0.3, "score": 0.4},
    }
    assert D._scan_pools(sb.iloc[:0]) == {}


def test_alert_pick_line_marks_new_from_the_diff() -> None:
    """NEW 표시는 diff 에서만 온다 — 랭킹 행에는 그 열이 없다."""
    p = {"ticker": "CCJ", "rank": 1, "group": "ELIGIBLE"}
    assert "NEW" in D._alert_pick_line(p, {"CCJ"})
    assert "NEW" not in D._alert_pick_line(p, {"UEC"})
    assert "NEW" not in D._alert_pick_line(p)
    picks = [{"ticker": "CCJ"}, {"ticker": "UEC"}]
    assert D._new_top_for("uranium", picks, {"first_run": True}) == {"CCJ", "UEC"}
    diff = {"stocks": {"uranium": {"new_in_top": ["UEC"]}}}
    assert D._new_top_for("uranium", picks, diff) == {"UEC"}
    assert D._new_top_for("copper", picks, diff) == set()


# ---------------------------------------------------------------- 프로세스 그래프 감사 (2026-11-19)


@dataclass
class _Gate:
    portfolio_eligible: bool


@dataclass
class _Res:
    gate: _Gate


def _fake_l3(monkeypatch: pytest.MonkeyPatch, order: list[str], eligible: set[str]) -> None:
    """판별 경로의 L3 진입점을 기록만 하는 가짜로 — LLM 도 `claude` 도 없다."""
    import msa.l3.contracts as C
    import msa.l3.pipeline as P
    import msa.l3.providers as PV

    monkeypatch.setattr("shutil.which", lambda name: f"/fake/bin/{name}")

    def snapshot(scan: Any, out_root: Path | None = None) -> Path:
        order.append("snapshot")
        d = paths().scans / str(scan.meta["asof"])
        d.mkdir(parents=True, exist_ok=True)
        (d / "scoreboard.csv").write_text("theme\n", encoding="utf-8")  # latest_scan_dir 의 표지
        return d

    def inputs(theme: str, **kw: Any) -> str:
        order.append(f"inputs:{theme}")
        return theme

    def research(theme: str, provider: Any, **kw: Any) -> _Res:
        order.append(f"research:{theme}:write={kw['write']}")
        return _Res(_Gate(theme in eligible))

    monkeypatch.setattr(D, "write_scan_snapshot", snapshot)
    monkeypatch.setattr(C, "assemble_inputs", inputs)
    monkeypatch.setattr(P, "run_research", research)
    monkeypatch.setattr(PV, "make_provider", lambda *a, **k: None)


def test_daily_research_saves_todays_scan_before_l3_reads_it(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """P1 — 일간 스캔은 메모리에만 있고 L3 입력은 디스크의 최신 스캔을 읽는다. 저장하지 않으면
    오늘 점수로 고른 테마를 주간 실행이 남긴 지난 스캔으로 판별한다."""
    order: list[str] = []
    _fake_l3(monkeypatch, order, eligible={"t_b"})
    res = D.run_daily(asof=ASOF1, top_k=3, readme=env["readme"], audit=False)
    assert order[0] == "snapshot", order  # L3 입력 조립보다 먼저
    assert order[1:] == [
        "inputs:t_a",
        "research:t_a:write=True",
        "inputs:t_b",
        "research:t_b:write=True",  # 편입 가능이 나오면 멈춘다 — t_c 는 판별하지 않는다
    ]
    step = res.report.step("research")
    assert step is not None and step.status == "ok"
    assert f"L3 입력 스캔 {ASOF1}" in step.reason


def test_daily_research_refuses_when_l3_would_read_another_scan(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """저장했다는 것과 L3 가 그것을 고른다는 것은 다른 사실이다. asof 를 스토어 최종일로 내린
    날(데이터 08-20, 요청 08-21)에 08-21 스캔이 이미 디스크에 있으면 L3 는 그것을 읽는다."""
    order: list[str] = []
    _fake_l3(monkeypatch, order, eligible=set())
    env["data"]["scan_meta"] = {"asof": "2026-08-20", "asof_clamped": True}
    later = paths().scans / ASOF1
    later.mkdir(parents=True)
    (later / "scoreboard.csv").write_text("theme\n", encoding="utf-8")
    res = D.run_daily(asof=ASOF1, top_k=3, readme=env["readme"], audit=False)
    assert order == ["snapshot"]  # L3 입력 조립·LLM 호출 없음
    step = res.report.step("research")
    assert step is not None and step.status == "failed"
    assert "2026-08-20" in step.reason and ASOF1 in step.reason


def test_daily_no_write_does_not_call_the_llm(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """P2 — no-write 면 판별 결과를 저장할 수 없다. 예전에는 그래도 LLM 을 불렀고(테마당 몇
    분), 결과는 버려져 다이제스트에 반영되지도 않았다."""
    order: list[str] = []
    _fake_l3(monkeypatch, order, eligible=set())
    res = D.run_daily(asof=ASOF1, top_k=3, write=False, readme=env["readme"])
    assert order == []
    step = res.report.step("research")
    assert step is not None and step.status == "skipped" and "no-write" in step.reason


def test_audit_that_failed_for_every_theme_is_not_ok(env: dict[str, Any]) -> None:
    """P3 — 편입 가능 테마 전부의 실사가 오류여도 단계가 ok 였다."""
    report = D.RunReport(cadence="daily", asof=ASOF1, started_at="", write=True, state_root="")
    digest: dict[str, Any] = {"judged": [{"theme": "t_a", "portfolio_eligible": True}]}
    D._audit_eligible(report, digest, ASOF1, enabled=True)  # 논지 파일이 없다 → 오류
    step = report.step("audit")
    assert step is not None and step.status == "failed"
    assert step.details["failed"] == {"t_a": "논지를 찾지 못했다"}
    assert any("audit t_a" in n for n in report.notes)


def test_daily_leaves_its_step_table_in_state_runs(env: dict[str, Any]) -> None:
    """P4 — 월간·주간은 단계 표를 남기는데 일간만 stdout 에만 있었다."""
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    out = env["state"] / "runs" / ASOF1
    js = json.loads((out / "daily-run.json").read_text(encoding="utf-8"))
    assert js["cadence"] == "daily"
    assert [s["name"] for s in js["steps"]] == list(D.DAILY_STEPS)
    assert js["steps"] == res.report.as_dict()["steps"]
    assert "# 일간 실행" in (out / "daily-report.md").read_text(encoding="utf-8")


def test_daily_scan_failure_is_recorded_without_a_digest(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(**kw: Any) -> Any:
        raise RuntimeError("커버리지 감사 실패")

    monkeypatch.setattr(D, "run_scan", boom)
    D.run_daily(asof=ASOF1, readme=env["readme"], research=False)
    js = json.loads((env["state"] / "runs" / ASOF1 / "daily-run.json").read_text(encoding="utf-8"))
    assert js["stopped"] and js["exit_code"] == 1
    assert not (env["state"] / "daily").exists()  # 다이제스트 자리는 비워 둔다


def test_daily_no_write_leaves_no_step_table(env: dict[str, Any]) -> None:
    D.run_daily(asof=ASOF1, top_k=2, write=False, readme=env["readme"], research=False)
    assert not (env["state"] / "runs").exists()


# ---------------------------------------------------------------- 트리아지 뒤 블록 격리 (#34)

#: 주입 지점 → (단계 이름, 그 실패 때문에 건너뛰어야 하는 뒤 블록, 실패를 적어야 하는 뒤 단계).
#: 관문 체인(`sector`)은 앞 블록을 전부 읽고, 리스크는 트리아지 줄을 읽는다. 레짐·종목 노트는
#: 트리아지의 **선택** 입력이라(없으면 계수 1.0 · J = J_theme) 트리아지는 돌되 그 사실을 적는다.
_POST_TRIAGE_BLOCKS: dict[str, tuple[str, set[str], set[str]]] = {
    "_balance_block": ("balance", {"sector"}, {"regime"}),
    "_regime_block": ("regime", {"sector"}, {"triage"}),
    "_stock_notes_block": ("stock_notes", set(), {"triage"}),
    "build_triage_block": ("triage", {"risk", "sector"}, set()),
    "_risk_block": ("risk", set(), set()),
    "_scan_pools": ("scan_all", {"sector"}, set()),
    "_sector_block": ("sector", set(), set()),
}


@pytest.mark.parametrize("fn", sorted(_POST_TRIAGE_BLOCKS))
def test_post_triage_block_failure_is_isolated_and_reported(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch, fn: str
) -> None:
    """#34 — 트리아지 뒤 블록 하나의 예외가 실행 전체를 죽이고 `daily-run.json` 도 안 남겼다."""
    name, skipped, noted = _POST_TRIAGE_BLOCKS[fn]

    def boom(*a: Any, **kw: Any) -> Any:
        raise RuntimeError(f"주입된 실패 {fn}")

    monkeypatch.setattr(D, fn, boom)
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    assert res.exit_code == 0

    js = json.loads((env["state"] / "runs" / ASOF1 / "daily-run.json").read_text(encoding="utf-8"))
    steps = {s["name"]: s for s in js["steps"]}
    assert steps[name]["status"] == "failed", steps[name]
    assert "주입된 실패" in steps[name]["reason"]
    for dep in skipped:
        assert steps[dep]["status"] == "skipped", (dep, steps.get(dep))
        assert name in steps[dep]["reason"]
    for dep in noted:
        # 선택 입력이 실패한 뒤 블록은 돌되, 무엇 없이 계산했는지를 블록과 비고에 적는다
        assert any(name in n and dep in n for n in js["notes"]), js["notes"]
    # 뒤 단계가 끝까지 돌았다
    assert steps["readme"]["status"] == "ok"

    dj = json.loads((env["state"] / "daily" / ASOF1 / "digest.json").read_text(encoding="utf-8"))
    # 조용한 빈 값이 아니라 **표시된** 빈 값 — 무엇이 왜 비었는지 다이제스트가 든다
    assert "주입된 실패" in dj["failed_blocks"][name]
    for dep in skipped:
        assert name in dj["failed_blocks"][dep]
        assert dj[dep]["failed"]
    for dep in noted:
        assert name in dj[dep]["inputs_failed"]
    if name not in {"scan_all", "stock_notes"}:  # 이 둘은 테마·티커 지도라 `failed_blocks` 만
        assert "주입된 실패" in dj[name]["failed"]
    assert "주입된 실패" in res.digest_md


def test_daily_without_block_failures_marks_none(env: dict[str, Any]) -> None:
    """실패가 없어도 칸은 있다 — "안 읽었다" 와 "실패 0건" 은 다른 말이다."""
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    assert res.digest["failed_blocks"] == {}
    assert [s.name for s in res.report.steps] == list(D.DAILY_STEPS)


def test_triage_csv_failure_is_reported_and_csv_not_written(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **kw: Any) -> str:
        raise ValueError("CSV 주입")

    monkeypatch.setattr(D, "render_triage_csv", boom)
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    step = res.report.step("triage")
    assert step is not None and step.status == "failed" and "CSV 주입" in step.reason
    assert not (env["state"] / "daily" / ASOF1 / "triage.csv").exists()
    assert "CSV 주입" in res.digest["failed_blocks"]["triage_csv"]
    assert (env["state"] / "runs" / ASOF1 / "daily-run.json").exists()


def test_digest_alert_failure_is_a_failed_send_step(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **kw: Any) -> Any:
        raise RuntimeError("문구 위반 주입")

    monkeypatch.setattr(D, "build_digest_alert", boom)
    res = D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False, send=True)
    step = res.report.step("send")
    assert step is not None and step.status == "failed" and "문구 위반 주입" in step.reason
    assert res.telegram == "failed"
    js = json.loads((env["state"] / "runs" / ASOF1 / "daily-run.json").read_text(encoding="utf-8"))
    assert js["exit_code"] == 0
    assert any(s["name"] == "send" and s["status"] == "failed" for s in js["steps"])


def test_unexpected_exception_still_leaves_the_step_table(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """가드 밖에서 예외가 나도 `daily-run.json` 은 남는다 (`finally`). 예외는 삼키지 않는다."""

    def boom(*a: Any, **kw: Any) -> None:
        raise RuntimeError("예상 밖 예외")

    monkeypatch.setattr(D, "_update_readme", boom)
    with pytest.raises(RuntimeError, match="예상 밖 예외"):
        D.run_daily(asof=ASOF1, top_k=2, readme=env["readme"], research=False)
    js = json.loads((env["state"] / "runs" / ASOF1 / "daily-run.json").read_text(encoding="utf-8"))
    assert js["stopped"] and js["exit_code"] == 1
    assert "예상 밖 예외" in js["stopped_reason"]
    assert {s["name"] for s in js["steps"]} >= set(D.DAILY_STEPS)


def test_balance_block_reads_each_survey_once_and_counts_unreadable(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """두 번째 루프가 같은 파일을 가드 없이 다시 읽었다 — 그 사이 깨지면 실행 전체가 죽었다.
    읽지 못한 조사는 조용히 버리지 않고 센다 (`CLAUDE.md` §2)."""
    from msa.l35 import balance as balance_mod

    root = paths().balance
    root.mkdir(parents=True)
    for th in ("t_a", "t_b"):
        (root / f"{th}.balance.yaml").write_text("theme: x\n", encoding="utf-8")
    calls: list[str] = []

    def read(_root: Path, theme: str) -> dict[str, Any] | None:
        calls.append(theme)
        if theme == "t_b":
            raise ValueError("손으로 고친 yaml")
        return {"theme": theme, "balance": {"verdict": "tightening"}}

    monkeypatch.setattr(balance_mod, "read", read)
    monkeypatch.setattr(balance_mod, "summarize_theme", lambda doc, today=None: "요약")
    block = D._balance_block({"judged": []})
    assert calls == ["t_a", "t_b"]
    assert block["surveyed"] == ["t_a"]
    assert block["verdicts"] == {"t_a": "tightening"}
    assert block["unreadable"] == {"t_b": "ValueError: 손으로 고친 yaml"}
