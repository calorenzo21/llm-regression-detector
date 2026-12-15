"""A Run's Footprint: its latency p50 and p95, its tokens and its Estimated cost, derived from its calls."""

import pytest

from regression_detector.domain.models import CallStats, Category, Footprint, Price

B, T = Category.BILLING, Category.TECHNICAL
PRICE = Price(input_usd_per_mtok=1, output_usd_per_mtok=5)


@pytest.fixture
def record(record_factory):
    def make(calls: list[CallStats], price: Price | None = PRICE):
        """A record of one case per call, each predicted right, of a Variant at `price`."""
        return record_factory({f"c{index}": (B, B) for index in range(len(calls))}, calls=calls, price=price)

    return make


def _call(latency_ms: float = 100, input_tokens: int | None = 10, output_tokens: int | None = 1) -> CallStats:
    return CallStats(latency_ms=latency_ms, input_tokens=input_tokens, output_tokens=output_tokens)


def test_latency_p50_and_p95_interpolate_between_the_calls(record):
    footprint = record([_call(latency_ms=ms) for ms in (400, 100, 300, 200)]).footprint

    assert footprint.latency_p50_ms == pytest.approx(250)
    assert footprint.latency_p95_ms == pytest.approx(385)


def test_one_call_is_both_its_p50_and_its_p95(record):
    footprint = record([_call(latency_ms=180)]).footprint

    assert (footprint.latency_p50_ms, footprint.latency_p95_ms) == (180, 180)


def test_the_tokens_add_up_every_calls_input_and_output(record):
    footprint = record([_call(input_tokens=100, output_tokens=20), _call(input_tokens=200, output_tokens=10)]).footprint

    assert footprint.total_tokens == 330


def test_the_estimated_cost_prices_input_and_output_tokens_per_million(record):
    # 400,000 input tokens at $1 per million and 20,000 output tokens at $5 per million
    calls = [_call(input_tokens=300_000, output_tokens=15_000), _call(input_tokens=100_000, output_tokens=5_000)]

    assert record(calls).footprint.estimated_cost_usd == pytest.approx(0.5)


def test_without_a_price_the_estimated_cost_is_unavailable_but_the_tokens_are_not(record):
    footprint = record([_call()], price=None).footprint

    assert footprint.estimated_cost_usd is None
    assert footprint.total_tokens == 11


def test_a_call_that_reported_no_tokens_leaves_the_tokens_and_the_cost_unavailable(record):
    footprint = record([_call(), _call(output_tokens=None)]).footprint

    assert (footprint.total_tokens, footprint.estimated_cost_usd) == (None, None)
    assert footprint.latency_p50_ms == 100


def test_calls_that_measured_nothing_leave_the_whole_footprint_unavailable(record_factory):
    footprint = record_factory({"c1": (B, B)}, price=PRICE).footprint

    assert footprint == Footprint(latency_p50_ms=None, latency_p95_ms=None, total_tokens=None, estimated_cost_usd=None)


def test_every_repeat_of_a_case_is_a_call(record_factory):
    # One case repeated three times, each call 10 input and 1 output tokens: 30 and 3 in all
    footprint = record_factory({"c1": (B, (B, T, B))}, calls=[_call(input_tokens=10, output_tokens=1)], price=PRICE).footprint

    assert footprint.total_tokens == 33
    assert footprint.estimated_cost_usd == pytest.approx(0.000045)
