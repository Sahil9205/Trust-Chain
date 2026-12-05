import hashlib
import json
import math
from enum import StrEnum

import pytest
from pydantic import BaseModel

from app.models.canonical import canonical_hash, canonical_json, exact_json, sha256_hex


class _Colour(StrEnum):
    RED = "red"


class _Point(BaseModel):
    y: float
    x: int
    colour: _Colour


def test_canonical_json_stable() -> None:
    # Key order does not change the text, and there is no whitespace to vary.
    first = canonical_json({"b": 1, "a": {"d": [1, 2], "c": None}})
    second = canonical_json({"a": {"c": None, "d": [1, 2]}, "b": 1})

    assert first == second == '{"a":{"c":null,"d":[1,2]},"b":1}'


def test_floats_are_written_with_six_decimals() -> None:
    # 0.1 + 0.2 is 0.30000000000000004 in floating point. Six decimals hide that noise,
    # so the same decision hashes the same on another machine.
    assert canonical_json(0.1 + 0.2) == canonical_json(0.3) == "0.300000"
    assert canonical_json(80500.0) == "80500.000000"
    assert canonical_json(1e-9) == "0.000000"


@pytest.mark.parametrize("value", [-0.0, -1e-9])
def test_negative_zero_is_written_as_zero(value: float) -> None:
    assert canonical_json(value) == "0.000000"


def test_whole_numbers_and_booleans_keep_their_type() -> None:
    # True is an int in Python; written as 1 it would collide with a real 1.
    assert canonical_json([True, False, 1, 0, 36]) == "[true,false,1,0,36]"


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_numbers_are_rejected(value: float) -> None:
    with pytest.raises(ValueError, match="canonical JSON"):
        canonical_json({"p": value})


def test_text_is_kept_as_utf8_and_escaped() -> None:
    assert canonical_json({"note": 'salary ₹80,000 "net"'}) == '{"note":"salary ₹80,000 \\"net\\""}'


def test_models_tuples_and_enums_are_accepted() -> None:
    point = _Point(y=1.5, x=2, colour=_Colour.RED)

    assert canonical_json(point) == '{"colour":"red","x":2,"y":1.500000}'
    assert canonical_json((point, _Colour.RED)) == '[{"colour":"red","x":2,"y":1.500000},"red"]'


@pytest.mark.parametrize("value", [{1: "a"}, {"when": object()}, {"items": {1, 2}}])
def test_data_that_json_cannot_represent_is_rejected(value: object) -> None:
    with pytest.raises(TypeError):
        canonical_json(value)


def test_exact_json_keeps_every_digit_of_a_float() -> None:
    # The audit chain hashes this form. With the six-decimal form, changing a stored
    # number in its seventh decimal would go unnoticed.
    assert exact_json({"p": 0.1 + 0.2}) == '{"p":0.30000000000000004}'
    assert exact_json(0.9494951) != exact_json(0.9494954)
    assert canonical_json(0.9494951) == canonical_json(0.9494954)


def test_exact_json_is_sorted_compact_and_utf8() -> None:
    text = exact_json({"b": [1, 2.5, True, None], "a": {"note": "₹80,000", "n": 36}})

    assert text == '{"a":{"n":36,"note":"₹80,000"},"b":[1,2.5,true,null]}'


def test_exact_json_reads_back_to_the_same_text() -> None:
    # The store writes this text, reads it back and hashes it again when verifying.
    point = _Point(y=1 / 3, x=2, colour=_Colour.RED)
    text = exact_json({"point": point.model_dump(mode="json"), "values": [1e-7, 1e22, -0.0]})

    assert exact_json(json.loads(text)) == text
    assert exact_json(point) == exact_json(point.model_dump(mode="json"))


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_exact_json_rejects_non_finite_numbers(value: float) -> None:
    with pytest.raises(ValueError):
        exact_json({"p": value})


def test_hash_is_sha256_of_the_canonical_text() -> None:
    # Worked out independently of the module: the text is fixed above, the hash is hashlib's.
    expected = hashlib.sha256(b'{"a":1,"b":0.500000}').hexdigest()

    assert canonical_hash({"b": 0.5, "a": 1}) == expected
    assert sha256_hex("₹") == hashlib.sha256("₹".encode()).hexdigest()
