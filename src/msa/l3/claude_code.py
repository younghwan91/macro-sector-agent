"""제공자 4: 로컬 `claude` CLI 를 하위 프로세스로 부른다 (API 크레딧을 쓰지 않는다).

`AnthropicProvider` 와 같은 `LLMProvider` 계약을 지키되, 호출을 SDK 가 아니라
`claude -p ... --output-format json` 서브프로세스로 한다. 목적은 하나다 — **구독 로그인으로
L3 를 돌려 API 크레딧 소모를 0 으로 만든다.**

## 왜 키를 지우는가 (이 모듈의 존재 이유)

`ANTHROPIC_API_KEY` 가 환경에 있으면 `claude` CLI 는 그것을 **구독 로그인보다 우선**한다:

    ⚠ claude.ai connectors are disabled because ANTHROPIC_API_KEY ... takes precedence

이때 호출은 크레딧으로 청구된다. Claude Code 는 매 호출에 시스템 프롬프트 ~35k 토큰을
붙이므로 사소한 질문 하나도 $0.09 였다 (2026-08-25 실측). 4역할 × 재시도면 테마당 $1 을
넘는다. 그래서 `_child_env()` 가 하위 프로세스 환경에서 키를 **지운다**. 크레딧으로 돌리려면
`use_api_key=True` 를 명시해야 한다 — 기본값으로 새지 않는다.

`use_api_key=True` 로 굳이 크레딧을 쓰겠다면 모델은 haiku 로 제한된다
(`providers.enforce_api_credit_models`, 2026-08-25 지시). 기본 경로에는 그 제한이 없다 —
크레딧이 나가지 않으므로 `bear`·`referee` 가 상위 모델을 그대로 쓴다.

`--bare` 는 쓰지 않는다. CLAUDE.md 자동 탐색을 끄는 이점이 있지만 인증이 `ANTHROPIC_API_KEY`
전용으로 고정되어(OAuth·키체인을 읽지 않는다) 이 모듈의 목적과 정면으로 충돌한다.
CLAUDE.md 오염은 중립 작업 디렉터리(`cwd`)로 막는다.

## 구조화 출력이 없다

CLI 에는 `output_config.format` 이 없다. 그래서 스키마를 **프롬프트로** 주고, 받은 텍스트를
파싱한 뒤 최상위 `required` 키를 확인한다. 실패하면 무엇이 틀렸는지 적어 한 번 더 부른다
(`max_retries`). 조용히 빈 응답으로 넘어가지 않는다 (CLAUDE.md §2).
깊은 검증은 기존 자리(`roles.check_role_output` → `schema.py`)가 그대로 한다.

## 검색

`--allowed-tools "WebSearch WebFetch"` 로 두 도구만 연다. 파일 수정·셸은 금지 목록에 둔다 —
리서치 역할은 저장소를 만질 이유가 없다. 서버 도구 `max_uses` 는 CLI 에 없으므로 예산은
프롬프트로 알리고 **실제 사용량을 응답에서 세어** 초과하면 경고로 남긴다 (§2 — 조용히 자르지도,
조용히 넘기지도 않는다).

## 비용 표기

봉투의 `total_cost_usd` 는 **구독으로 돌 때도 계산되어 나오는 명목값**이다. 크레딧이 나갔다는
뜻이 아니다. `CostLedger` 에는 토큰만 싣고, 명목 비용은 `notional_usd` 로 따로 들고 다닌다.
"""

from __future__ import annotations

import atexit
import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from msa.config import ENV_FRED_API_KEY
from msa.l3.providers import (
    HAIKU_ONLY,
    SUBSCRIPTION_MODELS,
    CompletionRequest,
    CompletionResult,
    ModelConfig,
    ProviderError,
    SearchBudget,
    Usage,
    _parse_json,
    enforce_api_credit_models,
)
from msa.settings import (
    ANTHROPIC_KEY_ENVS,
    ENV_L3_MODEL_STANDARD,
    ENV_L3_MODEL_TOP,
    ENV_TELEGRAM_CHAT_ID,
    ENV_TELEGRAM_TOKEN,
    env_value,
)

log = logging.getLogger(__name__)

#: 열어주는 도구. 리서치 역할이 필요한 것은 검색과 열람뿐이다.
ALLOWED_TOOLS: tuple[str, ...] = ("WebSearch", "WebFetch")

#: 명시적으로 막는 도구. `--allowed-tools` 만으로도 나머지는 승인 없이 못 쓰지만,
#: 의도를 코드에 남긴다 — 리서치가 저장소를 고치는 일은 설계상 없다.
DENIED_TOOLS: tuple[str, ...] = ("Bash", "Edit", "Write", "NotebookEdit", "Task", "Agent")

#: 모델 별칭 — CLI 는 별칭과 전체 이름을 모두 받는다. ModelConfig 값이 전체 이름이면 그대로 쓴다.
DEFAULT_TIMEOUT_S = 900


#: 하위 프로세스가 쓸 일이 없는 이 저장소의 비밀. 역할은 웹 문서를 읽으므로 넘기지 않는다.
UNRELATED_SECRET_ENVS: tuple[str, ...] = (
    ENV_FRED_API_KEY,
    ENV_TELEGRAM_TOKEN,
    ENV_TELEGRAM_CHAT_ID,
)


def _child_env(*, use_api_key: bool) -> dict[str, str]:
    """하위 `claude` 프로세스의 환경. 기본은 API 키를 **지운다** (모듈 docstring 참조).
    `UNRELATED_SECRET_ENVS` 는 언제나 지운다.

    Args:
        use_api_key: 참이면 현재 환경을 그대로 넘긴다(크레딧 경로). 거짓이면
            `ANTHROPIC_API_KEY`·`ANTHROPIC_AUTH_TOKEN` 을 뺀다.

    Returns:
        `os.environ` 의 사본.
    """
    env = {k: v for k, v in os.environ.items() if k not in UNRELATED_SECRET_ENVS}
    if not use_api_key:
        for k in ANTHROPIC_KEY_ENVS:
            env.pop(k, None)
    return env


def _schema_instruction(schema: dict[str, Any] | None) -> str:
    """프롬프트 끝에 붙일 출력 규칙. CLI 에 구조화 출력이 없어 스키마를 글로 준다.

    Args:
        schema: 응답 JSON Schema. `None` 이면 "JSON 객체 하나만" 규칙만 붙인다.

    Returns:
        구분선으로 시작하는 출력 규칙 문단. 스키마가 있으면 JSON 코드펜스로 싣는다.
    """
    if schema is None:
        return (
            "\n\n---\n출력 규칙: **JSON 객체 하나만** 출력한다. 앞뒤 설명·머리말·"
            "코드펜스를 붙이지 않는다."
        )
    return (
        "\n\n---\n출력 규칙: 아래 JSON Schema 를 만족하는 **JSON 객체 하나만** 출력한다. "
        "앞뒤 설명·머리말·코드펜스를 붙이지 않는다. 스키마에 없는 키를 만들지 않는다.\n\n"
        f"```json\n{json.dumps(schema, ensure_ascii=False, indent=2)}\n```"
    )


def _search_instruction(budget: int) -> str:
    """검색 예산과 출처 날짜 규칙을 알리는 문단. CLI 에 `max_uses` 가 없어 글로 알린다.

    Args:
        budget: 이 역할에 남은 WebSearch 횟수.

    Returns:
        프롬프트 끝에 붙일 문단.
    """
    return (
        f"\n\n검색 예산: 이 역할에서 WebSearch 를 최대 {budget} 회까지 쓴다. "
        "각 근거에는 출처 URL 과 **그 문서의 발행일**을 적는다 — 검색한 날짜가 아니다. "
        "확인되지 않은 날짜를 지어내지 않는다."
    )


def _flatten(request: CompletionRequest) -> str:
    """messages 를 하나의 프롬프트 본문으로. CLI 는 단일 프롬프트만 받는다.

    Args:
        request: 완성 요청. 문자열이 아닌 `content` 는 JSON 으로 직렬화한다.

    Returns:
        메시지를 빈 줄로 이은 본문. `user` 가 아닌 메시지에는 `[role]` 머리를 붙인다.
    """
    parts: list[str] = []
    for m in request.messages:
        c = m.get("content")
        text = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
        role = m.get("role", "user")
        parts.append(text if role == "user" else f"[{role}]\n{text}")
    return "\n\n".join(parts)


def _missing_required(obj: dict[str, Any], schema: dict[str, Any] | None) -> list[str]:
    """최상위 `required` 만 본다. 깊은 검증은 roles/schema 가 이미 하고 있다.

    Args:
        obj: 파싱한 응답 객체.
        schema: 응답 JSON Schema. 비거나 `None` 이면 검사하지 않는다.

    Returns:
        `obj` 에 없는 최상위 필수 키 목록(스키마 순서). 다 있으면 빈 목록.
    """
    if not schema:
        return []
    req = schema.get("required") or []
    return [k for k in req if k not in obj]


@dataclass
class _Envelope:
    """`--output-format json` 봉투에서 우리가 쓰는 것만.

    Attributes:
        result: 모델의 최종 텍스트 응답.
        input_tokens: 입력 토큰 수. 캐시 생성·읽기 토큰을 포함한다.
        output_tokens: 출력 토큰 수.
        searches: 서버 도구 WebSearch 호출 수.
        model: `modelUsage` 의 첫 모델 이름. 없으면 `"claude-code"`.
        notional_usd: 봉투의 `total_cost_usd`. 구독으로 돌아도 나오는 명목값이다.
        is_error: CLI 가 오류를 보고했는지.
        stop_reason: 정지 사유(`max_tokens` 등). 없으면 `None`.
        denials: 도구 권한 거부 목록(`permission_denials`).
    """

    result: str
    input_tokens: int
    output_tokens: int
    searches: int
    model: str
    notional_usd: float
    is_error: bool
    stop_reason: str | None
    denials: list[Any] = field(default_factory=list)

    @classmethod
    def parse(cls, raw: str) -> _Envelope:
        """CLI stdout 에서 첫 `{` 부터를 JSON 봉투로 읽는다.

        Args:
            raw: `claude -p --output-format json` 의 stdout.

        Returns:
            필요한 칸만 뽑은 봉투.

        Raises:
            ProviderError: `{` 가 없거나 JSON 으로 읽을 수 없을 때.
        """
        i = raw.find("{")
        if i < 0:
            raise ProviderError(f"claude CLI 가 JSON 봉투를 내지 않았다: {raw[:300]!r}")
        try:
            d = json.loads(raw[i:])
        except json.JSONDecodeError as e:
            raise ProviderError(f"claude CLI 봉투를 읽지 못했다: {e} — {raw[i : i + 300]!r}") from e
        u = d.get("usage") or {}
        st = u.get("server_tool_use") or {}
        models = list((d.get("modelUsage") or {}).keys())
        return cls(
            result=str(d.get("result") or ""),
            # 캐시 생성/읽기도 입력이다 — 빼면 장부가 실제보다 작아 보인다.
            input_tokens=int(u.get("input_tokens") or 0)
            + int(u.get("cache_creation_input_tokens") or 0)
            + int(u.get("cache_read_input_tokens") or 0),
            output_tokens=int(u.get("output_tokens") or 0),
            searches=int(st.get("web_search_requests") or 0),
            model=models[0] if models else "claude-code",
            notional_usd=float(d.get("total_cost_usd") or 0.0),
            is_error=bool(d.get("is_error")),
            stop_reason=d.get("stop_reason"),
            denials=list(d.get("permission_denials") or []),
        )


class ClaudeCodeProvider:
    """로컬 `claude` CLI 하위 프로세스. 기본은 구독 인증(= API 크레딧 0)."""

    name = "claude_code"

    def __init__(
        self,
        models: ModelConfig | None = None,
        budget: SearchBudget | None = None,
        *,
        binary: str = "claude",
        timeout_s: int = DEFAULT_TIMEOUT_S,
        max_retries: int = 1,
        use_api_key: bool = False,
        cwd: Path | None = None,
        record_dir: Path | None = None,
        theme_id: str = "",
    ) -> None:
        """모델·예산·실행 설정을 정하고 `claude` 실행 파일이 있는지 확인한다.

        Args:
            models: 역할별 모델 설정. `None` 이면 크레딧 경로는 `HAIKU_ONLY`, 구독
                경로는 `SUBSCRIPTION_MODELS`(환경변수 `MSA_L3_MODEL_TOP`·
                `MSA_L3_MODEL_STANDARD` 가 있으면 그것)를 쓴다.
            budget: 역할별 검색 예산. `None` 이면 기본 `SearchBudget()`.
            binary: CLI 실행 파일 이름 또는 경로.
            timeout_s: 호출 한 번의 제한 시간(초).
            max_retries: 스키마를 못 맞췄을 때 다시 부르는 횟수.
            use_api_key: 참이면 API 키를 하위 프로세스에 넘긴다(크레딧 경로).
            cwd: 하위 프로세스 작업 디렉터리. `None` 이면 임시 중립 디렉터리를 만든다.
            record_dir: 주어지고 `theme_id` 도 있으면 성공한 역할 산출을 픽스처로 녹화한다.
            theme_id: 녹화 경로에 쓸 테마 id.

        Raises:
            ProviderError: `binary` 를 PATH 에서 찾지 못했을 때, 또는 크레딧 경로에서
                `enforce_api_credit_models` 가 모델을 거부했을 때.
        """
        # `use_api_key=True` 는 크레딧 경로다 — 그러면 haiku 만 허용된다 (2026-08-25 지시).
        # 기본(구독)에서는 제한이 없다: 크레딧이 나가지 않으므로 bear·referee 가 상위 모델을 쓴다.
        if models is not None:
            self.models = models
        elif use_api_key:
            self.models = HAIKU_ONLY
        else:
            # 구독 기본은 전부 sonnet. 환경변수를 준 경우에만 그것이 이긴다.
            env = ModelConfig.from_env()
            self.models = ModelConfig(
                top=env_value(ENV_L3_MODEL_TOP) or SUBSCRIPTION_MODELS.top,
                standard=env_value(ENV_L3_MODEL_STANDARD) or SUBSCRIPTION_MODELS.standard,
                effort_top=env.effort_top,
                effort_standard=env.effort_standard,
            )
        if use_api_key:
            enforce_api_credit_models(self.models)
        self.budget = budget or SearchBudget()
        self.binary = binary
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.use_api_key = use_api_key
        self._cwd = cwd
        #: 우리가 소유하는 작업 디렉터리. **`TemporaryDirectory` 가 아니다** —
        #: 파이널라이저가 exec 직전에 지우는 경쟁을 없애려고 `mkdtemp` 를 쓴다
        #: (`_work_dir` 독스트링).
        self._own_dir: Path | None = None
        #: 옛 이름. 이 속성이 `None` 이 아니면 파이널라이저가 살아 있다는 뜻이라
        #: 테스트가 그것을 막는다 (`test_work_dir_does_not_depend_on_a_finalizer`).
        self._tmp: None = None
        self.record_dir = record_dir
        self.theme_id = theme_id
        self.notional_usd = 0.0
        if shutil.which(binary) is None:
            raise ProviderError(
                f"`{binary}` 실행 파일을 찾지 못했다 — Claude Code CLI 가 PATH 에 있어야 한다."
            )

    # ------------------------------------------------------------ 실행

    def _work_dir(self) -> Path:
        """중립 작업 디렉터리. 저장소에서 돌리면 CLAUDE.md 가 자동으로 실려 역할을 오염시킨다.

        ## 파이널라이저를 쓰지 않는다 — 2026-08-29 에 두 번 물렸다

        처음에는 `TemporaryDirectory` 를 쓰고 **매번 존재를 확인**하는 것으로 고쳤다
        (`FileNotFoundError: /tmp/msa-l3-qblaldbk`). **그것으로 안 닫힌다.** 판별 두 개를
        병렬로 돌리자 같은 예외가 다시 났다 — `/tmp/msa-l3-kf85w8sl`.

        존재 확인과 `subprocess` 의 exec 사이에 창이 남기 때문이다. 그 사이에
        파이널라이저가 돌면 exec 이 `cwd` 를 못 찾고, **몇 분 돌던 판별을 디렉터리 하나
        때문에 버린다.** 확인을 더 촘촘히 해도 창은 안 닫힌다.

        그래서 **파이널라이저를 아예 안 쓴다.** `mkdtemp` 로 우리가 소유하는 디렉터리를
        만들고, 아무도 자동으로 지우지 않는다. 정리는 `atexit` 이 최선 노력으로 하고
        실패해도 무시한다 — 빈 디렉터리 하나가 `/tmp` 에 남는 것은 판별을 잃는 것보다
        훨씬 싸다.

        Returns:
            생성자에 준 `cwd`, 없으면 처음 부를 때 만든 `msa-l3-*` 임시 디렉터리.
            사라졌으면 다시 만들어 돌려준다.
        """
        d = self._cwd
        if d is None:
            if self._own_dir is None:
                self._own_dir = Path(tempfile.mkdtemp(prefix="msa-l3-"))
                atexit.register(shutil.rmtree, self._own_dir, True)
            d = self._own_dir
        if not d.is_dir():
            # 그래도 사라졌으면 다시 만든다 — 중립 디렉터리라 내용이 없어도 잃을 것이 없다
            d.mkdir(parents=True, exist_ok=True)
        return d

    def _argv(self, request: CompletionRequest) -> list[str]:
        """`claude` 하위 프로세스의 인자 목록을 만든다.

        Args:
            request: 완성 요청. 역할이 모델·effort 를, `system` 이 추가 시스템 프롬프트를,
                `allow_search` 가 검색 도구 허용 여부를 정한다. 프롬프트는 여기 싣지 않는다 —
                리눅스는 인자 하나를 128KiB 로 막고 referee 프롬프트가 그 근처다. stdin 으로 준다.

        Returns:
            실행 파일부터 시작하는 argv. 세션 기록은 남기지 않게 한다.
        """
        argv = [
            self.binary,
            "-p",
            "--output-format",
            "json",
            "--model",
            self.models.model_for(request.role),
            "--effort",
            self.models.effort_for(request.role),
            "--disallowed-tools",
            " ".join(DENIED_TOOLS),
            # `--allowed-tools` 는 묻지 않고 쓰게 할 뿐 나머지를 없애지 않는다. 역할은 LLM 이 고른
            # 웹 문서를 읽으므로 파일을 읽는 도구와 사용자의 MCP 서버를 아예 주지 않는다.
            "--tools",
            ",".join(ALLOWED_TOOLS) if request.allow_search else "",
            "--strict-mcp-config",
            # 판별 한 번이 세션 기록 하나다. 끄지 않으면 중립 작업 디렉터리마다
            # ~/.claude/projects/-tmp-msa-l3-* 가 남는다(2026-10-12 실측 16개 · 8MB).
            # 이 호출은 이어서 재개할 일이 없다 — 결과는 stdout 의 JSON 이 전부다.
            "--no-session-persistence",
        ]
        if request.system:
            argv += ["--append-system-prompt", request.system]
        if request.allow_search:
            argv += ["--allowed-tools", " ".join(ALLOWED_TOOLS)]
        return argv

    def _run_once(self, request: CompletionRequest, prompt: str) -> _Envelope:
        """CLI 를 한 번 부르고 봉투를 읽는다. 도구 권한 거부는 경고로 남긴다.

        Args:
            request: 완성 요청.
            prompt: 이번 시도의 프롬프트 본문.

        Returns:
            읽은 봉투.

        Raises:
            ProviderError: 제한 시간 초과, 실행 실패, 0 이 아닌 종료코드에 stdout 이 빈 경우,
                봉투를 읽지 못한 경우, CLI 가 오류를 보고한 경우, 응답이 `max_tokens`
                에서 잘린 경우.
        """
        argv = self._argv(request)
        try:
            proc = subprocess.run(
                argv,
                input=prompt,
                capture_output=True,
                text=True,
                timeout=self.timeout_s,
                env=_child_env(use_api_key=self.use_api_key),
                cwd=self._work_dir(),
                check=False,
                encoding="utf-8",
            )
        except subprocess.TimeoutExpired as e:
            raise ProviderError(
                f"{request.role}: claude CLI 가 {self.timeout_s}s 안에 끝나지 않았다"
            ) from e
        except OSError as e:
            raise ProviderError(f"{request.role}: claude CLI 를 실행하지 못했다 — {e}") from e
        if proc.returncode != 0 and not proc.stdout.strip():
            raise ProviderError(
                f"{request.role}: claude CLI 종료코드 {proc.returncode} — {proc.stderr[:400]!r}"
            )
        env = _Envelope.parse(proc.stdout)
        if env.is_error:
            raise ProviderError(
                f"{request.role}: claude CLI 가 오류를 보고했다 — {env.result[:300]}"
            )
        if env.stop_reason == "max_tokens":
            raise ProviderError(f"{request.role}: 응답이 max_tokens 에서 절단됐다")
        if env.denials:
            # §2 — 권한 거부는 조용히 넘기지 않는다. 검색이 막힌 채 "근거 없음" 이 나오면
            # 그건 모델의 판단이 아니라 설정 사고다.
            log.warning(
                "%s: 도구 권한 거부 %d 건 — %s", request.role, len(env.denials), env.denials
            )
        return env

    def complete(self, request: CompletionRequest) -> CompletionResult:
        """요청을 CLI 로 돌려 최상위 `required` 를 만족하는 JSON 객체를 받는다.

        실패하면 거부 사유를 프롬프트에 덧붙여 `max_retries` 번까지 다시 부른다. 토큰·검색
        수는 시도마다 누적하고, 검색 예산을 넘으면 경고로 남긴다(잘라 내지는 않는다).
        명목 비용은 `self.notional_usd` 에 더한다.

        Args:
            request: 완성 요청.

        Returns:
            JSON 직렬화한 응답 객체와 누적 사용량. 녹화가 켜져 있으면 픽스처도 남긴다.

        Raises:
            ProviderError: CLI 실행이 실패했거나, 모든 시도 후에도 스키마를 만족하는
                JSON 객체를 받지 못했을 때.
        """
        base = _flatten(request) + _schema_instruction(request.json_schema)
        if request.allow_search:
            base += _search_instruction(self.budget.remaining(request.role))

        prompt = base
        total = Usage()
        model = "claude-code"
        last_err = ""
        for attempt in range(self.max_retries + 1):
            env = self._run_once(request, prompt)
            total.input_tokens += env.input_tokens
            total.output_tokens += env.output_tokens
            total.search_queries += env.searches
            self.notional_usd += env.notional_usd
            model = env.model
            if env.searches:
                self.budget.used[request.role] += env.searches
                if self.budget.used[request.role] > self.budget.per_role:
                    log.warning(
                        "%s: 검색 예산 %d 초과 — 실제 %d 회 (CLI 는 max_uses 를 강제하지 못한다)",
                        request.role,
                        self.budget.per_role,
                        self.budget.used[request.role],
                    )
            try:
                obj = _parse_json(env.result)
                if not isinstance(obj, dict):
                    raise ProviderError("JSON 객체가 아니다")
                missing = _missing_required(obj, request.json_schema)
                if missing:
                    raise ProviderError(f"최상위 필수 키 누락: {missing}")
            except ProviderError as e:
                last_err = str(e)
                if attempt >= self.max_retries:
                    raise ProviderError(
                        f"{request.role}: {self.max_retries + 1}회 시도 후에도 스키마를 "
                        f"만족하는 JSON 을 받지 못했다 — {last_err}"
                    ) from e
                log.warning("%s: 시도 %d 실패(%s) — 다시 부른다", request.role, attempt + 1, e)
                prompt = (
                    base + f"\n\n---\n직전 응답이 거부됐다: {last_err}\n"
                    "이번에는 규칙을 지켜 JSON 객체 하나만 출력한다."
                )
                continue
            self._record(request.role, obj, env, total)
            return CompletionResult(
                text=json.dumps(obj, ensure_ascii=False),
                usage=total,
                model=model,
                stop_reason=env.stop_reason or "end_turn",
            )
        raise ProviderError(f"{request.role}: 도달 불가")  # pragma: no cover

    # ------------------------------------------------------------ 녹화

    def _record(self, role: str, obj: dict[str, Any], env: _Envelope, usage: Usage) -> None:
        """성공한 역할 산출을 픽스처로 남긴다 — 같은 라운드를 $0·오프라인으로 재현하려고.

        `record_dir` 나 `theme_id` 가 없으면 아무것도 하지 않는다.

        Args:
            role: 역할 이름. 파일 이름이 된다(`<record_dir>/<theme_id>/<role>.json`).
            obj: 파싱한 응답 객체.
            env: 마지막 시도의 봉투. 모델 이름과 명목 비용을 싣는다.
            usage: 시도 전체의 누적 사용량.
        """
        if self.record_dir is None or not self.theme_id:
            return
        d = Path(self.record_dir) / self.theme_id
        d.mkdir(parents=True, exist_ok=True)
        payload = {
            "model": env.model,
            "provider": self.name,
            "usage": {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "search_queries": usage.search_queries,
            },
            "notional_usd": env.notional_usd,
            "output": obj,
        }
        p = d / f"{role}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log.info("픽스처 녹화: %s", p)
