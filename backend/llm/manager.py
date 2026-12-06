import logging
import time

from .base import LLMAdapter
from .config import LLMSettings, ProviderConfig
from .gemini_adapter import GeminiAdapter
from .groq_adapter import GroqAdapter
from .types import Attempt, LLMError, LLMRequest, LLMResult, ProviderError

logger = logging.getLogger("datapilot.llm")

ADAPTER_CLASSES: dict[str, type[LLMAdapter]] = {
    "gemini": GeminiAdapter,
    "groq": GroqAdapter,
}


def _build_adapter(config: ProviderConfig) -> LLMAdapter:
    return ADAPTER_CLASSES[config.name](config)


class LLMManager:
    def __init__(self, settings: LLMSettings):
        self.primary: LLMAdapter = _build_adapter(settings.primary)
        self.fallback: LLMAdapter | None = (
            _build_adapter(settings.fallback) if settings.fallback else None
        )

    def ask(self, request: LLMRequest) -> LLMResult:
        chain: list[tuple[LLMAdapter, bool]] = [(self.primary, False)]
        if self.fallback:
            chain.append((self.fallback, True))

        attempts: list[Attempt] = []

        for adapter, is_fallback in chain:
            started = time.perf_counter()
            try:
                text = adapter.complete(request)
            except ProviderError as error:
                latency_ms = int((time.perf_counter() - started) * 1000)
                attempts.append(
                    Attempt(
                        provider=adapter.name,
                        model=adapter.model,
                        is_fallback=is_fallback,
                        success=False,
                        latency_ms=latency_ms,
                        error_kind=error.kind,
                        error_message=error.message,
                    )
                )
                logger.warning("LLM attempt failed: %s", error)
                if not error.should_fallback:
                    break
                continue

            latency_ms = int((time.perf_counter() - started) * 1000)
            attempts.append(
                Attempt(
                    provider=adapter.name,
                    model=adapter.model,
                    is_fallback=is_fallback,
                    success=True,
                    latency_ms=latency_ms,
                )
            )
            return LLMResult(
                text=text,
                provider=adapter.name,
                model=adapter.model,
                used_fallback=is_fallback,
                latency_ms=sum(a.latency_ms for a in attempts),
                attempts=tuple(attempts),
            )

        summary = " | ".join(
            f"{a.provider}/{a.model}: {a.error_kind.value if a.error_kind else 'ok'}: {a.error_message}"
            for a in attempts
        )
        raise LLMError(f"All LLM providers failed. {summary}", tuple(attempts))