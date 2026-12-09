"""One optional LLM call that words the computed findings as a short business summary. Cached per set of findings."""
import hashlib
import json
import logging
from pathlib import Path

from ai_assistant.config import privacy_mode
from ai_assistant.response_generator import _collect_numbers, ungrounded_numbers
from llm import LLMError, ask_llm

logger = logging.getLogger("datapilot.analytics")

CACHE_FILE = "eda_summary.json"
SYSTEM = """You write a short business summary of a data exploration for a small business owner.
Write 3 to 4 plain sentences. Use ONLY numbers that appear in the findings; never calculate or invent numbers.
Do not claim causes. If you mention a relationship between two columns, say it is a pattern, not proof that one affects the other.
Start with the most important finding."""


def _findings(eda: dict) -> dict:
    return {"rows": eda["n_rows"], "columns": eda["n_cols"], "findings": [i["text"] for i in eda["insights"]]}


def ai_summary(directory: Path, eda: dict) -> str | None:
    """The summary text, or None (privacy mode, no findings, LLM down, or the text contained a number not in the findings)."""
    if privacy_mode() or not eda["insights"]:
        return None

    payload = _findings(eda)
    key = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    cache = Path(directory) / CACHE_FILE
    try:
        stored = json.loads(cache.read_text(encoding="utf-8"))
        if stored.get("key") == key and isinstance(stored.get("summary"), str):
            return stored["summary"]
    except (OSError, ValueError):
        pass

    try:
        text = ask_llm(SYSTEM, f"Findings:\n{json.dumps(payload, ensure_ascii=False)}", purpose="eda_summary").strip()
    except LLMError:
        return None
    if not text:
        return None

    allowed: set = set()
    _collect_numbers(payload, allowed)
    bad = ungrounded_numbers(text, allowed)
    if bad:
        logger.warning("EDA summary contained numbers that are not in the findings %s; not shown.", bad)
        return None
    try:
        cache.write_text(json.dumps({"key": key, "summary": text}), encoding="utf-8")
    except OSError:
        logger.warning("Could not cache the EDA summary.")
    return text
