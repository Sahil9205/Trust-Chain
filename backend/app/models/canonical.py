"""Stable ways to turn data into text, so that equal data always has an equal hash.

Both forms sort object keys, use no whitespace, write UTF-8 and reject NaN and infinity
(JSON cannot write them). They differ in how they write floats, because they answer
different questions:

- `canonical_json` rounds floats to six decimals. It is for results that are computed
  again and compared (the decision hash): the last bits of a floating-point result may
  differ between machines or library versions, and must not change the hash.
- `exact_json` keeps every float exactly. It is for data that is stored and read back
  (the audit chain): nothing is recomputed there, and changing even the last digit of a
  stored number must change the hash.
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


def exact_json(value: Any) -> str:
    """JSON text of `value` with every float kept exactly (shortest text that reads back
    as the same number).

    Accepts a Pydantic model or JSON data as `model_dump(mode="json")` produces it: dict
    with string keys, list, str, int, float, bool, None. Reading the text back with
    `json.loads` and writing it again gives the same text.
    """
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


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
