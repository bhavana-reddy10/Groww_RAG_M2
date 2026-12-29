"""Call the LLM. Everything that is specific to Groq is in this file.

Groq's limits are low (see config/settings.yaml), so a failed call is never repeated
here: the caller has a fixed reply ready.
"""

import logging
import os
import time
from typing import Any, Protocol

import groq
from dotenv import load_dotenv

from src.config import ENV_PATH, Settings

logger = logging.getLogger(__name__)
# At DEBUG, the Groq client logs whole requests, including the user's question.
logging.getLogger("groq").setLevel(logging.INFO)

DEFAULT_WAIT_SECONDS = 60  # after a rate limit, if Groq does not say how long


class LLMUnavailableError(Exception):
    """No reply could be obtained. Do not try again for this question."""


class LLM(Protocol):
    def complete(self, system: str, user: str, schema: dict[str, Any] | None = None) -> str:
        """Return the reply, or "" if it was empty or cut off.

        With a schema, the reply is JSON that follows it.
        """
        ...


class GroqLLM:
    def __init__(self, client: groq.Groq, settings: Settings):
        self._client = client
        self._settings = settings
        self._blocked_until = 0.0

    @classmethod
    def from_environment(cls, settings: Settings) -> "GroqLLM | None":
        """Read GROQ_API_KEY from the environment or .env; None if it is not set."""
        load_dotenv(ENV_PATH)
        key = os.environ.get("GROQ_API_KEY", "").strip()
        if not key:
            logger.warning("GROQ_API_KEY is not set, so only fixed sentences will be used")
            return None
        # The client's own retries would use up the request limits.
        client = groq.Groq(api_key=key, timeout=settings.llm_timeout_seconds, max_retries=0)
        return cls(client, settings)

    def complete(self, system: str, user: str, schema: dict[str, Any] | None = None) -> str:
        if time.monotonic() < self._blocked_until:
            raise LLMUnavailableError("waiting for a rate limit to pass")

        options: dict[str, Any] = {}
        if schema:
            options["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "reply", "strict": True, "schema": schema},
            }
        try:
            raw = self._client.chat.completions.with_raw_response.create(
                model=self._settings.llm_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0,
                reasoning_effort="low",
                include_reasoning=False,
                max_completion_tokens=self._settings.llm_max_output_tokens,
                **options,
            )
            reply = raw.parse()
        except groq.RateLimitError as error:
            wait = read_seconds(error.response.headers.get("retry-after"))
            self._blocked_until = time.monotonic() + wait
            logger.warning("llm rate limit reached, pausing calls for %.0f s", wait)
            raise LLMUnavailableError("rate limit") from None
        except groq.GroqError as error:
            # Log the type only: the message can quote the request.
            status = getattr(error, "status_code", None)
            logger.warning("llm call failed: %s status=%s", type(error).__name__, status)
            raise LLMUnavailableError(type(error).__name__) from None

        choice = reply.choices[0]
        if reply.usage:
            logger.info(
                "llm tokens=%d prompt=%d output=%d finish=%s requests_left_today=%s",
                reply.usage.total_tokens,
                reply.usage.prompt_tokens,
                reply.usage.completion_tokens,
                choice.finish_reason,
                raw.headers.get("x-ratelimit-remaining-requests"),
            )
        if choice.finish_reason != "stop":
            return ""
        return (choice.message.content or "").strip()


def read_seconds(value: str | None) -> float:
    try:
        return max(float(value), 0)
    except (TypeError, ValueError):
        return DEFAULT_WAIT_SECONDS
