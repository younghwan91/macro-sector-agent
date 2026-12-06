"""`msa.settings` — 환경변수 이름 한 곳·호출 시점 읽기·비밀 숨김 (`docs/29`).

이름이 문자열로 여러 파일에 흩어져 있으면 하나를 고칠 때 나머지가 조용히 옛 이름을 읽는다.
그래서 이름 목록이 `ARCHITECTURE.md` §6 표와 같은지, `src/` 에 이름 문자열로 환경을 읽는 곳이
다시 생기지 않았는지를 여기서 본다.
"""

from __future__ import annotations

import ast
import re
from datetime import date
from pathlib import Path

import pytest

from msa.config import paths
from msa.data.edgar import SEC_UA_ENV, sec_user_agent
from msa.io_schemas import AlertJson, RunJson, RunStepJson
from msa.l3.providers import ModelConfig
from msa.ops.alerts import Alert, AlertKind
from msa.pipeline.run import RunReport, StepResult
from msa.settings import (
    ANTHROPIC_KEY_ENVS,
    ENV_FRED_API_KEY,
    ENV_L3_MODEL_STANDARD,
    ENV_L3_MODEL_TOP,
    ENV_NAMES,
    ENV_SEC_USER_AGENT,
    ENV_TELEGRAM_CHAT_ID,
    ENV_TELEGRAM_TOKEN,
    anthropic_key_present,
    env_value,
    load_settings,
)
from msa.vendor.telegram import ENV_CHAT_ID, ENV_TOKEN, TelegramConfig, telegram_config

ROOT = Path(__file__).resolve().parent.parent


def _clear(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ENV_NAMES:
        monkeypatch.delenv(k, raising=False)


# ---------------------------------------------------------------- 이름


def test_names_are_unique_and_match_architecture_table() -> None:
    assert len(set(ENV_NAMES)) == len(ENV_NAMES)
    text = (ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    section = text.split("## 6. 환경변수", 1)[1].split("\n## 7.", 1)[0]
    documented = re.findall(r"^\| `([A-Z][A-Z0-9_]*)` \|", section, flags=re.MULTILINE)
    assert set(documented) == set(ENV_NAMES)


def test_legacy_aliases_still_point_at_the_same_names() -> None:
    assert ENV_TOKEN == ENV_TELEGRAM_TOKEN == "MSA_TELEGRAM_TOKEN"
    assert ENV_CHAT_ID == ENV_TELEGRAM_CHAT_ID == "MSA_TELEGRAM_CHAT_ID"
    assert SEC_UA_ENV == ENV_SEC_USER_AGENT == "MSA_SEC_USER_AGENT"
    assert ANTHROPIC_KEY_ENVS == ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")


def _is_environ(node: ast.expr) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "environ"


def _is_env_name(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and node.value in ENV_NAMES


def _reads_env_literal(node: ast.AST) -> bool:
    """`os.environ.get("X")`·`.pop("X")`·`os.environ["X"]` 이고 X 가 `ENV_NAMES` 에 있다."""
    if isinstance(node, ast.Subscript):
        return _is_environ(node.value) and _is_env_name(node.slice)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args:
        return (
            node.func.attr in ("get", "pop", "setdefault")
            and _is_environ(node.func.value)
            and _is_env_name(node.args[0])
        )
    return False


def test_src_does_not_read_env_names_as_string_literals() -> None:
    """읽는 곳은 `msa.settings` 상수와 `env_value` 를 쓴다 — 이름이 다시 흩어지지 않게."""
    bad: list[str] = []
    for f in sorted((ROOT / "src" / "msa").rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        rel = f.relative_to(ROOT).as_posix()
        bad += [f"{rel}:{n.lineno}" for n in ast.walk(tree) if _reads_env_literal(n)]
    assert bad == []


# ---------------------------------------------------------------- 읽기 규칙


def test_defaults_when_nothing_is_set() -> None:
    s = load_settings({})
    assert s.fred_api_key is None
    assert s.anthropic_key_present is False
    assert s.l3_model_top is None and s.l3_model_standard is None
    assert s.telegram_token is None and s.telegram_chat_id is None
    assert s.sec_user_agent is None
    assert s.paths == paths(environ={})
    assert s.paths.duckdb == Path.home() / "data" / "us_micro.duckdb"


def test_blank_values_are_none_and_values_are_stripped() -> None:
    s = load_settings(
        {
            ENV_FRED_API_KEY: "   ",
            ENV_TELEGRAM_TOKEN: "",
            ENV_TELEGRAM_CHAT_ID: "  42  ",
            ENV_L3_MODEL_TOP: " claude-opus-5 ",
        }
    )
    assert s.fred_api_key is None
    assert s.telegram_token is None
    assert s.telegram_chat_id == "42"
    assert s.l3_model_top == "claude-opus-5"
    assert env_value("X", {"X": "\t"}) is None


def test_reads_at_call_time_not_import_time(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    assert load_settings().fred_api_key is None
    monkeypatch.setenv(ENV_FRED_API_KEY, "abc")
    monkeypatch.setenv("MSA_STATE", "/srv/msa-state")
    s = load_settings()
    assert s.fred_api_key == "abc"
    assert s.paths.state == Path("/srv/msa-state")


def test_anthropic_presence_matches_existing_truthiness() -> None:
    """기존 `cli research`·`doctor` 처럼 빈 문자열만 "없음" 이다."""
    assert anthropic_key_present({}) is False
    assert anthropic_key_present({"ANTHROPIC_API_KEY": ""}) is False
    assert anthropic_key_present({"ANTHROPIC_AUTH_TOKEN": "t"}) is True
    assert load_settings({"ANTHROPIC_API_KEY": "k"}).anthropic_key_present is True


def test_repr_hides_secret_values() -> None:
    s = load_settings(
        {
            ENV_FRED_API_KEY: "fred-secret-123",
            ENV_TELEGRAM_TOKEN: "tg-secret-456",
            ENV_TELEGRAM_CHAT_ID: "42",
            ENV_SEC_USER_AGENT: "Jane jane@example.com",
            "ANTHROPIC_API_KEY": "sk-ant-secret-789",
        }
    )
    text = repr(s)
    for secret in ("fred-secret-123", "tg-secret-456", "jane@example.com", "sk-ant-secret-789"):
        assert secret not in text
    assert "telegram_chat_id='42'" in text
    assert s.telegram_token == "tg-secret-456"  # 값은 그대로 들고 있다 — 숨기는 것은 repr 뿐


def test_settings_is_frozen() -> None:
    s = load_settings({})
    with pytest.raises(AttributeError):
        s.fred_api_key = "x"  # type: ignore[misc]


# ---------------------------------------------------------------- 옮긴 읽는 곳


def test_telegram_config_honors_names(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    assert telegram_config() is None
    monkeypatch.setenv(ENV_TELEGRAM_TOKEN, " tok ")
    assert telegram_config() is None
    monkeypatch.setenv(ENV_TELEGRAM_CHAT_ID, "7")
    assert telegram_config() == TelegramConfig("tok", "7")
    monkeypatch.setenv(ENV_TELEGRAM_CHAT_ID, "   ")
    assert telegram_config() is None


def test_model_config_from_env_honors_names(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear(monkeypatch)
    assert ModelConfig.from_env() == ModelConfig()
    monkeypatch.setenv(ENV_L3_MODEL_TOP, " top-x ")
    monkeypatch.setenv(ENV_L3_MODEL_STANDARD, "   ")
    cfg = ModelConfig.from_env()
    assert cfg.top == "top-x"
    assert cfg.standard == ModelConfig().standard


def test_sec_user_agent_honors_name(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_SEC_USER_AGENT, " Jane jane@example.com ")
    assert sec_user_agent() == "Jane jane@example.com"


# ---------------------------------------------------------------- I/O 스키마


def test_run_json_keys_match_schema() -> None:
    report = RunReport(
        cadence="daily", asof="2026-01-02", started_at="", write=False, state_root=""
    )
    report.add(StepResult("scan", "ok", outputs=["a.csv"], seconds=1.23456))
    d = report.as_dict()
    assert list(d) == list(RunJson.__annotations__)
    assert set(d["steps"][0]) == set(RunStepJson.__annotations__)
    assert d["steps"][0]["seconds"] == 1.235


def test_alert_json_keys_and_order_unchanged() -> None:
    facts = {"n": 1, "nested": {"x": [1, 2]}}
    a = Alert(AlertKind.MONTHLY_REPORT, date(2026, 1, 2), "theme", None, facts, "text")
    d = a.to_json()
    assert list(d) == ["kind", "date", "theme", "ticker", "facts", "text"]
    assert list(d) == list(AlertJson.__annotations__)
    assert d["kind"] == "monthly_report" and d["date"] == "2026-01-02"
    assert d["facts"] == facts and d["facts"] is not facts  # asdict 처럼 복사본이다
