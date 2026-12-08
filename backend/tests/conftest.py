import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent):
    sys.path.insert(0, str(folder))

import pytest


@pytest.fixture
def fake_llm(monkeypatch):
    """
    fake_llm(json_fn=..., text_fn=...) replaces the model calls used by the assistant.
    By default the "LLM" is down, so no test can ever reach Gemini or Groq.
    """
    from llm import LLMError
    from ai_assistant import query_generator as qg, response_generator as rg

    def install(json_fn=None, text_fn=None):
        def fake_json(system, user, *args, purpose="general", **kwargs):
            if json_fn is None:
                raise LLMError("LLM unavailable (test)")
            return json_fn(system, user, purpose)

        def fake_text(system, user, *args, purpose="general", **kwargs):
            if text_fn is None:
                raise LLMError("LLM unavailable (test)")
            return text_fn(system, user, purpose)

        monkeypatch.setattr(qg, "ask_llm_json", fake_json)
        monkeypatch.setattr(rg, "ask_llm_json", fake_json)
        monkeypatch.setattr(rg, "ask_llm", fake_text)

    install()
    return install