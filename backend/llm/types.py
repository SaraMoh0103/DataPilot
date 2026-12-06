from dataclasses import dataclass
from enum import Enum


class ErrorKind(str, Enum):
    RATE_LIMIT = "rate_limit"
    TIMEOUT = "timeout"
    CONNECTION = "connection"
    AUTH = "auth"
    NOT_FOUND = "not_found"      # e.g. a retired or misspelled model name
    BAD_REQUEST = "bad_request"  # our request is malformed
    SERVER = "server"
    EMPTY = "empty"              # provider answered with no text
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class LLMRequest:
    system_prompt: str
    user_prompt: str
    temperature: float = 0.2
    json_mode: bool = False


@dataclass(frozen=True)
class Attempt:
    provider: str
    model: str
    is_fallback: bool
    success: bool
    latency_ms: int
    error_kind: ErrorKind | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class LLMResult:
    text: str
    provider: str
    model: str
    used_fallback: bool
    latency_ms: int
    attempts: tuple[Attempt, ...]


class ProviderError(Exception):
    """One provider failed. Raised by adapters, handled by the manager."""

    def __init__(self, provider: str, model: str, kind: ErrorKind, message: str):
        super().__init__(f"{provider} / {model} [{kind.value}]: {message}")
        self.provider = provider
        self.model = model
        self.kind = kind
        self.message = message

    @property
    def should_fallback(self) -> bool:
        return self.kind is not ErrorKind.BAD_REQUEST


class LLMError(Exception):
    """No provider could answer. Carries every attempt for logging."""

    def __init__(self, message: str, attempts: tuple[Attempt, ...] = ()):
        super().__init__(message)
        self.attempts = attempts