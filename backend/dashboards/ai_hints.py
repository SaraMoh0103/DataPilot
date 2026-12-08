"""
Optional AI help for tables whose column names the rules cannot read (for example Arabic names).
Only column names and statistics are sent, never cell values. The answer is saved next to the dataset,
so the same table always gets the same dashboard and the AI is not asked again.
"""
import hashlib
import json
import logging
import os
from pathlib import Path

logger = logging.getLogger("datapilot.dashboard")

HINTS_FILE = "dashboard_hints.json"

_SYSTEM_PROMPT = (
    "You are a data analyst. You are given the column names and summary statistics of a table. Column names may be "
    "in any language. Decide which columns a business dashboard should use. Reply with JSON only."
)

_INSTRUCTIONS = """Answer with:
- "metric": the main NUMERIC column to add up or average (sales, revenue, amount, price...). null if there is none.
- "date": the main date column. null if there is none.
- "dimensions": up to 4 category columns worth breaking the metric down by, best first (region, product, category...).
- "entity": the column that identifies customers, users or employees. null if there is none.
Use ONLY column names from the list. If you are unsure, use null or an empty list.

Return exactly: {"metric": null, "date": null, "dimensions": [], "entity": null}

Columns:
"""


def ai_enabled() -> bool:
    return os.getenv("DASHBOARD_USE_LLM", "true").strip().lower() in ("1", "true", "yes", "on")


def _fingerprint(columns: list[dict]) -> str:
    return hashlib.sha1(json.dumps([(c["name"], c["kind"]) for c in columns], ensure_ascii=False).encode()).hexdigest()


def request_hints(columns: list[dict]) -> dict | None:
    from llm import LLMError, ask_llm_json

    payload = []
    for c in columns:
        item = {"name": c["name"], "kind": c["kind"], "unique_count": c["n_unique"],
                "unique_ratio": round(c["unique_ratio"], 3), "filled_ratio": round(c["coverage"], 3)}
        if c["kind"] == "numeric":
            item["min"], item["max"] = c["min"], c["max"]
        payload.append(item)

    logger.info("Calling the AI for dashboard hints (%d columns)", len(payload))
    try:
        answer = ask_llm_json(_SYSTEM_PROMPT, _INSTRUCTIONS + json.dumps(payload, ensure_ascii=False),
                              temperature=0.0, purpose="dashboard_hints")
    except LLMError as exc:
        logger.warning("AI dashboard hints unavailable: %s", exc)
        return None
    except Exception:
        logger.exception("AI dashboard hints failed")
        return None
    return answer if isinstance(answer, dict) else None


def cached_hints(folder: Path, columns: list[dict]) -> dict | None:
    """The saved answer for this exact set of columns, or a fresh one (saved for next time)."""
    path = folder / HINTS_FILE
    fingerprint = _fingerprint(columns)
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if saved.get("fingerprint") == fingerprint:
            return saved.get("hints")
    except (OSError, ValueError):
        pass

    hints = request_hints(columns)
    if hints is None:
        return None
    try:
        temp = path.with_name(HINTS_FILE + ".tmp")
        temp.write_text(json.dumps({"fingerprint": fingerprint, "hints": hints}, ensure_ascii=False), encoding="utf-8")
        os.replace(temp, path)
    except OSError:
        logger.warning("Could not save the dashboard hints; they will be asked for again next time.")
    return hints