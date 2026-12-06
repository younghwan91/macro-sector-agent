"""환경변수 한 곳 — 이름 상수와 타입 있는 설정 스냅샷 (`docs/29-typed-settings.md`).

이 저장소가 읽는 환경변수 **이름**은 전부 여기 상수로 있다(`ENV_NAMES`). 읽는 곳(`config.paths`
· `telegram_config` · `ModelConfig.from_env` · `sec_user_agent` · `doctor`)은 이 상수와
`env_value` 를 쓴다 — 이름이 문자열로 여러 파일에 흩어져 있으면 하나를 고칠 때 나머지가 조용히
옛 이름을 읽는다.

규칙:

- **호출 시점에 읽는다.** `load_settings()` 는 부를 때마다 `os.environ` 을 새로 읽는다. 모듈
  임포트 시점에 고정하지 않는다 — 테스트가 `monkeypatch.setenv` 로 값을 갈아끼운다.
- 비었거나 공백뿐인 값은 `None` 이다(설정 안 함). 기존 읽는 곳과 같은 규칙이다.
- 비밀(`FRED_API_KEY` · 텔레그램 토큰)과 연락처(SEC User-Agent)는 `repr` 에 나오지 않는다 —
  `Settings` 를 로그에 찍어도 값이 새지 않는다. Anthropic 키는 값 대신 있음/없음만 든다.

판단 상수(가중치·임계값)는 여기 오지 않는다 — `msa.basis` 등록부의 근거와 함께 산다
(`CLAUDE.md` §1).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from msa.config import (
    ENV_DUCKDB,
    ENV_FRED_API_KEY,
    ENV_SHARADAR_RAW,
    ENV_STATE,
    Paths,
    env_value,
    paths,
)

#: Anthropic SDK 인증. 값은 저장소가 쓰지 않는다 — 있음/없음만 본다(SDK 가 직접 읽는다).
ENV_ANTHROPIC_API_KEY = "ANTHROPIC_API_KEY"
ENV_ANTHROPIC_AUTH_TOKEN = "ANTHROPIC_AUTH_TOKEN"
#: `claude` CLI 하위 프로세스에서 지우는 키들 (`msa.l3.claude_code._child_env`).
ANTHROPIC_KEY_ENVS: tuple[str, ...] = (ENV_ANTHROPIC_API_KEY, ENV_ANTHROPIC_AUTH_TOKEN)

#: L3 모델 덮어쓰기 (`msa.l3.providers.ModelConfig.from_env`, `ClaudeCodeProvider`).
ENV_L3_MODEL_TOP = "MSA_L3_MODEL_TOP"
ENV_L3_MODEL_STANDARD = "MSA_L3_MODEL_STANDARD"

#: 텔레그램 발신 (`msa.vendor.telegram.telegram_config`) — 둘 다 있어야 보낸다.
ENV_TELEGRAM_TOKEN = "MSA_TELEGRAM_TOKEN"
ENV_TELEGRAM_CHAT_ID = "MSA_TELEGRAM_CHAT_ID"

#: SEC EDGAR 연락처 User-Agent (`msa.data.edgar.sec_user_agent`).
ENV_SEC_USER_AGENT = "MSA_SEC_USER_AGENT"

#: 저장소가 읽는 환경변수 전부 — `ARCHITECTURE.md` §6 표와 같은 순서다.
ENV_NAMES: tuple[str, ...] = (
    ENV_DUCKDB,
    ENV_STATE,
    ENV_SHARADAR_RAW,
    ENV_FRED_API_KEY,
    ENV_ANTHROPIC_API_KEY,
    ENV_ANTHROPIC_AUTH_TOKEN,
    ENV_L3_MODEL_TOP,
    ENV_L3_MODEL_STANDARD,
    ENV_TELEGRAM_TOKEN,
    ENV_TELEGRAM_CHAT_ID,
    ENV_SEC_USER_AGENT,
)


def anthropic_key_present(environ: Mapping[str, str] | None = None) -> bool:
    """`ANTHROPIC_API_KEY` 나 `ANTHROPIC_AUTH_TOKEN` 이 비어 있지 않으면 참.

    공백을 걷지 않는다 — SDK 가 값을 그대로 읽으므로, 기존 `cli research` 경고·`doctor` 의
    판정(빈 문자열만 없음)과 같게 둔다.

    Args:
        environ: 읽을 매핑. None 이면 `os.environ`.

    Returns:
        두 이름 중 하나라도 빈 문자열이 아닌 값이 있으면 True.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    return any(env.get(k) for k in ANTHROPIC_KEY_ENVS)


@dataclass(frozen=True)
class Settings:
    """한 시점의 환경 스냅샷. 오래 들고 있지 말고 필요할 때 `load_settings()` 로 다시 읽는다.

    Attributes:
        paths: `MSA_DUCKDB`·`MSA_SHARADAR_RAW`·`MSA_STATE` 를 반영한 경로 묶음.
        fred_api_key: FRED 키. 없으면 None. repr 에 나오지 않는다.
        anthropic_key_present: Anthropic 키(둘 중 하나)가 있는지. 값은 담지 않는다.
        l3_model_top: `MSA_L3_MODEL_TOP` 덮어쓰기. 없으면 None.
        l3_model_standard: `MSA_L3_MODEL_STANDARD` 덮어쓰기. 없으면 None.
        telegram_token: 텔레그램 봇 토큰. 없으면 None. repr 에 나오지 않는다.
        telegram_chat_id: 텔레그램 채팅 ID. 없으면 None.
        sec_user_agent: SEC User-Agent(연락처). 없으면 None. repr 에 나오지 않는다.
    """

    paths: Paths
    fred_api_key: str | None = field(repr=False)
    anthropic_key_present: bool
    l3_model_top: str | None
    l3_model_standard: str | None
    telegram_token: str | None = field(repr=False)
    telegram_chat_id: str | None
    sec_user_agent: str | None = field(repr=False)


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    """환경변수를 **지금** 읽어 `Settings` 를 만든다. `environ` 을 주면 그 매핑만 본다.

    Args:
        environ: 읽을 매핑. None 이면 `os.environ`.

    Returns:
        호출 시점의 환경을 담은 `Settings`. 비었거나 공백뿐인 값은 None 이다.
    """
    env: Mapping[str, str] = os.environ if environ is None else environ
    return Settings(
        paths=paths(environ=env),
        fred_api_key=env_value(ENV_FRED_API_KEY, env),
        anthropic_key_present=anthropic_key_present(env),
        l3_model_top=env_value(ENV_L3_MODEL_TOP, env),
        l3_model_standard=env_value(ENV_L3_MODEL_STANDARD, env),
        telegram_token=env_value(ENV_TELEGRAM_TOKEN, env),
        telegram_chat_id=env_value(ENV_TELEGRAM_CHAT_ID, env),
        sec_user_agent=env_value(ENV_SEC_USER_AGENT, env),
    )


__all__ = [
    "ANTHROPIC_KEY_ENVS",
    "ENV_ANTHROPIC_API_KEY",
    "ENV_ANTHROPIC_AUTH_TOKEN",
    "ENV_DUCKDB",
    "ENV_FRED_API_KEY",
    "ENV_L3_MODEL_STANDARD",
    "ENV_L3_MODEL_TOP",
    "ENV_NAMES",
    "ENV_SEC_USER_AGENT",
    "ENV_SHARADAR_RAW",
    "ENV_STATE",
    "ENV_TELEGRAM_CHAT_ID",
    "ENV_TELEGRAM_TOKEN",
    "Settings",
    "anthropic_key_present",
    "env_value",
    "load_settings",
]
