# packages/api/src/hsl_api/main.py
from fastapi import FastAPI

from hsl_api.routers import contracts, generate

app = FastAPI(
    title="HSL DataCore API",
    description="ODCS contract validation and code generation via REST.",
    version="0.1.0",
)

app.include_router(contracts.router, prefix="/contracts", tags=["contracts"])
app.include_router(generate.router, prefix="/generate", tags=["generate"])


@app.get("/health")
def health():
    return {"status": "ok"}
