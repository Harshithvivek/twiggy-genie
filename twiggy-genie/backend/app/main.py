import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.database import verify_database_connection
from app.routes.auth import router as auth_router
from app.routes.cart import router as cart_router
from app.routes.orders import create_simulator_router
from app.routes.orders import router as orders_router
from app.routes.profile import router as profile_router
from app.routes.restaurants import router as restaurants_router
from app.agent import router as agent_router
from app.mcp_tools import mcp


_mcp_lifespan_stack: AsyncExitStack | None = None


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    global _mcp_lifespan_stack
    verify_database_connection()
    session_manager = mcp._session_manager
    if session_manager is None:
        mcp.streamable_http_app()
        session_manager = mcp._session_manager
    if session_manager is None:
        raise RuntimeError("Could not initialize the MCP Streamable HTTP session manager.")
    if _mcp_lifespan_stack is None:
        _mcp_lifespan_stack = AsyncExitStack()
        await _mcp_lifespan_stack.enter_async_context(session_manager.run())
    try:
        yield
    finally:
        pass


app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="0.2.0",
    description="Authenticated restaurant discovery, dietary-safe cart, and confirmed order APIs.",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "http://localhost:5173").split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(profile_router)
app.include_router(restaurants_router)
app.include_router(cart_router)
app.include_router(orders_router)
app.include_router(agent_router)
app.mount("/mcp", mcp.streamable_http_app())


if os.getenv("APP_ENV", "production").lower() == "development" and os.getenv("SIMULATOR_TOKEN"):
    app.include_router(create_simulator_router())


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}

