import httpx
from google import genai
from google.genai import errors, types

from .base import LLMAdapter, kind_from_status
from .config import ProviderConfig
from .types import ErrorKind, LLMRequest


class GeminiAdapter(LLMAdapter):
    name = "gemini"

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        self._client = genai.Client(
            api_key=config.api_key,
            http_options=types.HttpOptions(timeout=int(config.timeout_seconds * 1000)),
        )

    def complete(self, request: LLMRequest) -> str:
        generation_config = types.GenerateContentConfig(
            system_instruction=request.system_prompt,
            temperature=request.temperature,
            response_mime_type="application/json" if request.json_mode else None,
        )

        try:
            response = self._client.models.generate_content(
                model=self.config.model,
                contents=request.user_prompt,
                config=generation_config,
            )
        except errors.APIError as exc:
            message = str(getattr(exc, "message", None) or exc)
            kind = kind_from_status(getattr(exc, "code", None), message)
            raise self.error(kind, message) from exc
        except httpx.TimeoutException as exc:
            raise self.error(ErrorKind.TIMEOUT, str(exc) or "request timed out") from exc
        except httpx.TransportError as exc:
            raise self.error(ErrorKind.CONNECTION, str(exc) or "connection failed") from exc
        except Exception as exc:
            raise self.error(ErrorKind.UNKNOWN, f"{type(exc).__name__}: {exc}") from exc

        text = response.text
        if not text:
            raise self.error(
                ErrorKind.EMPTY,
                "Gemini returned no text (it may have been blocked by safety filters).",
            )
        return text