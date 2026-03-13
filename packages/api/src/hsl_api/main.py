# packages/api/src/hsl_api/main.py
from contextlib import asynccontextmanager

from fastapi import FastAPI

from hsl_api.database import create_db_and_tables
from hsl_api.routers import contracts, generate


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(
    title="HSL DataCore API",
    description="ODCS contract validation, storage, and code generation via REST.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(contracts.router, prefix="/contracts", tags=["contracts"])
app.include_router(generate.router, prefix="/generate", tags=["generate"])


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok"}
