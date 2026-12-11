from protean import Domain
from protean.ir.builder import IRBuilder
from tests.ir.diagnostics._helpers import (
    _findings,
)


class TestSubscriberNoStreams:
    def test_streamless_subscriber_flagged(self):
        domain = Domain(name="NoStreamSub", root_path=".")

        @domain.subscriber(broker="default", stream="payments")
        class PaymentSubscriber:
            def __call__(self, payload):
                pass

        domain.init(traverse=False)

        # The subscriber factory requires a stream, so registration cannot
        # produce a subscriber without one. Materialized IR, loaded or
        # hand-edited, can still hold one, so the test sets the stream to None
        # after init.
        PaymentSubscriber.meta_.stream = None
        ir = IRBuilder(domain).build()

        findings = _findings(ir, "SUBSCRIBER_NO_STREAMS")
        assert len(findings) > 0
        finding = findings[0]
        assert "PaymentSubscriber" in finding["element"]
        assert finding["level"] == "info"

    def test_subscriber_with_stream_not_flagged(self):
        """The rule reads ``stream``, so a rule that read ``stream_category`` would fail this test."""
        domain = Domain(name="StreamSub", root_path=".")

        @domain.subscriber(broker="default", stream="payment_gateway")
        class PaymentSubscriber:
            def __call__(self, payload):
                pass

        domain.init(traverse=False)
        ir = IRBuilder(domain).build()

        assert _findings(ir, "SUBSCRIBER_NO_STREAMS") == []
