import json


def parse_object(value, name="参数"):
    if value is None or isinstance(value, str) and not value.strip():
        return {}
    if isinstance(value, dict):
        return dict(value)
    try:
        result = json.loads(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{name} must be a JSON object: {exc}") from None
    if not isinstance(result, dict):
        raise ValueError(f"{name} must be a JSON object")
    return result
