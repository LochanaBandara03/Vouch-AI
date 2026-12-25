from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from langgraph.checkpoint.postgres import PostgresSaver

from app.agents.compliance import Embedder
from app.agents.graph import build_graph
from app.agents.llm import get_llm
from app.api.routes import admin, bills, dashboard, datasets, findings, notifications, rules, runs, suppressions
from app.core.config import get_settings
from app.core.db import lock_checkpoint_tables, make_pool
from app.services.runs import fail_interrupted
from app.services.policy_index import PolicyIndex
from app.services.store import PgStore
from app.triage.gbm import preload as preload_boosters


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    preload_boosters()
    pool = make_pool(settings.database_url)
    pool.open()
    checkpointer = PostgresSaver(pool)
    checkpointer.setup()
    lock_checkpoint_tables(pool)
    fail_interrupted(pool)
    app.state.pool = pool
    app.state.graph = build_graph(PgStore(pool), checkpointer, get_llm(settings.llm_model, settings.groq_api_key),
                                  embedder=Embedder(), index=PolicyIndex(settings.chroma_path),
                                  challenge_max_llm=settings.challenge_max_llm)
    yield
    pool.close()


app = FastAPI(title="Vouch AI", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


for module in (datasets, runs, findings, dashboard, admin, rules, suppressions, bills, notifications):
    app.include_router(module.router)
