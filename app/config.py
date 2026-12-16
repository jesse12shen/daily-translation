from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///./dev.db"
    secret_key: str = "dev-insecure-secret"

    # LLM: the model is just a config value.
    llm_provider: str = "fake"  # "fake" | "openai_compatible"
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_model: str = "anthropic/claude-sonnet-4.5"
    llm_api_key: str = ""
    llm_timeout_seconds: float = 30.0

    # Sign-in. "oidc": players sign in through the Spring auth service (auth-service/).
    # "dev": the email-only sign-in for tests and local runs without the auth service. Never in production.
    auth_mode: str = "oidc"  # "oidc" | "dev"

    # OpenID Connect client settings. The issuer must match the auth service's issuer exactly.
    oidc_issuer: str = "http://localhost:9000"
    oidc_client_id: str = "daily-translation"
    oidc_client_secret: str = ""
    oidc_scopes: str = "openid profile email"
    # Leave empty to use this app's own /auth/callback and / as seen in the request.
    oidc_redirect_uri: str = ""
    oidc_post_logout_redirect_uri: str = ""
    oidc_timeout_seconds: float = 10.0

    languages: str = "zh,ja,es,fr"
    levels: str = "1"

    enable_scheduler: bool = True
    internal_job_token: str = ""

    max_message_length: int = 500
    max_messages_per_round: int = 30
    max_messages_per_day: int = 100
    rate_limit: str = "20/minute"
    history_messages: int = 12
    recent_sentences_for_dedupe: int = 60

    @property
    def language_list(self) -> list[str]:
        return [x.strip() for x in self.languages.split(",") if x.strip()]

    @property
    def level_list(self) -> list[int]:
        return [int(x) for x in self.levels.split(",") if x.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


LANGUAGE_NAMES = {
    "zh": "Mandarin Chinese",
    "ja": "Japanese",
    "ko": "Korean",
    "es": "Spanish",
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "pt": "Portuguese",
    "en": "English",
}


def language_name(code: str) -> str:
    return LANGUAGE_NAMES.get(code, code)
