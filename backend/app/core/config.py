from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    supabase_url: str
    supabase_publishable_key: str | None = None  # sent as the apikey header when fetching JWKS
    supabase_jwt_secret: str | None = None  # only for legacy HS256 projects
    llm_model: str | None = None  # LangChain init_chat_model string, e.g. "groq:llama-3.3-70b-versatile"
    groq_api_key: str | None = None
    chroma_path: str = "data/chroma"  # policy index on local disk, relative to the backend folder
    cors_origins: list[str] = ["http://localhost:3000"]


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings
