"""텔레그램 봇 전송 — `fin-checkup` 에서 벤더링 (`docs/08-data-contract.md` §5).

출처: https://github.com/younghwan91/fin-checkup
파일: src/fin_checkup/alerts/telegram.py
커밋: df47aeecf9c1680e9989ae88cb493c68688ea08b
복사: 2026-08-23 (M8).

원본에서 바꾼 것:
- 설정을 `.env` 의 `TELEGRAM_BOT_TOKEN` 이 아니라 환경변수 `MSA_TELEGRAM_TOKEN` ·
  `MSA_TELEGRAM_CHAT_ID` 에서 읽는다 (`telegram_config()`). **둘 다 있어야** 보낸다 —
  없으면 `None` 을 돌려주고 호출자는 "not configured" 로 보고한다. 조용히 건너뛰지 않는다.
- `get_updates` · `me` (롱폴링 봇용) 는 운영 계층이 쓰지 않아 뺐다. `send` 본문은 원본 그대로.
- 동기 호출자(`msa check`)를 위해 `send_sync` · `send_many_sync` 래퍼를 더했다. 여러 건은
  **한 이벤트 루프·한 클라이언트**로 차례로 보낸다 — 건마다 `asyncio.run` 을 열고 소유한
  클라이언트를 닫는 꼴이면 두 번째 건부터 닫힌 클라이언트를 쓰게 된다.
- mypy strict 에 맞춰 타입을 보강했다 (`dict` → `dict[str, Any]`).
- 2026-12-07 정적 감사: 아무도 참조하지 않던 `Notifier` 프로토콜 · `ConsoleNotifier` ·
  `send_sync` 를 지웠다. 동기 전송은 `send_many_sync` 하나로 한다 (호출자는
  `msa.ops.alerts` 의 `SyncNotifier` 모양에 기댄다).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from types import TracebackType

import httpx

from msa.settings import ENV_TELEGRAM_CHAT_ID, ENV_TELEGRAM_TOKEN, env_value

logger = logging.getLogger(__name__)

#: 이름은 `msa.settings` 에 있다. 기존 임포트 경로(테스트·호출자)를 지키는 별칭이다.
ENV_TOKEN = ENV_TELEGRAM_TOKEN
ENV_CHAT_ID = ENV_TELEGRAM_CHAT_ID


@dataclass(frozen=True)
class TelegramConfig:
    """텔레그램 전송 설정 — 환경변수 둘에서 읽은 값.

    Attributes:
        token: 봇 토큰 (`MSA_TELEGRAM_TOKEN`). 앞뒤 공백은 잘라 둔 값이다.
        chat_id: 받을 채팅 ID (`MSA_TELEGRAM_CHAT_ID`). 앞뒤 공백은 잘라 둔 값이다.
    """

    token: str
    chat_id: str


def telegram_config() -> TelegramConfig | None:
    """환경변수 둘 다 있으면 설정, 하나라도 없으면 None (= not configured).

    Returns:
        두 환경변수가 모두 비어 있지 않으면(공백만 있어도 빈 값으로 본다) 앞뒤 공백을
        자른 `TelegramConfig`, 하나라도 없거나 비면 `None`.
    """
    token = env_value(ENV_TOKEN)
    chat = env_value(ENV_CHAT_ID)
    if token is None or chat is None:
        return None
    return TelegramConfig(token=token, chat_id=chat)


class TelegramNotifier:
    """텔레그램 Bot API `sendMessage` 로 알림을 보내는 채널.

    비동기 컨텍스트 매니저로 쓰면 빠져나갈 때 자기가 만든 HTTP 클라이언트를 닫는다.
    동기 호출자는 `send_many_sync` 를 쓴다.
    """

    def __init__(
        self,
        bot_token: str,
        client: httpx.AsyncClient | None = None,
        timeout: float = 15.0,
    ) -> None:
        """봇 토큰과 HTTP 클라이언트를 잡는다.

        Args:
            bot_token: 텔레그램 봇 토큰. 공백만 있으면 거부한다.
            client: 쓸 비동기 HTTP 클라이언트. 주면 호출자가 소유하고 `aclose` 가 닫지
                않는다. `None` 이면 새로 만들어 이 객체가 소유한다.
            timeout: 새 클라이언트를 만들 때의 요청 타임아웃(초). `client` 를 주면 쓰지 않는다.

        Raises:
            ValueError: `bot_token` 이 비었거나 공백뿐일 때.
        """
        if not bot_token.strip():
            raise ValueError(
                "텔레그램 봇 토큰이 없습니다. @BotFather에서 발급받아 "
                f"환경변수 {ENV_TOKEN} 에 넣어주세요."
            )
        self.bot_token = bot_token
        self._client = client or httpx.AsyncClient(timeout=timeout)
        self._owns_client = client is None

    async def __aenter__(self) -> TelegramNotifier:
        """`async with` 진입 — 자기 자신을 돌려준다.

        Returns:
            이 `TelegramNotifier`.
        """
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """`async with` 종료 — `aclose` 를 부른다. 예외는 삼키지 않는다.

        Args:
            exc_type: 블록에서 난 예외의 타입. 정상 종료면 `None`.
            exc: 블록에서 난 예외. 정상 종료면 `None`.
            tb: 예외의 트레이스백. 정상 종료면 `None`.
        """
        await self.aclose()

    async def aclose(self) -> None:
        """이 객체가 만든 HTTP 클라이언트만 닫는다. 호출자가 준 클라이언트는 두고 간다."""
        if self._owns_client:
            await self._client.aclose()

    async def send(self, chat_id: str, text: str) -> bool:
        """보냈으면 True. 실패해도 예외를 올리지 않는다 — 알림 하나 때문에
        워커 전체가 멈추면 나머지 종목의 공시를 놓친다.

        `parse_mode=HTML`, 링크 미리보기 끔으로 보낸다. 네트워크 오류는 예외 로그를,
        HTTP 200 이 아닌 응답은 상태와 본문 앞 200자를 에러 로그로 남긴다.

        Args:
            chat_id: 받을 채팅 ID.
            text: 보낼 본문. HTML 파스 모드라 호출자가 이스케이프해 둬야 한다.

        Returns:
            HTTP 200 이고 응답 JSON 의 `ok` 가 참이면 True, 그 밖에는 False.
        """
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            resp = await self._client.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
        except httpx.HTTPError:
            logger.exception("[telegram] 전송 실패 chat_id=%s", chat_id)
            return False

        if resp.status_code != 200:
            logger.error(
                "[telegram] 전송 거절 chat_id=%s status=%s body=%s",
                chat_id,
                resp.status_code,
                resp.text[:200],
            )
            return False
        return bool(resp.json().get("ok"))

    def send_many_sync(self, chat_id: str, texts: Sequence[str]) -> list[bool]:
        """동기 호출자용 — 한 루프·한 클라이언트로 `texts` 를 차례로 보내고 건별 성공 여부.
        이벤트 루프가 이미 돌고 있는 컨텍스트에서는 `send` 를 await 해라.

        `asyncio.run` 안에서 `async with self` 로 돌므로 끝나면 이 객체가 소유한 클라이언트는
        닫힌다 — 그런 객체로 다시 부르면 닫힌 클라이언트를 쓰게 된다.

        Args:
            chat_id: 받을 채팅 ID.
            texts: 보낼 본문들. 순서대로 한 건씩 보낸다. 비면 빈 리스트를 돌려준다.

        Returns:
            `texts` 와 같은 순서·길이의 건별 성공 여부.
        """

        async def _run() -> list[bool]:
            async with self:
                return [await self.send(chat_id, t) for t in texts]

        return asyncio.run(_run())
