import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes import router
from .config import settings
from .db import close_pool, init_pool
from .runs import liveness

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_pool()

    # Before serving anything: whatever the last incarnation left mid-flight
    # is still claiming to be running, and the run table is the audit trail.
    # Reaping at startup is what makes a restart honest rather than silent.
    interrupted = await liveness.reap()
    if interrupted:
        log.warning("marked %d orphaned run(s) interrupted: %s",
                    len(interrupted), interrupted)

    heartbeat = asyncio.create_task(liveness.keep_alive())
    try:
        yield
    finally:
        heartbeat.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat
        await close_pool()


app = FastAPI(title="Compliance Copilot", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
