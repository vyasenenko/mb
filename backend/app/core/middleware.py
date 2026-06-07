"""HTTP middleware."""

from uuid import UUID, uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send


class CorrelationIdMiddleware:
    """Assign or propagate X-Correlation-Id for every HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        header_value = None
        for name, value in scope.get("headers", []):
            if name.lower() == b"x-correlation-id":
                header_value = value.decode("latin-1")
                break

        try:
            correlation_id = UUID(header_value) if header_value else uuid4()
        except ValueError:
            correlation_id = uuid4()

        scope.setdefault("state", {})
        scope["state"]["correlation_id"] = correlation_id
        correlation_header = (b"x-correlation-id", str(correlation_id).encode("latin-1"))

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.append(correlation_header)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_wrapper)
