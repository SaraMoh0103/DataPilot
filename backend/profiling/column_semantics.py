import json
import logging
import re

import pandas as pd

logger = logging.getLogger("datapilot.quality")

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------
MIN_VALUES_FOR_PATTERNS = 30        # fewer non-empty values than this: not enough evidence to trust a pattern
NEAR_UNIQUE_RATIO = 0.9             # "almost every value appears only once"
SHAPE_COVERAGE = 0.95               # share of values that must follow the same format
RARE_NEGATIVE_SHARE = 0.005         # negatives this rare (0.5%) look like mistakes
MIN_VALUES_FOR_RARE_NEGATIVES = 100
NEGATIVE_SHARE_LIMIT = 0.05         # above 5% negatives, negatives are normal for the column

# Column-name words are WEAK hints: they support a decision but never decide alone.
NON_NEGATIVE_WORDS = {
    "price", "quantity", "qty", "amount", "revenue", "sales", "cost", "discount", "age", "units", "total",
    "salary", "wage", "income", "fee", "weight", "height", "distance", "duration", "stock", "inventory",
    "population", "count", "views", "visits", "clicks", "hours", "size", "volume", "area", "length",
}
SIGNED_WORDS = {
    "change", "growth", "diff", "difference", "delta", "variance", "net", "profit", "margin",
    "balance", "gain", "loss",
}
IDENTITY_WORDS = {
    "id", "uuid", "guid", "isbn", "issn", "sku", "barcode", "upc", "ean", "iban", "ssn", "nid",
    "passport", "serial", "code", "zip", "postal", "postcode", "phone", "mobile", "tel", "fax",
}

_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def name_tokens(name: str) -> list[str]:
    """'UnitPrice' / 'unit_price' / 'Unit Price' -> ['unit', 'price']"""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", str(name))
    return [token for token in re.split(r"[^a-z0-9]+", spaced.lower()) if token]


def is_text_series(series: pd.Series) -> bool:
    return series.dtype == object or pd.api.types.is_string_dtype(series)


def _shape(text: str) -> str:
    """'ORD-000047' -> 'AAA-999999' (letters become A or a, digits become 9, punctuation stays)."""
    out = []
    for char in text:
        if char.isdigit():
            out.append("9")
        elif char.isalpha():
            out.append("A" if char.isupper() else "a")
        else:
            out.append(char)
    return "".join(out)


def _collapsed_shape(text: str) -> str:
    """'C1417' -> 'A9+': runs of the same symbol are merged, so IDs of different lengths share one shape."""
    return re.sub(r"(.)\1+", r"\1+", _shape(text))


def _top_shape(counts: pd.Series, shape_fn) -> tuple[str, float]:
    grouped: dict[str, int] = {}
    for value, count in counts.items():
        key = shape_fn(value)
        grouped[key] = grouped.get(key, 0) + int(count)
    top = max(grouped, key=grouped.get)
    return top, grouped[top] / int(counts.sum())


# ---------------------------------------------------------------------------
# Layer 1: evidence from the data itself
# ---------------------------------------------------------------------------
def structure_evidence(series: pd.Series, info: dict) -> dict:
    values = series.dropna()
    n = len(values)
    evidence = {
        "unique_ratio": 0.0,
        "format": None,
        "structure_code": False,   # values follow a fixed code-like format (or are a dense sequence)
        "structure_key": False,    # ... and almost every value is distinct
        "negative_share": None,
        "negative_count": 0,
    }
    if n == 0:
        return evidence

    unique_ratio = float(values.nunique() / n)
    evidence["unique_ratio"] = round(unique_ratio, 4)
    near_unique = unique_ratio >= NEAR_UNIQUE_RATIO
    is_integer_type = str(info.get("polars_dtype", "")).startswith(("Int", "UInt"))

    if info["kind"] in ("categorical", "text") and is_text_series(series) and n >= MIN_VALUES_FOR_PATTERNS:
        counts = values.astype(str).str.strip().value_counts()
        top_exact, exact_cover = _top_shape(counts, _shape)
        top_collapsed, collapsed_cover = _top_shape(counts, _collapsed_shape)
        uuid_cover = sum(int(c) for v, c in counts.items() if _UUID.match(v)) / int(counts.sum())

        # Fixed format with a digit. All-digit formats (e.g. an age written as text) also need high uniqueness.
        fixed = (
            exact_cover >= SHAPE_COVERAGE
            and "9" in top_exact
            and (top_exact.strip("9") != "" or unique_ratio >= 0.5)
        )
        # Letters + digits in a consistent pattern but different lengths (C1, C12, C1234).
        variable = (
            collapsed_cover >= SHAPE_COVERAGE
            and "9" in top_collapsed
            and ("A" in top_collapsed or "a" in top_collapsed)
        )
        if fixed:
            evidence["format"] = top_exact
        elif variable:
            evidence["format"] = top_collapsed
        elif uuid_cover >= SHAPE_COVERAGE:
            evidence["format"] = "UUID"
        evidence["structure_code"] = evidence["format"] is not None

    elif is_integer_type and n >= MIN_VALUES_FOR_PATTERNS:
        ints = values.astype("int64")  # whole numbers (they are floats only because of missing values)
        digit_counts = ints.abs().astype(str).str.len().value_counts()
        top_length, length_cover = int(digit_counts.index[0]), float(digit_counts.iloc[0] / n)
        span = int(ints.max()) - int(ints.min()) + 1
        sequential = near_unique and ints.nunique() / span >= NEAR_UNIQUE_RATIO
        long_fixed = near_unique and length_cover >= SHAPE_COVERAGE and top_length >= 6
        if sequential:
            evidence["format"] = "sequential numbers"
        elif long_fixed:
            evidence["format"] = f"{top_length}-digit numbers"
        evidence["structure_code"] = sequential or long_fixed

    evidence["structure_key"] = evidence["structure_code"] and near_unique

    if info["kind"] == "numeric" and pd.api.types.is_numeric_dtype(values):
        negatives = int((values < 0).sum())
        evidence["negative_count"] = negatives
        evidence["negative_share"] = negatives / n

    return evidence


def decide_column_roles(df: pd.DataFrame, profile: dict, llm_hints: dict | None = None) -> dict:
    """
    For every column decide: is it a key (every value should be unique), is it an identifier/code
    (a label, not a quantity), and should it be non-negative ("high" or "suspected" confidence).
    """
    llm_hints = llm_hints or {}
    roles = {}

    for info in profile["columns"]:
        name = info["name"]
        tokens = set(name_tokens(name))
        evidence = structure_evidence(df[name], info)
        hint = llm_hints.get(name, {})
        reasons = []

        ratio = evidence["unique_ratio"]
        near_unique = ratio >= NEAR_UNIQUE_RATIO
        is_text_or_int = info["kind"] in ("categorical", "text") or str(info["polars_dtype"]).startswith(("Int", "UInt"))
        name_says_identity = bool(IDENTITY_WORDS & tokens)
        llm_identifier = is_text_or_int and hint.get("role") in ("identifier", "code")

        # ---- key: every value should be unique
        is_key = False
        if is_text_or_int and near_unique:
            if evidence["structure_key"]:
                is_key = True
                reasons.append(f"Looks like a unique identifier: {ratio:.0%} of values are distinct and they share one format ({evidence['format']}).")
            elif name_says_identity:
                is_key = True
                reasons.append(f"The column name suggests an identifier and {ratio:.0%} of values are distinct.")
            elif hint.get("must_be_unique"):
                is_key = True
                reasons.append(f"An AI review says each row should have its own value, and the data agrees ({ratio:.0%} distinct).")
        elif hint.get("must_be_unique"):
            reasons.append(f"An AI review said this should be unique, but only {ratio:.0%} of values are distinct: ignored.")

        # ---- identifier / code: a label, not a quantity
        is_identifier = is_key or evidence["structure_code"] or name_says_identity or llm_identifier
        if is_identifier and not is_key:
            if evidence["structure_code"]:
                reasons.append(f"Looks like a code or label (format {evidence['format']}), not a quantity.")
            elif name_says_identity:
                reasons.append("The column name suggests an identifier or code, not a quantity.")
            else:
                reasons.append("An AI review says this is an identifier or code, not a quantity.")

        # ---- non-negative
        non_negative = None
        share = evidence["negative_share"]
        if info["kind"] == "numeric" and not is_identifier and share is not None and not (SIGNED_WORDS & tokens):
            expected_by_name = bool(NON_NEGATIVE_WORDS & tokens)
            expected_by_llm = bool(hint.get("non_negative"))
            if (expected_by_name or expected_by_llm) and share <= NEGATIVE_SHARE_LIMIT:
                non_negative = "high"
                source = "The column name" if expected_by_name else "An AI review"
                reasons.append(f"{source} says negative values are impossible, and only {share:.2%} of values are negative.")
            elif 0 < share <= RARE_NEGATIVE_SHARE and info["non_null_count"] >= MIN_VALUES_FOR_RARE_NEGATIVES:
                non_negative = "suspected"
                reasons.append(
                    f"Only {evidence['negative_count']:,} of {info['non_null_count']:,} values are negative ({share:.2%}). "
                    "In a column that is otherwise zero or higher, that looks like mistakes."
                )
            elif expected_by_llm and share > NEGATIVE_SHARE_LIMIT:
                reasons.append(f"An AI review said negatives are impossible, but {share:.0%} of values are negative: ignored.")

        roles[name] = {
            "is_key": is_key,
            "is_identifier": is_identifier,
            "non_negative": non_negative,
            "format": evidence["format"],
            "unique_ratio": evidence["unique_ratio"],
            "reasons": reasons,
        }
    return roles


# ---------------------------------------------------------------------------
# Layer 2: optional AI hints (sent: names and statistics only, never raw values)
# ---------------------------------------------------------------------------
_SYSTEM_PROMPT = (
    "You are a data quality assistant. You are given the column names and summary statistics of a table. "
    "From the NAME and the STATISTICS decide what each column represents. Column names may be in any language. "
    "Reply with JSON only."
)

_INSTRUCTIONS = """For every column answer:
- "role": one of identifier, code, measure, category, date, text, other
  identifier = labels one record or entity (order id, customer id, ISBN, national id)
  code = a formatted code that is not a quantity (zip code, phone number, SKU)
- "must_be_unique": true only if every row should have its own value (a primary key such as an order id or an ISBN in a book catalog). false for repeated references such as customer_id.
- "non_negative": true only if a negative number is impossible in the real world (price, quantity, age, weight, population, stock). false for profit, balance, temperature, change, growth, margin.
If you are unsure, answer false.

Return exactly: {"columns": [{"name": "...", "role": "...", "must_be_unique": false, "non_negative": false}]}

Columns:
"""


def _clean_hints(answer, known_names: set) -> dict | None:
    items = answer.get("columns") if isinstance(answer, dict) else answer
    if not isinstance(items, list):
        return None
    hints = {}
    for item in items:
        if not isinstance(item, dict) or item.get("name") not in known_names:
            continue
        hints[item["name"]] = {
            "role": str(item.get("role", "")).lower(),
            "must_be_unique": item.get("must_be_unique") is True,
            "non_negative": item.get("non_negative") is True,
        }
    return hints or None


def request_llm_hints(df: pd.DataFrame, profile: dict) -> dict | None:
    """Ask the LLM what the columns mean. Returns None when the AI is unavailable (Layer 1 still works)."""
    from llm import LLMError, ask_llm_json

    payload = []
    for info in profile["columns"]:
        evidence = structure_evidence(df[info["name"]], info)
        item = {
            "name": info["name"],
            "kind": info["kind"],
            "dtype": info["polars_dtype"],
            "unique_ratio": evidence["unique_ratio"],
            "missing_pct": info["missing_pct"],
        }
        if evidence["format"]:
            item["format"] = evidence["format"]  # a pattern like AAA-999999, never the real values
        if info["kind"] == "numeric":
            item["min"], item["max"] = info.get("min"), info.get("max")
            if evidence["negative_share"] is not None:
                item["negative_share"] = round(evidence["negative_share"], 4)
        else:
            item["unique_count"] = info["unique_count"]
        payload.append(item)

    # This line appears in the terminal only when a real AI call is made (not when saved hints are reused).
    logger.info("Calling the AI for column hints (%d columns)", len(payload))

    try:
        answer = ask_llm_json(
            _SYSTEM_PROMPT,
            _INSTRUCTIONS + json.dumps(payload, ensure_ascii=False),
            temperature=0.0,
            purpose="column_semantics",
        )
    except LLMError as exc:
        logger.warning("AI column hints unavailable: %s", exc)
        return None
    except Exception:
        logger.exception("AI column hints failed")
        return None

    hints = _clean_hints(answer, {info["name"] for info in profile["columns"]})
    logger.info("AI column hints received for %d columns", len(hints or {}))
    return hints