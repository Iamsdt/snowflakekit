"""Litestar example: generator in the lifespan, IDs returned as strings.

Run with ``litestar --app examples.litestar_app:app run`` (needs ``litestar``).
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from litestar import Litestar, post
from litestar.datastructures import State

from snowflakekit import SnowflakeConfig, SnowflakeGenerator, set_default_generator


@asynccontextmanager
async def lifespan(app: Litestar) -> AsyncIterator[None]:
    """Create the generator at startup and close it at shutdown."""
    # Every process needs its own worker ID: set WORKER_ID per process, or
    # pass a lease provider (see docs/worker-ids.md), for example
    # AsyncRedisProvider(os.environ["REDIS_URL"]), and then call
    # "await generator.astart()" here so the first request does not wait for
    # the lease.
    generator = SnowflakeGenerator(
        SnowflakeConfig.from_env(), worker_ids=int(os.environ.get("WORKER_ID", "0"))
    )
    set_default_generator(generator)
    app.state.generator = generator
    try:
        yield
    finally:
        await generator.aclose()


@post("/items")
async def create_item(state: State) -> dict[str, str]:
    """Return a fresh ID; JSON carries it as a string."""
    return {"id": str(await state.generator.anext_id())}


app = Litestar([create_item], lifespan=[lifespan])
