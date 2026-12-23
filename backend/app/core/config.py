from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    supabase_url: str
    supabase_publishable_key: str | None = None  # sent as the apikey header when fetching JWKS
    supabase_jwt_secret: str | None = None  # only for legacy HS256 projects
    llm_model: str | None = None  # LangChain init_chat_model string, e.g. "groq:llama-3.3-70b-versatile"
    groq_api_key: str | None = None
    judge_model: str | None = None  # offline judge only (data_gen/judge.py); defaults to a model unlike llm_model
    challenge_max_llm: int = 1  # pending findings per run the challenge agents use the model for; 0 = rules only
    chroma_path: str = "data/chroma"  # policy index on local disk, relative to the backend folder
    bills_dir: str = "data/bills"  # uploaded invoice PDFs/images on local disk
    bill_max_mb: int = 10
    bill_max_pages: int = 10
    bill_llm: bool = True  # optional grounded LLM fill when GROQ_API_KEY + llm_model are set
    cors_origins: list[str] = ["http://localhost:3000"]


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
