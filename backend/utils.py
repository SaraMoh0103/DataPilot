import math
from datetime import date, datetime, timedelta
from decimal import Decimal

import numpy as np


def to_json_safe(value):
    """Convert a single value into something the JSON encoder accepts."""
    if value is None:
        return None
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 6)
    if isinstance(value, (datetime, date)):
        text = value.isoformat()
        return None if text == "NaT" else text
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    return value


def deep_json_safe(obj):
    """Apply to_json_safe to every value inside nested dicts and lists."""
    if isinstance(obj, dict):
        return {str(key): deep_json_safe(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [deep_json_safe(value) for value in obj]
    return to_json_safe(obj)