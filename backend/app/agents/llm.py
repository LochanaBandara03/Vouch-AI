import logging

log = logging.getLogger(__name__)


def get_llm(model: str | None, groq_api_key: str | None = None):
    """Load an optional chat model. Returns None when unset or unavailable.

    `model` is a LangChain init_chat_model string, e.g. "groq:llama-3.3-70b-versatile".
    """
    if not model:
        return None
    kwargs: dict = {"temperature": 0, "timeout": 30, "max_retries": 2}
    if model.startswith("groq:"):
        if not groq_api_key:
            log.warning("LLM_MODEL is %r but GROQ_API_KEY is not set; running without an LLM", model)
            return None
        kwargs["api_key"] = groq_api_key
    try:
        from langchain.chat_models import init_chat_model

        return init_chat_model(model, **kwargs)
    except Exception:
        log.exception("Could not load LLM %r; running without one", model)
        return None
