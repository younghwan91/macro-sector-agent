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


class NotConfigured(errors.ProviderError, RuntimeError):
    """검색 도구가 연결되지 않았다. 조용히 검색 없이 진행하지 않고 호출자가 결정하게 한다."""


class BudgetExceeded(errors.ProviderError, RuntimeError):
    """역할별 검색 예산 초과."""


# ---------------------------------------------------------------- 요청/응답


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    search_queries: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.search_queries += other.search_queries


@dataclass(frozen=True)
class CompletionRequest:
    role: str
    system: str
    messages: list[dict[str, Any]]
    json_schema: dict[str, Any] | None = None
    max_tokens: int = 16_000
    allow_search: bool = True

    def as_text(self) -> str:
        """검사·로그용 — 시스템 + 메시지 본문 전체를 한 문자열로."""
        parts = [self.system]
        for m in self.messages:
            c = m.get("content")
            parts.append(c if isinstance(c, str) else json.dumps(c, ensure_ascii=False))
        return "\n".join(parts)


@dataclass(frozen=True)
class CompletionResult:
    text: str
    usage: Usage
    model: str
    stop_reason: str | None = None

    def json(self) -> dict[str, Any]:
        obj = _parse_json(self.text)
        if not isinstance(obj, dict):
            raise ProviderError(f"JSON 객체가 아니다: {self.text[:200]!r}")
        return obj


def _strip_trailing_commas(s: str) -> str:
    """문자열 리터럴 **밖**의 꼬리 쉼표만 지운다.

    정규식으로 전체를 훑으면 `claim` 본문 안의 `", ]"` 같은 대목까지 고쳐진다 — 문법 사고를
    고치려다 **증거의 원문을 조용히 바꾸는 것**이라 §2 의 조용한 절단과 같은 종류다.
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
    name: str

    def complete(self, request: CompletionRequest) -> CompletionResult: ...


# ---------------------------------------------------------------- 검색 도구


@dataclass(frozen=True)
class SearchHit:
    title: str
    url: str
    snippet: str
    date: str | None = None


class SearchTool(Protocol):
    """검색 훅. 클라이언트 측 도구면 `search()` 를, 서버 측 도구면 `provider_tool_spec()` 을 "
    "구현한다."""

    name: str

    def search(self, query: str, *, role: str) -> list[SearchHit]: ...

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None: ...


class StubSearchTool:
    """검색 미설정. `search()` 는 `NotConfigured` 를 던지고, 서버 도구 스펙도 없다."""

    name = "none"

    def search(self, query: str, *, role: str) -> list[SearchHit]:
        raise NotConfigured(
            "웹 검색 도구가 연결되지 않았다 — Anthropic 서버 도구(AnthropicWebSearch) 또는 "
            "외부 검색 어댑터를 SearchTool 로 넘겨라. 검색 없이 돌리면 evidence 가 LLM 기억에 "
            "의존한다."
        )

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None:
        return None


class AnthropicWebSearch:
    """Anthropic 서버 측 웹 검색 (`web_search_20260209`). 클라이언트 측 `search()` 는 없다."""

    name = "anthropic_web_search"

    def __init__(self, allowed_domains: list[str] | None = None) -> None:
        self.allowed_domains = allowed_domains

    def search(self, query: str, *, role: str) -> list[SearchHit]:
        raise NotConfigured("서버 측 도구다 — 모델이 직접 호출한다. 클라이언트 search() 는 없다.")

    def provider_tool_spec(self, *, max_uses: int) -> dict[str, Any] | None:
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
        self.per_role = per_role
        self.used: Counter[str] = Counter()

    def remaining(self, role: str) -> int:
        return max(0, self.per_role - self.used[role])

    def charge(self, role: str, n: int = 1) -> None:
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
    calls: dict[str, int] = field(default_factory=lambda: dict.fromkeys(ROLES, 0))
    usage: dict[str, Usage] = field(default_factory=lambda: {r: Usage() for r in ROLES})
    models: dict[str, str] = field(default_factory=dict)

    def record(self, role: str, result: CompletionResult) -> None:
        self.calls[role] = self.calls.get(role, 0) + 1
        self.usage.setdefault(role, Usage()).add(result.usage)
        self.models[role] = result.model

    def total(self) -> Usage:
        t = Usage()
        for u in self.usage.values():
            t.add(u)
        return t

    def estimated_usd(self) -> float | None:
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
    """`docs/05` §5 모델 배치. 상위 = bear·referee, 표준 = supply·catalyst."""

    top: str = "claude-opus-5"
    standard: str = "claude-sonnet-5"
    effort_top: str = "high"
    effort_standard: str = "medium"

    @classmethod
    def from_env(cls) -> ModelConfig:
        return cls(
            top=env_value(ENV_L3_MODEL_TOP) or cls.top,
            standard=env_value(ENV_L3_MODEL_STANDARD) or cls.standard,
        )

    def model_for(self, role: str) -> str:
        return self.top if role in ("bear", "referee") else self.standard

    def effort_for(self, role: str) -> str:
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
        # 크레딧 경로다. 기본은 haiku, 다른 모델을 명시하면 거부한다 (§ 정책 상수).
        self.models = models or HAIKU_ONLY
        enforce_api_credit_models(self.models)
        self.search = search or StubSearchTool()
        self.budget = budget or SearchBudget()
        self._client = client
        self._lock = threading.Lock()  # 역할 병렬 호출 시 클라이언트를 한 번만 만든다

    def _get_client(self) -> Any:
        with self._lock:
            if self._client is None:
                try:
                    import anthropic
                except ImportError as e:  # pragma: no cover
                    raise ProviderError("`anthropic` 패키지가 없다 — `uv add anthropic`") from e
                self._client = anthropic.Anthropic()
            return self._client

    def complete(self, request: CompletionRequest) -> CompletionResult:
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
        from msa.l3.roles import default_mock_output

        self._responses = responses or {}
        self._fallback = default_mock_output
        self.model_name = model_name
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> CompletionResult:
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
        self.root = Path(root)
        self.theme_id = theme_id
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> CompletionResult:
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
    raise ValueError(f"알 수 없는 provider: {kind} (anthropic | claude_code | mock | fixture)")
