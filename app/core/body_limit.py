"""How much one request may send (v1.12.74).

A body is read whole, mostly before the sign-in is looked at, so its size is checked
in front of everything: a few large requests from anyone would otherwise take all the
memory the server has. What comes in is counted too, for a request that gives no
length or a wrong one.
"""

from __future__ import annotations

import re

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.exceptions import error_answer
from app.core.logging import get_logger

log = get_logger(__name__)

_MB = 1024 * 1024
_MOST = 1 * _MB
# The routes that take files: what their own checks allow, and the form around it.
_WITH_FILES: tuple[tuple[re.Pattern[str], int], ...] = (
    (re.compile(r"/reports/submit"), 8 * _MB),
    (re.compile(r"/incidents/[^/]+/decline"), 6 * _MB),
    (re.compile(r"/verification/national-id/manual"), 32 * _MB),
    (re.compile(r"/affiliates/register/[^/]+/certificate"), 6 * _MB),
    (re.compile(r"/map/hydrants/import"), 4 * _MB),
)
_TOO_LARGE = "That is more than RepLiT can take in one go."


def limit_for(path: str) -> int:
    return next((most for route, most in _WITH_FILES if route.fullmatch(path)), _MOST)


class BodyLimit:
    """Answers 413 to a body over its route's limit, before it is in memory."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        most = limit_for(scope["path"])
        came = 0
        refused = answered = False

        async def refuse(size: int) -> None:
            nonlocal refused
            refused = True
            log.warning("body_too_large", path=scope["path"], bytes=size, most=most)
            if not answered:
                answer = error_answer(status_code=413, error_code="too_large", message=_TOO_LARGE)
                await answer(scope, receive, send)

        given = next((v for k, v in scope["headers"] if k == b"content-length"), b"")
        if given.isdigit() and int(given) > most:
            await refuse(int(given))
            return

        async def counted() -> Message:
            nonlocal came
            if not refused:
                message = await receive()
                came += len(message.get("body", b""))
                if came <= most:
                    return message
                await refuse(came)
            # What reads it stops here, as if the client had gone.
            return {"type": "http.disconnect"}

        async def unless_refused(message: Message) -> None:
            nonlocal answered
            if not refused:
                answered = True
                await send(message)

        await self.app(scope, counted, unless_refused)
