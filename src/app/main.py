import asyncio
import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from src.app.api.v1.payments import router as payments_router
from src.app.config import settings
from src.app.worker.relay import outbox_relay_loop, relay_broker

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    await relay_broker.connect()
    relay_task = asyncio.create_task(outbox_relay_loop(), name="outbox-relay")
    logger.info("Outbox relay started")

    yield

    relay_task.cancel()
    await asyncio.gather(relay_task, return_exceptions=True)
    await relay_broker.close()
    logger.info("Outbox relay stopped")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Payment Service",
        version="0.1.0",
        debug=settings.debug,
        lifespan=lifespan,
    )
    app.include_router(payments_router, prefix="/api/v1")
    return app


app = create_app()
