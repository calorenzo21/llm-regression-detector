"""How the HTML and Markdown reports show a figure: each Footprint figure in its unit, and a mean on the Judge's scale."""

from collections.abc import Callable


def _milliseconds(value: float) -> str:
    return f"{value:,.0f} ms"


def _tokens(value: float) -> str:
    return f"{value:,.0f}"


def _usd(value: float) -> str:
    return f"${value:.4f}"


# Each Footprint figure, by its field: its label, and how to show a value of it
FIGURES: tuple[tuple[str, str, Callable[[float], str]], ...] = (
    ("latency_p50_ms", "Latency p50", _milliseconds),
    ("latency_p95_ms", "Latency p95", _milliseconds),
    ("total_tokens", "Tokens", _tokens),
    ("estimated_cost_usd", "Estimated cost", _usd),
)


def figure(value: float | None, unit: Callable[[float], str], signed: bool = False) -> str:
    """A Footprint figure in its unit, or "unavailable"; `signed` shows a delta's sign, + for none."""
    if value is None:
        return "unavailable"
    sign = "-" if value < 0 else "+" if signed else ""
    return sign + unit(abs(value))


def mean(value: float | None) -> str:
    """A Judge mean, or "unavailable" for a Run the Judge scored no case of."""
    return f"{value:.2f}" if value is not None else "unavailable"
