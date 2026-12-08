import os


def privacy_mode() -> bool:
    """ASSISTANT_PRIVACY_MODE=true -> the LLM sees column names and types only, never data values."""
    return os.getenv("ASSISTANT_PRIVACY_MODE", "false").strip().lower() in {"1", "true", "yes", "on"}