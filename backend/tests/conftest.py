import os

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

from app.agents import graph  # noqa: E402


@pytest.fixture(autouse=True)
def clear_model_cache():
    graph._MODELS.clear()  # tests reuse model ids with different artifacts


@pytest.fixture(autouse=True)
def app_graph():
    """Route tests need `app.state.graph`; the real one is built at startup, which tests skip. A stand-in
    here keeps each test independent of the order the files run in."""
    from app.main import app

    app.state.graph = object()
    yield
    app.dependency_overrides.clear()
