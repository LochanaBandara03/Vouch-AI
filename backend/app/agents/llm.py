import logging

log = logging.getLogger(__name__)


def get_llm(model: str | None):
    """Load an optional chat model. Returns None when unset or unavailable."""
    if not model:
        return None
    try:
        from langchain.chat_models import init_chat_model

        return init_chat_model(model, temperature=0)
    except Exception:
        log.exception("Could not load LLM %r; running without one", model)
        return None
