import logging
import os
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("datapilot.llm")

SUPPORTED_PROVIDERS = ("gemini", "groq")


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    api_key: str
    model: str
    timeout_seconds: float


@dataclass(frozen=True)
class LLMSettings:
    primary: ProviderConfig
    fallback: ProviderConfig | None


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def _load_provider_config(name: str, timeout_seconds: float) -> ProviderConfig:
    if name not in SUPPORTED_PROVIDERS:
        raise ValueError(
            f"Unknown provider '{name}'. Choose one of: {', '.join(SUPPORTED_PROVIDERS)}"
        )

    prefix = name.upper()
    api_key = os.getenv(f"{prefix}_API_KEY", "").strip()
    model = os.getenv(f"{prefix}_MODEL", "").strip()

    missing = []
    if not api_key:
        missing.append(f"{prefix}_API_KEY")
    if not model:
        missing.append(f"{prefix}_MODEL")
    if missing:
        raise ValueError("Missing in .env: " + ", ".join(missing))

    return ProviderConfig(name=name, api_key=api_key, model=model, timeout_seconds=timeout_seconds)


def load_llm_settings() -> LLMSettings:
    timeout_seconds = float(os.getenv("LLM_TIMEOUT_SECONDS", "30"))

    primary_name = os.getenv("LLM_PROVIDER", "gemini").strip().lower()
    primary = _load_provider_config(primary_name, timeout_seconds)  # fails loudly

    fallback = None
    if _env_flag("LLM_FALLBACK_ENABLED"):
        fallback_name = os.getenv("LLM_FALLBACK_PROVIDER", "").strip().lower()
        if not fallback_name:
            logger.warning("LLM_FALLBACK_ENABLED is true but LLM_FALLBACK_PROVIDER is empty; fallback disabled.")
        elif fallback_name == primary_name:
            logger.warning("Fallback provider equals the primary provider; fallback disabled.")
        else:
            try:
                fallback = _load_provider_config(fallback_name, timeout_seconds)
            except ValueError as exc:
                logger.warning("Fallback provider not usable (%s); fallback disabled.", exc)

    return LLMSettings(primary=primary, fallback=fallback)