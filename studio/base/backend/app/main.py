from fastapi import FastAPI
from sqlalchemy import text
from .db import engine
from .api import router

app=FastAPI(title="Studio API",docs_url="/api/docs",openapi_url="/api/openapi.json")
app.include_router(router,prefix="/api")

@app.get("/api/health")
def health():
    with engine.connect() as conn:
        return {"ok":conn.scalar(text("select 1"))==1}
