import pytest
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from protean.utils.telemetry import get_tracer_provider, shutdown_telemetry
from tests.docs.support import load_example

pytestmark = pytest.mark.no_test_domain


@pytest.fixture
def cache_example():
    example = load_example("community/contributing/telemetry/001/domain.py")
    example.domain.init()
    # The first read of domain.tracer builds the provider.
    example.domain.tracer
    exporter = InMemorySpanExporter()
    get_tracer_provider(example.domain).add_span_processor(
        SimpleSpanProcessor(exporter)
    )
    yield example, exporter
    shutdown_telemetry(example.domain)


def spans_named(exporter, name):
    return [span for span in exporter.get_finished_spans() if span.name == name]


def test_span_pattern_records_the_attribute_and_leaves_status_unset(cache_example):
    example, exporter = cache_example

    assert example.cache_get("sku-1") == "Blue mug"

    [span] = spans_named(exporter, "protean.cache.get")
    assert span.attributes["protean.cache.key"] == "sku-1"
    assert span.status.status_code == StatusCode.UNSET
    assert span.events == ()


def test_span_pattern_sets_up_the_exporter_on_the_first_call():
    example = load_example("community/contributing/telemetry/001/domain.py")
    try:
        example.cache_get("sku-1")

        assert get_tracer_provider(example.domain) is not None
    finally:
        shutdown_telemetry(example.domain)


def test_span_pattern_marks_the_span_as_an_error_through_set_span_error(
    cache_example,
):
    example, exporter = cache_example

    with pytest.raises(KeyError):
        example.cache_get("sku-404")

    [span] = spans_named(exporter, "protean.cache.get")
    assert span.status.status_code == StatusCode.ERROR
    assert "sku-404" in span.status.description
    exception_events = [event for event in span.events if event.name == "exception"]
    assert len(exception_events) == 1
    assert exception_events[0].attributes["exception.type"] == "KeyError"
