from abc import ABC, abstractmethod

from .config import ProviderConfig
from .types import ErrorKind, LLMRequest, ProviderError


def kind_from_status(status_code: int | None, message: str = "") -> ErrorKind:
    """Translate an HTTP status code into our standard ErrorKind."""
    if status_code == 429:
        return ErrorKind.RATE_LIMIT
    if status_code in (401, 403) or "api key" in message.lower():
        return ErrorKind.AUTH
    if status_code == 404:
        return ErrorKind.NOT_FOUND
    if status_code in (408, 504):
        return ErrorKind.TIMEOUT
    if status_code is not None and status_code >= 500:
        return ErrorKind.SERVER
    if status_code in (400, 422):
        return ErrorKind.BAD_REQUEST
    return ErrorKind.UNKNOWN


class LLMAdapter(ABC):
    """The contract: take an LLMRequest, return text, or raise ProviderError."""

    name: str = ""

    def __init__(self, config: ProviderConfig):
        self.config = config

    @property
    def model(self) -> str:
        return self.config.model

    @abstractmethod
    def complete(self, request: LLMRequest) -> str:
        ...

    def error(self, kind: ErrorKind, message: str) -> ProviderError:
        return ProviderError(self.name, self.model, kind, message)