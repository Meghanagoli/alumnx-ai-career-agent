import threading
from functools import lru_cache, wraps

from pydantic_settings import BaseSettings, SettingsConfigDict


def create_once(function):
    """Like lru_cache, but parallel first calls wait instead of each creating their own copy."""
    lock, cached = threading.Lock(), lru_cache(function)

    @wraps(function)
    def wrapper():
        with lock:
            return cached()
    return wrapper


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    gemini_api_key: str = ""
    # Needed for keys from the FDE Talent Hunt. Leave empty for a key from Google AI Studio.
    gemini_base_url: str = ""
    alumnx_mcp_url: str = ""
    database_url: str = ""
    supabase_url: str = ""
    admin_emails: str = ""
    high_limit_emails: str = ""
    frontend_origins: str = "http://localhost:5173"

    chat_model: str = "gemini-3.1-flash-lite"
    embed_model: str = "gemini-embedding-2"
    embed_dim: int = 768
    # USD per 1M tokens. Update here if Google changes its prices.
    chat_input_price: float = 0.25
    chat_output_price: float = 1.50
    embed_input_price: float = 0.20
    inr_per_usd: float = 93.0

    top_k: int = 5
    # If the best chunk is below this cosine similarity, the agent says it does not know.
    # Measured with scripts/evaluate.py: real questions scored 0.70 or more, unrelated ones 0.58 or less.
    min_similarity: float = 0.60
    history_messages: int = 10
    # Like WhatsApp: a message sent after a longer gap than this starts a new conversation.
    session_gap_hours: float = 6

    user_messages_per_minute: int = 10
    user_messages_per_day: int = 25
    user_tokens_per_day: int = 150_000
    user_resumes_per_day: int = 5
    # One message can ask several things. After this many tokens (about 6 Knowledge Base questions) the rest is left out.
    tokens_per_message: int = 15_000
    ip_requests_per_minute: int = 30
    # Protects the Rs 50 credit. Reviewers can use twice as much, so other users cannot lock them out.
    app_cost_per_day_inr: float = 10.0
    max_message_chars: int = 1000
    max_resume_bytes: int = 5 * 1024 * 1024

    @staticmethod
    def _emails(value: str) -> set[str]:
        return {e.strip().lower() for e in value.split(",") if e.strip()}

    def is_admin(self, email: str) -> bool:
        return email.lower() in self._emails(self.admin_emails)

    def limit_factor(self, email: str) -> int:
        return 10 if email.lower() in self._emails(self.high_limit_emails) else 1


@lru_cache
def get_settings() -> Settings:
    return Settings()
