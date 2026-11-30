import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from .config import Settings, read_secret
from .logging import configure, event
from .playbooks import Webhook
from .responder import Responder

MAX_BODY_BYTES = 256 * 1024


def create_app(settings: Settings | None = None, redis: Redis | None = None) -> FastAPI:
    settings = settings or Settings()
    token = read_secret(settings.webhook_token_file)
    configure(settings.log_level)
    connection = redis or Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=read_secret(settings.redis_password_file).get_secret_value(),
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    responder = Responder(connection, settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if redis is None:
                await connection.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/webhooks/grafana")
    async def webhook(request: Request) -> dict[str, str]:
        expected = f"Bearer {token.get_secret_value()}".encode()
        if not hmac.compare_digest(request.headers.get("authorization", "").encode(), expected):
            event("soar.webhook_rejected")
            raise HTTPException(401, "Unauthorized")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_BODY_BYTES:
                raise HTTPException(413, "Request body too large")
            body.extend(chunk)
        try:
            payload = Webhook.model_validate_json(body)
        except ValidationError:
            raise HTTPException(422, "Invalid webhook payload") from None
        try:
            for alert in payload.alerts:
                await responder.handle(alert)
        except RedisError:
            event("soar.response_failed")
            raise HTTPException(503, "Containment storage unavailable") from None
        return {"status": "ok"}

    return app
