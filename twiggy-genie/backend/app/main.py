from fastapi import FastAPI

from app.database import init_db


app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="0.1.0",
    description="AI-ready commerce backend for restaurant discovery and ordering.",
)


@app.on_event("startup")
def startup() -> None:
    init_db()


@app.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok"}

