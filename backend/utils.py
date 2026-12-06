import math
from datetime import date, datetime, timedelta
from decimal import Decimal


def to_json_safe(value):
    """Convert a value into something the JSON encoder accepts."""
    if value is None:
        return None
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return round(value, 6)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    return value