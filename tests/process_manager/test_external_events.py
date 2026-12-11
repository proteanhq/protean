from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.process_manager import BaseProcessManager
from protean.fields import Float, Identifier, String
from protean.utils.mixins import handle


class Enrollment(BaseAggregate):
    student_id: Identifier()
    course_id: Identifier()
    status: String(default="pending")


class EnrollmentRequested(BaseEvent):
    enrollment_id: Identifier()
    student_id: Identifier()
    course_id: Identifier()


class PaymentReceived(BaseEvent):
    """A payment for an enrollment that the external billing domain received."""

    enrollment_id: Identifier()
    amount: Float()


class EnrollmentPM(BaseProcessManager):
    enrollment_id: Identifier()
    status: String(default="new")

    @handle(EnrollmentRequested, start=True, correlate="enrollment_id")
    def on_enrollment_requested(self, event: EnrollmentRequested) -> None:
        self.enrollment_id = event.enrollment_id
        self.status = "awaiting_payment"

    @handle(PaymentReceived, correlate="enrollment_id", end=True)
    def on_payment_received(self, event: PaymentReceived) -> None:
        self.status = "confirmed"


# ``register_external_event()`` sets ``__type__`` on the event class. Without it,
# ``_setup_process_managers`` raised AttributeError when it resolved handler
# event types.
class TestExternalEventTypeAssignment:
    def test_external_event_has_type_after_registration(self, test_domain):
        test_domain.register_external_event(
            PaymentReceived, "Billing.PaymentReceived.v1"
        )

        assert hasattr(PaymentReceived, "__type__")
        assert PaymentReceived.__type__ == "Billing.PaymentReceived.v1"

    def test_external_event_in_events_and_commands(self, test_domain):
        test_domain.register_external_event(
            PaymentReceived, "Billing.PaymentReceived.v1"
        )

        assert "Billing.PaymentReceived.v1" in test_domain._events_and_commands
        assert (
            test_domain._events_and_commands["Billing.PaymentReceived.v1"]
            is PaymentReceived
        )


class TestPMWithExternalEvents:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Enrollment)
        test_domain.register(EnrollmentRequested, part_of=Enrollment)
        test_domain.register_external_event(
            PaymentReceived, "Billing.PaymentReceived.v1"
        )
        test_domain.register(
            EnrollmentPM,
            stream_categories=["test::enrollment", "test::billing"],
        )
        test_domain.init(traverse=False)

    def test_setup_succeeds_with_external_event(self):
        """The autouse fixture runs ``_setup_process_managers``, which raises no AttributeError."""
        assert EnrollmentPM._handlers is not None
        assert len(EnrollmentPM._handlers) == 2

    def test_external_event_type_in_handlers_map(self):
        assert "Billing.PaymentReceived.v1" in EnrollmentPM._handlers

    def test_full_lifecycle_with_external_event(self, test_domain):
        enrollment_id = str(uuid4())

        EnrollmentPM._handle(
            EnrollmentRequested(
                enrollment_id=enrollment_id,
                student_id="STU-1",
                course_id="COURSE-101",
            )
        )

        stream_name = f"{EnrollmentPM.meta_.stream_category}-{enrollment_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 1

        transition = messages[0].to_domain_object()
        assert transition.state["status"] == "awaiting_payment"

        EnrollmentPM._handle(
            PaymentReceived(enrollment_id=enrollment_id, amount=299.99)
        )

        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2

        final = messages[-1].to_domain_object()
        assert final.state["status"] == "confirmed"
        assert final.is_complete is True

    def test_completed_pm_skips_external_events(self, test_domain):
        enrollment_id = str(uuid4())

        EnrollmentPM._handle(
            EnrollmentRequested(
                enrollment_id=enrollment_id,
                student_id="STU-2",
                course_id="COURSE-202",
            )
        )
        EnrollmentPM._handle(
            PaymentReceived(enrollment_id=enrollment_id, amount=199.99)
        )

        # The PM is complete, so it skips this event.
        EnrollmentPM._handle(PaymentReceived(enrollment_id=enrollment_id, amount=50.0))

        stream_name = f"{EnrollmentPM.meta_.stream_category}-{enrollment_id}"
        messages = test_domain.event_store.read(stream_name)
        assert len(messages) == 2
