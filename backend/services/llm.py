"""Bounded provider calls with structured, sanitized failure information."""
from dataclasses import dataclass
import logging
import os
from groq import Groq
from backend.config import GROQ_MODEL, PROMPT_MAX_CHARS

logger = logging.getLogger(__name__)


@dataclass
class LLMResult:
    success: bool
    output: str
    source: str = "fallback"
    retryable: bool = False
    error: str | None = None


def complete(prompt, fallback, max_tokens=200, temperature=0.3):
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return LLMResult(False, fallback)
    try:
        client = Groq(api_key=key, timeout=float(os.getenv("GROQ_TIMEOUT_SECONDS", "5")), max_retries=0)
        response = client.chat.completions.create(
            model=GROQ_MODEL, messages=[{"role": "user", "content": prompt[:PROMPT_MAX_CHARS]}],
            max_tokens=max_tokens, temperature=temperature,
        )
        output = (response.choices[0].message.content or "").strip()
        if not output:
            return LLMResult(False, fallback, retryable=True, error="EmptyProviderResponse")
        return LLMResult(True, output, "groq")
    except Exception as exc:
        code = getattr(exc, "status_code", None)
        retryable = code in {408, 409, 429} or (code is not None and code >= 500) or isinstance(exc, (TimeoutError, ConnectionError)) or type(exc).__name__ in {"APIConnectionError", "APITimeoutError"}
        # Never log provider exception bodies: they can contain credentials or trace attributes.
        error = type(exc).__name__
        logger.warning("Groq request failed: type=%s retryable=%s", error, retryable)
        return LLMResult(False, fallback, retryable=retryable, error=error)
