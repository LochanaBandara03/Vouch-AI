import pytest

from app.agents import graph


@pytest.fixture(autouse=True)
def detector_extras(request, monkeypatch):
    """The detector ships with its extras off for speed (graph.DETECTOR_EXTRAS). Tests cover the extras, so
    they run with them on, unless a test is marked `extras_off` to check the shipped default."""
    monkeypatch.setattr(graph, "DETECTOR_EXTRAS", "extras_off" not in request.keywords)
    graph._MODELS.clear()  # tests reuse model ids with different artifacts
