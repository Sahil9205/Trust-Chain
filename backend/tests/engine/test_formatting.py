import pytest

from app.engine.formatting import format_number


@pytest.mark.parametrize(
    ("value", "decimals", "text"),
    [
        (80_500.0, 2, "80,500"),
        (6_835.527, 2, "6,835.53"),
        (0.45, 2, "0.45"),
        (0.4514, 3, "0.451"),
        (1_234_567.5, 2, "1,234,567.5"),
        # Only zeros after the decimal point are trimmed, never those of a whole number.
        (1_000.0, 2, "1,000"),
        (650.0, 2, "650"),
        (100.0, 0, "100"),
        (-1_500.0, 2, "-1,500"),
        # A tiny negative that rounds to zero must not print as "-0".
        (-0.001, 2, "0"),
        (0.0, 2, "0"),
    ],
)
def test_format_number(value: float, decimals: int, text: str) -> None:
    assert format_number(value, decimals) == text
