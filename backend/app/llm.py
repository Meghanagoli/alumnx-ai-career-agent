"""The only place that calls Gemini. Checks the budget, logs tokens, cost and latency."""
import time

from google import genai
from google.genai import types

from . import db
from .config import create_once, get_settings
from .limits import Context, check_budget


class AIUnavailable(Exception):
    """The message is safe to show to the user."""

    def __init__(self, message: str = "Something went wrong while writing the answer. Please try again."):
        super().__init__(message)


def _failure(error: Exception) -> AIUnavailable:
    if getattr(error, "code", None) == 429:
        return AIUnavailable("Many people are using the assistant right now. Please wait a minute and send it again.")
    return AIUnavailable("The AI service is not responding right now. Please try again in a moment.")


@create_once
def client() -> genai.Client:
    return genai.Client(
        api_key=get_settings().gemini_api_key,
        # Measured: most calls take 1 to 3 seconds, but a few hang for a minute or fail. Retrying works better than waiting.
        http_options=types.HttpOptions(base_url=get_settings().gemini_base_url or None, timeout=10_000, retry_options=types.HttpRetryOptions(attempts=4, initial_delay=0.5, max_delay=4)),
    )


def _size(contents, config=None) -> int:
    """Rough token estimate (4 characters per token), used only for the pre-call check."""
    total = len(contents) if isinstance(contents, str) else sum(len(c.model_dump_json(exclude_none=True)) for c in contents)
    if config is not None:
        total += len(str(config.system_instruction or ""))
    return total // 4 + 1


def _cost(input_tokens: int, output_tokens: int) -> float:
    s = get_settings()
    return (input_tokens * s.chat_input_price + output_tokens * s.chat_output_price) / 1_000_000


def generate(ctx: Context, stage: str, contents, max_output_tokens: int, **config) -> types.GenerateContentResponse:
    model = get_settings().chat_model
    cfg = types.GenerateContentConfig(
        max_output_tokens=max_output_tokens, temperature=0.2,
        thinking_config=types.ThinkingConfig(thinking_level=types.ThinkingLevel.MINIMAL), **config)
    estimate = _size(contents, cfg)
    check_budget(ctx, estimate + max_output_tokens, _cost(estimate, max_output_tokens))
    start = time.perf_counter()
    try:
        response = client().models.generate_content(model=model, contents=contents, config=cfg)
    except Exception as error:
        db.log(ctx, "gemini", stage, model=model, ok=False, error=type(error).__name__,
               code=getattr(error, "code", None), latency_ms=int((time.perf_counter() - start) * 1000))
        raise _failure(error) from error
    usage = response.usage_metadata
    tokens_in = (usage and usage.prompt_token_count) or 0
    # Thinking tokens are billed as output.
    tokens_out = ((usage and usage.candidates_token_count) or 0) + ((usage and usage.thoughts_token_count) or 0)
    db.log(ctx, "gemini", stage, model=model, input_tokens=tokens_in, output_tokens=tokens_out,
           cost_usd=_cost(tokens_in, tokens_out), latency_ms=int((time.perf_counter() - start) * 1000),
           cached_tokens=(usage and usage.cached_content_token_count) or 0)
    return response


def embed(ctx: Context, stage: str, text: str) -> list[float]:
    s = get_settings()
    # The embedding response does not report tokens, so this count is an estimate.
    tokens = _size(text)
    cost = tokens * s.embed_input_price / 1_000_000
    check_budget(ctx, tokens, cost)
    start = time.perf_counter()
    try:
        result = client().models.embed_content(
            model=s.embed_model, contents=text,
            config=types.EmbedContentConfig(output_dimensionality=s.embed_dim))
        vector = result.embeddings[0].values
    except Exception as error:
        db.log(ctx, "gemini", stage, model=s.embed_model, ok=False, error=type(error).__name__,
               code=getattr(error, "code", None), latency_ms=int((time.perf_counter() - start) * 1000))
        raise _failure(error) from error
    db.log(ctx, "gemini", stage, model=s.embed_model, input_tokens=tokens, cost_usd=cost,
           latency_ms=int((time.perf_counter() - start) * 1000), estimated=True)
    return vector


def embed_query(ctx: Context, question: str) -> list[float]:
    return embed(ctx, "query_embedding", f"task: search result | query: {question}")


def embed_document(ctx: Context, section: str, content: str) -> list[float]:
    return embed(ctx, "kb_ingestion", f"title: {section} | text: {content}")
