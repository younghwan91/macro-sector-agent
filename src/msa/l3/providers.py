"""LLM 제공자 추상화 · 웹 검색 훅 · 비용 장부.

파이프라인(`pipeline.py`)은 `LLMProvider.complete()` 만 호출한다. 구현은 셋:

| 구현 | 용도 | 네트워크 |
|---|---|---|
| `AnthropicProvider` | 크레딧 경로. 공식 SDK, `ANTHROPIC_API_KEY` 필요. **haiku 만 허용** | 있음 |
| `MockProvider` | 테스트·`--dry-run`. 역할별 결정론적 산출 (요청 기록 → bear 격리 검사) | 없음 |
| `FixtureProvider` | `tests/fixtures/l3/<theme>/<role>.json` 을 읽는다 — 오프라인 전체 파이프라인
| 없음 |
| `ClaudeCodeProvider` | 로컬 `claude` CLI 하위 프로세스. **구독 인증 → 크레딧 0**
| 있음 |

**모델 배치** (`docs/05` §5): `bear`·`referee` 는 상위 모델, `supply`·`catalyst` 는 표준 모델.
이 배치는 **크레딧을 쓰지 않는 경로에만** 적용된다. 크레딧 경로(`AnthropicProvider`)는
`API_CREDIT_ALLOWED_MODELS` = haiku 만 허용하고, 다른 모델을 주면 거부한다 (2026-08-25 지시).
값은 `ModelConfig` 에 있고 환경변수 `MSA_L3_MODEL_TOP` / `MSA_L3_MODEL_STANDARD` 로 덮어쓴다.
모델 ID 는 `claude-api` 스킬 기준(2026-06 캐시): 상위 `claude-opus-5`, 표준 `claude-sonnet-5`.

**웹 검색**: `SearchTool` 프로토콜. `make_provider("anthropic")` 은 기본으로 Anthropic 서버 도구
(`web_search_20260209`, `AnthropicWebSearch`)를 단다 — 끄려면 `StubSearchTool` 을 명시적으로
넘긴다. 쿼리 수는 응답 `usage.server_tool_use.web_search_requests` 로 센다. 역할당 예산 ~15
(`docs/05` §5)
은 `SearchBudget` 이 들고 있고, 서버 도구에는 `max_uses` 로 전달된다.

**비용**: `CostLedger` 가 역할별 호출·토큰·검색 수를 센다. 리포트에 그대로 싣는다.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from msa import errors
from msa.settings import ENV_L3_MODEL_STANDARD, ENV_L3_MODEL_TOP, env_value

log = logging.getLogger(__name__)

ROLES: tuple[str, ...] = ("supply_analyst", "catalyst_analyst", "bear", "referee")
SEARCH_BUDGET_PER_ROLE = 15  # docs/05 §5 "~15 쿼리"


class ProviderError(errors.ProviderError, RuntimeError):
    """제공자가 쓸 수 있는 응답을 주지 못했다 (거부·절단·JSON 아님). 빈 응답으로 진행하지 않는다."""


class UnknownProvider(errors.RefusedInput, ValueError):
    """`--provider` 이름이 목록에 없다."""


class NotConfigured(errors.ProviderError, RuntimeError):
    """검색 도구가 연결되지 않았다. 조용히 검색 없이 진행하지 않고 호출자가 결정하게 한다."""


class BudgetExceeded(errors.ProviderError, RuntimeError):
    """역할별 검색 예산 초과."""


# ---------------------------------------------------------------- 요청/응답


@dataclass
class Usage:
    """호출 한 번(또는 누적)의 토큰·검색 사용량.

    Attributes:
        input_tokens: 입력 토큰 수.
        output_tokens: 출력 토큰 수.
        search_queries: 웹 검색 호출 수.
    """

    input_tokens: int = 0
    output_tokens: int = 0
    search_queries: int = 0

    def add(self, other: Usage) -> None:
        """다른 사용량을 이 객체에 제자리에서 더한다.

        Args:
            other: 더할 사용량.
        """
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.search_queries += other.search_queries


@dataclass(frozen=True)
class CompletionRequest:
    """제공자에 넘기는 완성 요청 하나. 제공자 구현과 무관한 공통 모양이다.

    Attributes:
        role: 역할 이름(`supply_analyst`·`bear` 등). 모델 배치와 검색 예산의 열쇠다.
        system: 시스템 프롬프트.
        messages: `{"role", "content"}` 메시지 목록.
        json_schema: 응답 JSON Schema. `None` 이면 구조화 출력을 요구하지 않는다.
        max_tokens: 최대 출력 토큰 수.
        allow_search: 웹 검색 도구를 열지 여부.
    """

    role: str
    system: str
    messages: list[dict[str, Any]]
    json_schema: dict[str, Any] | None = None
    max_tokens: int = 16_000
    allow_search: bool = True

    def as_text(self) -> str:
        """검사·로그용 — 시스템 + 메시지 본문 전체를 한 문자열로.

        Returns:
            시스템 프롬프트와 각 메시지 `content` 를 줄바꿈으로 이은 문자열. 문자열이 아닌
            `content` 는 JSON 으로 직렬화한다.
        """
        parts = [self.system]
        for m in self.messages:
            c = m.get("content")
            parts.append(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
        return "\n".join(parts)


@dataclass(frozen=True)
class CompletionResult:
    """제공자가 돌려준 완성 결과.

    Attributes:
        text: 응답 본문 텍스트.
        usage: 이 호출의 사용량.
        model: 실제로 응답한 모델 이름.
        stop_reason: 정지 사유. 모르면 `None`.
    """

    text: str
    usage: Usage
    model: str
    stop_reason: str | None = None

    def json(self) -> dict[str, Any]:
        """본문을 JSON 객체로 읽는다(`_parse_json` 의 관용 규칙을 따른다).

        Returns:
            파싱한 dict.

        Raises:
            ProviderError: JSON 으로 읽을 수 없거나 최상위가 객체가 아닐 때.
        """
        obj = _parse_json(self.text)
        if not isinstance(obj, dict):
            raise ProviderError(f"JSON 객체가 아니다: {self.text[:200]!r}")
        return obj


def _strip_trailing_commas(s: str) -> str:
    """문자열 리터럴 **밖**의 꼬리 쉼표만 지운다.

    정규식으로 전체를 훑으면 `claim` 본문 안의 `", ]"` 같은 대목까지 고쳐진다 — 문법 사고를
    고치려다 **증거의 원문을 조용히 바꾸는 것**이라 §2 의 조용한 절단과 같은 종류다.

    Args:
        s: JSON 후보 텍스트. 백슬래시 이스케이프를 따라 문자열 안팎을 가린다.

    Returns:
        `}`·`]` 앞(공백만 사이에 둔)의 쉼표를 지운 텍스트. 고칠 것이 없으면 원문과 같다.
    """
    out: list[str] = []
    in_str = esc = False
    for ch in s:
        if in_str:
            out.append(ch)
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "}]":
            j = len(out) - 1
            while j >= 0 and out[j] in " \t\r\n":
                j -= 1
            if j >= 0 and out[j] == ",":
                del out[j]
        out.append(ch)
    return "".join(out)


def _parse_json(text: str) -> Any:
    """모델 응답 텍스트를 JSON 으로 읽는다. 흔한 표기 사고만 관용한다.

    순서: 코드펜스를 벗긴 전체 → 첫 `{` 부터 마지막 `}` 까지 → 그 구간의 문자열 밖 꼬리
    쉼표를 지운 것. 어느 것이든 유효한 JSON 이어야 통과한다.

    Args:
        text: 모델 응답 본문.

    Returns:
        파싱한 JSON 값(객체가 아닐 수도 있다 — 호출자가 확인한다).

    Raises:
        ProviderError: 어느 방법으로도 JSON 으로 읽지 못했을 때.
    """
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError as e:
        # 앞뒤 서술이 붙은 경우 — 첫 '{' 부터 마지막 '}' 까지
        i, j = t.find("{"), t.rfind("}")
        cand = t[i : j + 1] if i >= 0 and j > i else t
        if cand is not t:
            try:
                return json.loads(cand)
            except json.JSONDecodeError:
                pass
        # 꼬리 쉼표 — `,}` · `,]`. **모델이 흔히 내는 표기 사고이고 데이터는 모호하지 않다.**
        # 2026-08-29 실측: `life_science_tools` 판별이 12분 돌다 referee 의 trailing comma
        # 하나로 두 번 다 죽었다. 내용이 아니라 문법 장식 때문에 라운드를 버리는 것은
        # 아깝고, 이것을 고쳐도 **잘못된 값을 받아들이는 것이 아니다** — 쉼표를 지운 뒤에도
        # 나머지가 유효한 JSON 이어야 통과한다.
        fixed = _strip_trailing_commas(cand)
        if fixed != cand:
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                pass
        raise ProviderError(f"응답을 JSON 으로 읽지 못했다: {e}") from e


class LLMProvider(Protocol):
    """파이프라인이 아는 유일한 제공자 계약.

    Attributes:
        name: 제공자 이름(리포트·녹화에 쓴다).
    """

    name: str

    def complete(self, request: CompletionRequest) -> CompletionResult:
        """요청 하나를 완성한다.

        Args:
            request: 완성 요청.

        Returns:
            응답 텍스트와 사용량.

        Raises:
            ProviderError: 쓸 수 있는 응답을 받지 못했을 때. 빈 응답으로 대신하지 않는다.
        """
        ...


# ---------------------------------------------------------------- 검색 도구


@dataclass(frozen=True)
class SearchHit:
    """클라이언트 측 검색 결과 하나.

    Attributes:
        title: 문서 제목.
        url: 문서 URL.
        snippet: 본문 발췌.
        date: 문서 발행일. 모르면 `None`.
    """

    title: str
    url: str
    snippet: str
    date: str | None = None


class SearchTool(Protocol):
    """검색 훅. 클라이언트 측 도구면 `search()` 를, 서버 측 도구면 `provider_tool_spec()` 을
    구현한다.

    Attributes:
        name: 검색 도구 이름.
    """

    name: str

    def search(self, query: str, *, role: str) -> list[SearchHit]:
        """클라이언트 측에서 검색을 한 번 돌린다.

        Args:
            query: 검색어.
            role: 예산을 매길 역할 이름.

        Returns:
            검색 결과 목록.
        """
        ...

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None:
        """제공자 요청의 `tools` 에 실을 서버 도구 스펙.

        Args:
            max_uses: 이 호출에서 허용할 최대 검색 횟수.

        Returns:
            서버 도구 스펙 dict. 서버 측 도구가 아니면 `None`.
        """
        ...


class StubSearchTool:
    """검색 미설정. `search()` 는 `NotConfigured` 를 던지고, 서버 도구 스펙도 없다."""

    name = "none"

    def search(self, query: str, *, role: str) -> list[SearchHit]:
        """항상 거부한다 — 검색 없이 조용히 진행하지 않게.

        Args:
            query: 검색어(쓰지 않는다).
            role: 역할 이름(쓰지 않는다).

        Raises:
            NotConfigured: 항상.
        """
        raise NotConfigured(
            "웹 검색 도구가 연결되지 않았다 — Anthropic 서버 도구(AnthropicWebSearch) 또는 "
            "외부 검색 어댑터를 SearchTool 로 넘겨라. 검색 없이 돌리면 evidence 가 LLM 기억에 "
            "의존한다."
        )

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None:
        """서버 도구가 없다.

        Args:
            max_uses: 최대 검색 횟수(쓰지 않는다).

        Returns:
            항상 `None`.
        """
        return None


class AnthropicWebSearch:
    """Anthropic 서버 측 웹 검색 (`web_search_20260209`). 클라이언트 측 `search()` 는 없다."""

    name = "anthropic_web_search"

    def __init__(self, allowed_domains: list[str] | None = None) -> None:
        """검색 도메인 제한을 정한다.

        Args:
            allowed_domains: 허용 도메인 목록. `None`·빈 목록이면 제한하지 않는다.
        """
        self.allowed_domains = allowed_domains

    def search(self, query: str, *, role: str) -> list[SearchHit]:
        """클라이언트 측 검색은 없다 — 모델이 서버 도구를 직접 부른다.

        Args:
            query: 검색어(쓰지 않는다).
            role: 역할 이름(쓰지 않는다).

        Raises:
            NotConfigured: 항상.
        """
        raise NotConfigured("서버 측 도구다 — 모델이 직접 호출한다. 클라이언트 search() 는 없다.")

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None:
        """`web_search_20260209` 서버 도구 스펙.

        Args:
            max_uses: 이 호출에서 허용할 최대 검색 횟수.

        Returns:
            `type`·`name`·`max_uses` 와, 지정됐으면 `allowed_domains` 를 담은 dict.
        """
        spec: dict[str, Any] = {
            "type": "web_search_20260209",
            "name": "web_search",
            "max_uses": max_uses,
        }
        if self.allowed_domains:
            spec["allowed_domains"] = self.allowed_domains
        return spec


class SearchBudget:
    """역할당 검색 예산. 서버 도구에는 `max_uses` 로, 클라이언트 도구에는 `charge()` 로 강제한다."""

    def __init__(self, per_role: int = SEARCH_BUDGET_PER_ROLE) -> None:
        """역할당 예산을 정하고 사용량 장부를 비운다.

        Args:
            per_role: 역할 하나가 쓸 수 있는 검색 횟수.
        """
        self.per_role = per_role
        self.used: Counter[str] = Counter()

    def remaining(self, role: str) -> int:
        """역할에 남은 검색 횟수.

        Args:
            role: 역할 이름.

        Returns:
            남은 횟수. 이미 넘겼으면 0.
        """
        return max(0, self.per_role - self.used[role])

    def charge(self, role: str, n: int = 1) -> None:
        """검색 사용량을 매긴다. 예산을 넘기면 매기지 않고 거부한다.

        Args:
            role: 역할 이름.
            n: 이번에 쓴 검색 횟수.

        Raises:
            BudgetExceeded: 매기면 역할 예산을 넘을 때.
        """
        if self.used[role] + n > self.per_role:
            raise BudgetExceeded(
                f"{role}: 검색 예산 {self.per_role} 초과 (사용 {self.used[role]} + {n})"
            )
        self.used[role] += n


# ---------------------------------------------------------------- 비용 장부

#: USD / 1M 토큰 (claude-api 스킬 캐시 2026-06). 추정치이며 리포트에 "추정" 으로 표기된다.
PRICE_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5": (3.0, 15.0),
    "claude-fable-5": (10.0, 50.0),
    "claude-haiku-4-5": (1.0, 5.0),
}


@dataclass
class CostLedger:
    """역할별 호출·토큰·검색 수 장부. 리포트에 그대로 싣는다.

    Attributes:
        calls: 역할별 호출 수. 기본 4역할이 0 으로 들어 있다.
        usage: 역할별 누적 사용량.
        models: 역할별 마지막으로 응답한 모델 이름.
    """

    calls: dict[str, int] = field(default_factory=lambda: dict.fromkeys(ROLES, 0))
    usage: dict[str, Usage] = field(default_factory=lambda: {r: Usage() for r in ROLES})
    models: dict[str, str] = field(default_factory=dict)

    def record(self, role: str, result: CompletionResult) -> None:
        """호출 한 번을 장부에 싣는다.

        Args:
            role: 역할 이름. 처음 보는 역할이면 새 칸을 만든다.
            result: 그 호출의 결과(사용량·모델).
        """
        self.calls[role] = self.calls.get(role, 0) + 1
        self.usage.setdefault(role, Usage()).add(result.usage)
        self.models[role] = result.model

    def total(self) -> Usage:
        """모든 역할의 사용량 합.

        Returns:
            새 `Usage` 객체.
        """
        t = Usage()
        for u in self.usage.values():
            t.add(u)
        return t

    def estimated_usd(self) -> float | None:
        """`PRICE_PER_MTOK` 로 추정한 비용(USD). 리포트에는 "추정" 으로 싣는다.

        Returns:
            가격표에 있는 모델의 입력·출력 토큰 비용 합. 가격을 아는 모델이 하나도
            없으면 `None`(0 이 아니다).
        """
        total = 0.0
        known = False
        for role, u in self.usage.items():
            m = self.models.get(role)
            if m in PRICE_PER_MTOK:
                known = True
                pin, pout = PRICE_PER_MTOK[m]
                total += u.input_tokens / 1e6 * pin + u.output_tokens / 1e6 * pout
        return total if known else None

    def rows(self) -> list[dict[str, Any]]:
        """리포트 표의 행. `ROLES` 순서로, 사용량 칸이 있는 역할만.

        Returns:
            역할별 `role`·`model`·`calls`·토큰·`search_queries`·`search_budget` dict 목록.
            모델을 모르면 `"—"`.
        """
        return [
            {
                "role": r,
                "model": self.models.get(r, "—"),
                "calls": self.calls.get(r, 0),
                "input_tokens": self.usage[r].input_tokens,
                "output_tokens": self.usage[r].output_tokens,
                "search_queries": self.usage[r].search_queries,
                "search_budget": SEARCH_BUDGET_PER_ROLE,
            }
            for r in ROLES
            if r in self.usage
        ]


# ---------------------------------------------------------------- 모델 배치


@dataclass(frozen=True)
class ModelConfig:
    """`docs/05` §5 모델 배치. 상위 = bear·referee, 표준 = supply·catalyst.

    Attributes:
        top: bear·referee 가 쓰는 상위 모델 ID.
        standard: 그 밖의 역할이 쓰는 표준 모델 ID.
        effort_top: 상위 모델 역할의 effort.
        effort_standard: 표준 모델 역할의 effort.
    """

    top: str = "claude-opus-5"
    standard: str = "claude-sonnet-5"
    effort_top: str = "high"
    effort_standard: str = "medium"

    @classmethod
    def from_env(cls) -> ModelConfig:
        """환경변수 `MSA_L3_MODEL_TOP`·`MSA_L3_MODEL_STANDARD` 로 모델을 덮어쓴 배치.

        Returns:
            비었거나 없는 환경변수는 클래스 기본 모델을 쓴다. effort 는 기본값 그대로다.
        """
        return cls(
            top=env_value(ENV_L3_MODEL_TOP) or cls.top,
            standard=env_value(ENV_L3_MODEL_STANDARD) or cls.standard,
        )

    def model_for(self, role: str) -> str:
        """역할이 쓸 모델 ID.

        Args:
            role: 역할 이름.

        Returns:
            `bear`·`referee` 면 `top`, 그 밖은 `standard`.
        """
        return self.top if role in ("bear", "referee") else self.standard

    def effort_for(self, role: str) -> str:
        """역할이 쓸 effort.

        Args:
            role: 역할 이름.

        Returns:
            `bear`·`referee` 면 `effort_top`, 그 밖은 `effort_standard`.
        """
        return self.effort_top if role in ("bear", "referee") else self.effort_standard


#: **API 크레딧으로 부를 수 있는 모델** (사용자 지시 2026-08-25). 크레딧을 쓰는 경로는
#: haiku 만 허용한다. 구독 인증(`ClaudeCodeProvider` 기본값)에는 적용되지 않는다 —
#: 거기서는 크레딧이 나가지 않으므로 `bear`·`referee` 가 상위 모델을 그대로 쓴다.
API_CREDIT_ALLOWED_MODELS: tuple[str, ...] = ("claude-haiku-4-5",)

#: 구독 경로(`ClaudeCodeProvider`)의 기본 배치. **역할 구분 없이 전부 sonnet**
#: (사용자 지시 2026-08-25). 실측에서 `bear`(opus·high) 한 역할이 9분으로 sonnet 역할의
#: 3배가 걸렸고, 그것이 라운드 전체의 병목이었다 — 뒤의 `referee` 가 앞의 셋을 기다리기
#: 때문에 병렬로 돌려도 이 시간은 줄지 않는다.
#: **깊이(effort)는 낮추지 않는다** — `bear`·`referee` 는 여전히 high 다. 바꾼 것은
#: 모델뿐이고, 판별의 엄격함을 담당하는 것은 게이트와 스키마이지 모델 등급이 아니다.
SUBSCRIPTION_MODELS = ModelConfig(
    top="claude-sonnet-5",
    standard="claude-sonnet-5",
    effort_top="high",
    effort_standard="medium",
)

#: 크레딧 경로의 기본 배치. 역할 구분 없이 전부 haiku 다.
HAIKU_ONLY = ModelConfig(
    top="claude-haiku-4-5",
    standard="claude-haiku-4-5",
    effort_top="high",
    effort_standard="medium",
)


def enforce_api_credit_models(models: ModelConfig) -> None:
    """크레딧 경로가 허용 모델만 쓰는지 확인한다. 환경변수 덮어쓰기도 여기서 걸린다.

    조용히 haiku 로 낮추지 않는다 — 요청한 모델과 실제로 돈 모델이 다르면 그것은
    `CLAUDE.md` §2 가 금지하는 조용한 절단이다. 틀렸으면 멈추고 말한다.

    Args:
        models: 검사할 모델 배치(`top`·`standard`).

    Raises:
        ProviderError: `API_CREDIT_ALLOWED_MODELS` 밖의 모델이 하나라도 있을 때.
    """
    bad = sorted({m for m in (models.top, models.standard) if m not in API_CREDIT_ALLOWED_MODELS})
    if bad:
        raise ProviderError(
            f"API 크레딧으로는 {list(API_CREDIT_ALLOWED_MODELS)} 만 허용된다 (2026-08-25 지시) — "
            f"요청된 모델: {bad}. 상위 모델을 쓰려면 크레딧을 쓰지 않는 경로로 돌려라: "
            "`--provider claude_code`. 환경변수 MSA_L3_MODEL_TOP / MSA_L3_MODEL_STANDARD 를 "
            "확인하라."
        )


# ---------------------------------------------------------------- 구현 1: Anthropic


class AnthropicProvider:
    """공식 `anthropic` SDK. 키는 `ANTHROPIC_API_KEY`(또는 `ant auth login` 프로필)로 SDK 가 푼다.

    구조화 출력은 `output_config.format` (json_schema), 사고는 adaptive, 깊이는
    `output_config.effort`.
    검색은 `SearchTool.provider_tool_spec()` 이 주는 서버 도구를 `tools` 에 싣는다.
    """

    name = "anthropic"

    def __init__(
        self,
        models: ModelConfig | None = None,
        search: SearchTool | None = None,
        budget: SearchBudget | None = None,
        client: Any | None = None,
    ) -> None:
        """모델·검색·예산을 정한다. SDK 클라이언트는 첫 호출 때 만든다.

        Args:
            models: 모델 배치. `None` 이면 `HAIKU_ONLY`.
            search: 검색 도구. `None` 이면 `StubSearchTool`(서버 도구 없음).
            budget: 역할별 검색 예산. `None` 이면 기본 `SearchBudget()`.
            client: 주입할 `anthropic.Anthropic` 호환 클라이언트(테스트용).

        Raises:
            ProviderError: 크레딧 경로에서 허용되지 않은 모델을 줬을 때.
        """
        # 크레딧 경로다. 기본은 haiku, 다른 모델을 명시하면 거부한다 (§ 정책 상수).
        self.models = models or HAIKU_ONLY
        enforce_api_credit_models(self.models)
        self.search = search or StubSearchTool()
        self.budget = budget or SearchBudget()
        self._client = client
        self._lock = threading.Lock()  # 역할 병렬 호출 시 클라이언트를 한 번만 만든다

    def _get_client(self) -> Any:
        """SDK 클라이언트를 처음 한 번만 만든다(잠금으로 병렬 호출을 막는다).

        Returns:
            주입된 클라이언트, 없으면 새 `anthropic.Anthropic()`.

        Raises:
            ProviderError: `anthropic` 패키지가 설치돼 있지 않을 때.
        """
        with self._lock:
            if self._client is None:
                try:
                    import anthropic
                except ImportError as e:  # pragma: no cover
                    raise ProviderError("`anthropic` 패키지가 없다 — `uv add anthropic`") from e
                self._client = anthropic.Anthropic()
            return self._client

    def complete(self, request: CompletionRequest) -> CompletionResult:
        """Messages API 를 한 번 부른다.

        스키마가 있으면 `output_config.format` 으로 구조화 출력을 요구하고, haiku 가
        아니면 adaptive thinking 을 켠다. 검색이 허용되면 남은 예산을 `max_uses` 로 삼아
        서버 도구를 싣고, 실제 검색 수를 예산 장부에 더한다.

        Args:
            request: 완성 요청.

        Returns:
            텍스트 블록을 이은 본문과 사용량.

        Raises:
            ProviderError: 모델이 거부했거나(`refusal`) `max_tokens` 에서 잘렸을 때.
        """
        client = self._get_client()
        model = self.models.model_for(request.role)
        kwargs: dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": request.messages,
            "output_config": {"effort": self.models.effort_for(request.role)},
        }
        if not model.startswith("claude-haiku"):
            # haiku 는 adaptive thinking 을 받지 않는다 — 실측 400
            # ("adaptive thinking is not supported", 2026-08-24).
            kwargs["thinking"] = {"type": "adaptive"}
        if request.json_schema is not None:
            kwargs["output_config"]["format"] = {
                "type": "json_schema",
                "schema": request.json_schema,
            }
        if request.allow_search:
            spec = self.search.provider_tool_spec(max_uses=self.budget.remaining(request.role))
            if spec is not None:
                kwargs["tools"] = [spec]
        resp = client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise ProviderError(
                f"{request.role}: 모델이 거부했다 (stop_reason=refusal) — "
                f"{getattr(resp, 'stop_details', None)}"
            )
        if resp.stop_reason == "max_tokens":
            raise ProviderError(
                f"{request.role}: max_tokens={request.max_tokens} 에서 절단됐다 — 늘려서 다시"
            )
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        st = getattr(resp.usage, "server_tool_use", None)
        queries = int(getattr(st, "web_search_requests", 0) or 0) if st is not None else 0
        if queries:
            self.budget.used[request.role] += queries
        usage = Usage(
            input_tokens=int(resp.usage.input_tokens),
            output_tokens=int(resp.usage.output_tokens),
            search_queries=queries,
        )
        return CompletionResult(
            text=text, usage=usage, model=str(resp.model), stop_reason=resp.stop_reason
        )


# ---------------------------------------------------------------- 구현 2: Mock


class MockProvider:
    """결정론적 응답. `responses[role]` 이 dict 면 그대로, callable 이면 요청을 받아 dict 를 낸다.

    모든 요청을 `requests` 에 남긴다 — bear 격리 테스트가 이 기록을 검사한다.
    """

    name = "mock"

    def __init__(
        self,
        responses: dict[str, dict[str, Any] | Callable[[CompletionRequest], dict[str, Any]]]
        | None = None,
        *,
        model_name: str = "mock-model",
    ) -> None:
        """역할별 응답과 모델 이름을 정한다.

        Args:
            responses: 역할 → 응답 dict 또는 요청을 받아 dict 를 내는 함수. 없는 역할은
                `roles.default_mock_output` 으로 채운다.
            model_name: 결과에 찍을 모델 이름.
        """
        from msa.l3.roles import default_mock_output

        self._responses = responses or {}
        self._fallback = default_mock_output
        self.model_name = model_name
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> CompletionResult:
        """요청을 기록하고 역할의 결정론적 응답을 돌려준다.

        Args:
            request: 완성 요청. `self.requests` 에 쌓인다.

        Returns:
            JSON 직렬화한 응답. 토큰 수는 글자 수 / 4 로 어림한 값이고 검색은 0 이다.
        """
        self.requests.append(request)
        r = self._responses.get(request.role)
        obj: dict[str, Any]
        if r is None:
            obj = self._fallback(request)
        elif callable(r):
            obj = r(request)
        else:
            obj = r
        text = json.dumps(obj, ensure_ascii=False)
        usage = Usage(
            input_tokens=len(request.as_text()) // 4, output_tokens=len(text) // 4, search_queries=0
        )
        return CompletionResult(
            text=text, usage=usage, model=self.model_name, stop_reason="end_turn"
        )


# ---------------------------------------------------------------- 구현 3: 녹화 픽스처


class FixtureProvider:
    """`<root>/<theme>/<role>.json` 을 읽는다. 파일이 없으면 예외 — 빈 응답으로 때우지 않는다.

    파일 형식: `{"model": "...", "usage": {...}, "output": {...}}` 또는 출력 객체 자체.
    """

    name = "fixture"

    def __init__(self, root: Path, theme_id: str) -> None:
        """픽스처 위치를 정한다.

        Args:
            root: 픽스처 루트 디렉터리.
            theme_id: 읽을 테마 하위 디렉터리 이름.
        """
        self.root = Path(root)
        self.theme_id = theme_id
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> CompletionResult:
        """`<root>/<theme_id>/<role>.json` 을 읽어 응답으로 돌려준다.

        Args:
            request: 완성 요청. `self.requests` 에 쌓인다.

        Returns:
            파일의 `output`(없으면 파일 전체)을 JSON 직렬화한 응답. 녹화 형식이면 `usage`·
            `model` 도 옮기고, 아니면 빈 사용량과 `"fixture"` 모델이다.

        Raises:
            ProviderError: 픽스처 파일이 없을 때.
        """
        self.requests.append(request)
        p = self.root / self.theme_id / f"{request.role}.json"
        if not p.exists():
            raise ProviderError(f"픽스처 없음: {p}")
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict) and "output" in raw:
            out = raw["output"]
            u = raw.get("usage", {})
            usage = Usage(
                input_tokens=int(u.get("input_tokens", 0)),
                output_tokens=int(u.get("output_tokens", 0)),
                search_queries=int(u.get("search_queries", 0)),
            )
            model = str(raw.get("model", "fixture"))
        else:
            out, usage, model = raw, Usage(), "fixture"
        return CompletionResult(
            text=json.dumps(out, ensure_ascii=False),
            usage=usage,
            model=model,
            stop_reason="end_turn",
        )


def make_provider(
    kind: str,
    *,
    theme_id: str,
    fixture_root: Path | None = None,
    search: SearchTool | None = None,
    record_dir: Path | None = None,
) -> LLMProvider:
    """이름으로 제공자를 만든다.

    Args:
        kind: `claude_code`(별칭 `claude-code`·`cc`) · `anthropic` · `mock` · `fixture`.
        theme_id: 녹화·픽스처 경로에 쓸 테마 id.
        fixture_root: `fixture` 의 루트. `None` 이면 저장소의 `tests/fixtures/l3`.
        search: `anthropic` 의 검색 도구. `None` 이면 `AnthropicWebSearch` 서버 도구를 단다.
        record_dir: `claude_code` 의 픽스처 녹화 디렉터리.

    Returns:
        `LLMProvider` 구현.

    Raises:
        UnknownProvider: 알 수 없는 `kind`.
        ProviderError: 제공자 생성이 실패했을 때(예: `claude` 실행 파일이 없음).
    """
    if kind in ("claude_code", "claude-code", "cc"):
        # 로컬 CLI 하위 프로세스 — 기본으로 ANTHROPIC_API_KEY 를 지워 구독으로 돈다.
        from msa.l3.claude_code import ClaudeCodeProvider

        return ClaudeCodeProvider(record_dir=record_dir, theme_id=theme_id)
    if kind == "anthropic":
        # 검색을 명시하지 않으면 서버 도구를 단다 — 검색 없이 돌리면 evidence 가
        # LLM 기억에 의존하고, 그건 `CLAUDE.md` §3 이 금지하는 출처 없는 주장이다.
        return AnthropicProvider(search=search or AnthropicWebSearch())
    if kind == "mock":
        return MockProvider()
    if kind == "fixture":
        root = (
            fixture_root
            if fixture_root is not None
            else Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "l3"
        )
        return FixtureProvider(root, theme_id)
    raise UnknownProvider(f"알 수 없는 provider: {kind} (anthropic | claude_code | mock | fixture)")
