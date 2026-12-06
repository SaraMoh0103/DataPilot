import json
import logging
import re

from .config import load_llm_settings
from .manager import LLMManager
from .types import LLMError, LLMRequest, LLMResult

__all__ = ["ask_llm", "ask_llm_detailed", "ask_llm_json", "get_llm_manager", "LLMError", "LLMResult"]

logger = logging.getLogger("datapilot.llm")

_manager: LLMManager | None = None
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def get_llm_manager() -> LLMManager:
    global _manager
    if _manager is None:
        _manager = LLMManager(load_llm_settings())
    return _manager


def ask_llm_detailed(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    json_mode: bool = False,
    *,
    purpose: str = "general",
) -> LLMResult:
    request = LLMRequest(system_prompt, user_prompt, temperature, json_mode)

    try:
        result = get_llm_manager().ask(request)
    except LLMError as exc:
        logger.error("LLM [%s] failed: %s", purpose, exc)
        raise

    logger.info(
        "LLM [%s] answered by %s / %s in %d ms (fallback used: %s)",
        purpose, result.provider, result.model, result.latency_ms, result.used_fallback,
    )
    return result


def ask_llm(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    *,
    purpose: str = "general",
) -> str:
    return ask_llm_detailed(system_prompt, user_prompt, temperature, purpose=purpose).text


def parse_json_text(text: str) -> dict | list:
    cleaned = _FENCE.sub("", text.strip()).strip()
    return json.loads(cleaned)


def ask_llm_json(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.0,
    *,
    purpose: str = "general",
) -> dict | list:
    last_error: Exception | None = None
    for _ in range(2):  # one retry if the model returns broken JSON
        result = ask_llm_detailed(
            system_prompt, user_prompt, temperature, json_mode=True, purpose=purpose
        )
        try:
            return parse_json_text(result.text)
        except ValueError as exc:
            last_error = exc
    raise LLMError(f"The model did not return valid JSON: {last_error}")