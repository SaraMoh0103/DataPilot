import groq

from .base import LLMAdapter, kind_from_status
from .config import ProviderConfig
from .types import ErrorKind, LLMRequest


class GroqAdapter(LLMAdapter):
    name = "groq"

    def __init__(self, config: ProviderConfig):
        super().__init__(config)
        # max_retries=0: let the manager decide what to do on failure.
        self._client = groq.Groq(
            api_key=config.api_key,
            timeout=config.timeout_seconds,
            max_retries=0,
        )

    def complete(self, request: LLMRequest) -> str:
        system_prompt = request.system_prompt
        extra_options = {}

        if request.json_mode:
            extra_options["response_format"] = {"type": "json_object"}
            # Groq's JSON mode expects the prompt to mention JSON.
            if "json" not in f"{system_prompt} {request.user_prompt}".lower():
                system_prompt += "\n\nRespond with a valid JSON object only."

        try:
            completion = self._client.chat.completions.create(
                model=self.config.model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": request.user_prompt},
                ],
                temperature=request.temperature,
                **extra_options,
            )
        except groq.APITimeoutError as exc:
            raise self.error(ErrorKind.TIMEOUT, str(exc) or "request timed out") from exc
        except groq.APIConnectionError as exc:
            raise self.error(ErrorKind.CONNECTION, str(exc) or "connection failed") from exc
        except groq.APIStatusError as exc:
            message = str(exc)
            raise self.error(kind_from_status(exc.status_code, message), message) from exc
        except groq.APIError as exc:
            raise self.error(ErrorKind.UNKNOWN, str(exc)) from exc
        except Exception as exc:
            raise self.error(ErrorKind.UNKNOWN, f"{type(exc).__name__}: {exc}") from exc

        text = completion.choices[0].message.content if completion.choices else None
        if not text:
            raise self.error(ErrorKind.EMPTY, "Groq returned no text.")
        return text