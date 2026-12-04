"""One stable way to turn data into text, so that equal data always has an equal hash.

Used for the decision hash (engine) and, from Phase 3, for the audit chain. The rules:

- object keys sorted, no whitespace, UTF-8 text;
- floats written with exactly six decimals, so the last bits of a floating-point result
  (which may differ between machines or library versions) cannot change a hash;
- NaN and infinity are rejected, because JSON has no way to write them.
"""

import hashlib
import json
import math
from enum import Enum
from typing import Any

from pydantic import BaseModel

FLOAT_DECIMALS = 6


def canonical_json(value: Any) -> str:
    """Canonical JSON text of `value`.

    Accepts Pydantic models and plain JSON data: dict with string keys, list, tuple, str,
    int, float, bool, None and enum members. Anything else is a `TypeError`.
    """
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return _encode(value)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def canonical_hash(value: Any) -> str:
    """SHA-256 of the canonical JSON of `value`."""
    return sha256_hex(canonical_json(value))


def _encode(value: Any) -> str:
    if value is None:
        return "null"
    # bool before int: True is an int in Python, but must be written as "true".
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(str(value), ensure_ascii=False)
    if isinstance(value, Enum):
        return _encode(value.value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return _encode_float(value)
    if isinstance(value, list | tuple):
        return "[" + ",".join(_encode(item) for item in value) + "]"
    if isinstance(value, dict):
        return _encode_object(value)
    if isinstance(value, BaseModel):
        return _encode(value.model_dump(mode="json"))
    raise TypeError(f"cannot write {type(value).__name__} as canonical JSON")


def _encode_float(value: float) -> str:
    if not math.isfinite(value):
        raise ValueError(f"cannot write {value!r} as canonical JSON")
    text = f"{value:.{FLOAT_DECIMALS}f}"
    # -0.0, and tiny negatives that round to it, must not differ from 0.0.
    return text[1:] if text.startswith("-") and float(text) == 0 else text


def _encode_object(value: dict[Any, Any]) -> str:
    items: dict[str, Any] = {}
    for key, item in value.items():
        if not isinstance(key, str):
            raise TypeError(f"object keys must be strings, got {type(key).__name__}")
        items[str(key)] = item
    body = ",".join(
        f"{json.dumps(key, ensure_ascii=False)}:{_encode(items[key])}" for key in sorted(items)
    )
    return "{" + body + "}"
