import os

import pytest

os.environ.setdefault("DATABASE_URL", "postgresql://x")
os.environ.setdefault("SUPABASE_URL", "https://x.supabase.co")

from app.agents import graph  # noqa: E402


@pytest.fixture(autouse=True)
def detector_extras(request, monkeypatch):
    """The detector ships with its extras off for speed (graph.DETECTOR_EXTRAS). Tests cover the extras, so
    they run with them on, unless a test is marked `extras_off` to check the shipped default."""
    monkeypatch.setattr(graph, "DETECTOR_EXTRAS", "extras_off" not in request.keywords)
    graph._MODELS.clear()  # tests reuse model ids with different artifacts


@pytest.fixture(autouse=True)
def app_graph():
    """Route tests need `app.state.graph`; the real one is built at startup, which tests skip. A stand-in
    here keeps each test independent of the order the files run in."""
    from app.main import app

    app.state.graph = object()
    yield
    app.dependency_overrides.clear()
