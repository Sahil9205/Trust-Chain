"""Number formatting for the text the engine writes (graph labels, decision reasons).

One fixed format, independent of locale, so the same decision always produces the same
text and therefore the same decision hash.
"""


def format_number(value: float, decimals: int = 2) -> str:
    """`value` with thousands separators and at most `decimals` decimals, trailing zeros
    removed: 80500.0 -> "80,500", 0.4500 -> "0.45", 650.0 -> "650"."""
    text = f"{value:,.{decimals}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    # A small negative number that rounds to zero would otherwise print as "-0".
    return "0" if text == "-0" else text
