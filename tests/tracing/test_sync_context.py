from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.fields import Identifier, String
from protean.utils.eventing import Message
from protean.utils.globals import current_domain, g
from protean.utils.mixins import handle

_captured_context: dict = {}


def _reset_captured():
    _captured_context.clear()


class TaskCreated(BaseEvent):
    task_id = Identifier(required=True)
    title = String(required=True)


class TaskCompleted(BaseEvent):
    task_id = Identifier(required=True)


class CreateTask(BaseCommand):
    task_id = Identifier(identifier=True)
    title = String(required=True)


class CompleteTask(BaseCommand):
    task_id = Identifier(identifier=True)


class Task(BaseAggregate):
    task_id = Identifier(identifier=True)
    title = String(required=True)
    status = String(default="PENDING")

    @classmethod
    def create(cls, task_id: str, title: str) -> "Task":
        task = cls._create_new(task_id=task_id)
        task.raise_(TaskCreated(task_id=task_id, title=title))
        return task

    def complete(self) -> None:
        self.raise_(TaskCompleted(task_id=self.task_id))

    @apply
    def on_created(self, event: TaskCreated) -> None:
        self.task_id = event.task_id
        self.title = event.title
        self.status = "CREATED"

    @apply
    def on_completed(self, event: TaskCompleted) -> None:
        self.status = "COMPLETED"


class ContextCapturingHandler(BaseCommandHandler):
    """Records ``g.message_in_context`` while it handles a task command."""

    @handle(CreateTask)
    def handle_create(self, command: CreateTask) -> str:
        if hasattr(g, "message_in_context"):
            msg = g.message_in_context
            _captured_context["during_handler"] = {
                "has_context": True,
                "message_type": msg.metadata.headers.type,
                "correlation_id": msg.metadata.domain.correlation_id,
                "causation_id": msg.metadata.domain.causation_id,
                "headers_id": msg.metadata.headers.id,
            }
        else:
            _captured_context["during_handler"] = {"has_context": False}

        task = Task.create(task_id=command.task_id, title=command.title)
        current_domain.repository_for(Task).add(task)
        return task.task_id

    @handle(CompleteTask)
    def handle_complete(self, command: CompleteTask) -> None:
        if hasattr(g, "message_in_context"):
            msg = g.message_in_context
            _captured_context["during_second_handler"] = {
                "has_context": True,
                "correlation_id": msg.metadata.domain.correlation_id,
            }
        else:
            _captured_context["during_second_handler"] = {"has_context": False}

        repo = current_domain.repository_for(Task)
        task = repo.get(command.task_id)
        task.complete()
        repo.add(task)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Task, event_sourced=True)
    test_domain.register(TaskCreated, part_of=Task)
    test_domain.register(TaskCompleted, part_of=Task)
    test_domain.register(CreateTask, part_of=Task)
    test_domain.register(CompleteTask, part_of=Task)
    test_domain.register(ContextCapturingHandler, part_of=Task)
    test_domain.init(traverse=False)


@pytest.fixture(autouse=True)
def reset_context():
    _reset_captured()
    yield
    _reset_captured()


@pytest.fixture
def task_id() -> str:
    return str(uuid4())


def _read_events(test_domain, task_id: str) -> list[Message]:
    stream = f"{Task.meta_.stream_category}-{task_id}"
    return test_domain.event_store.read(stream)


def _read_commands(test_domain, task_id: str) -> list[Message]:
    stream = f"{Task.meta_.stream_category}:command-{task_id}"
    return test_domain.event_store.read(stream)


class TestMessageInContextLifecycle:
    @pytest.mark.eventstore
    def test_message_in_context_is_set_during_handler(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="Test task"),
            asynchronous=False,
        )

        assert _captured_context["during_handler"]["has_context"] is True

    @pytest.mark.eventstore
    def test_message_in_context_has_correct_type(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="Test task"),
            asynchronous=False,
        )

        ctx = _captured_context["during_handler"]
        assert ctx["message_type"] == CreateTask.__type__

    @pytest.mark.eventstore
    def test_message_in_context_cleaned_up_after_processing(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="Test task"),
            asynchronous=False,
        )

        assert not hasattr(g, "message_in_context")

    @pytest.mark.eventstore
    def test_message_in_context_contains_correlation_id(self, test_domain, task_id):
        external_id = "ctx-corr-123"

        test_domain.process(
            CreateTask(task_id=task_id, title="Test task"),
            asynchronous=False,
            correlation_id=external_id,
        )

        ctx = _captured_context["during_handler"]
        assert ctx["correlation_id"] == external_id

    @pytest.mark.eventstore
    def test_message_in_context_root_command_no_causation(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="Test task"),
            asynchronous=False,
        )

        ctx = _captured_context["during_handler"]
        assert ctx["causation_id"] is None


class TestSyncPipelinePropagation:
    @pytest.mark.eventstore
    def test_correlation_flows_from_process_to_handler_to_event(
        self, test_domain, task_id
    ):
        external_id = "e2e-corr-abc"

        test_domain.process(
            CreateTask(task_id=task_id, title="End-to-end test"),
            asynchronous=False,
            correlation_id=external_id,
        )

        assert _captured_context["during_handler"]["correlation_id"] == external_id

        cmd_msgs = _read_commands(test_domain, task_id)
        assert cmd_msgs[0].metadata.domain.correlation_id == external_id

        event_msgs = _read_events(test_domain, task_id)
        assert len(event_msgs) >= 1
        assert event_msgs[0].metadata.domain.correlation_id == external_id

    @pytest.mark.eventstore
    def test_causation_flows_from_command_to_event(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="Causation test"),
            asynchronous=False,
        )

        cmd_msgs = _read_commands(test_domain, task_id)
        command_id = cmd_msgs[0].metadata.headers.id

        assert _captured_context["during_handler"]["headers_id"] == command_id

        event_msgs = _read_events(test_domain, task_id)
        assert event_msgs[0].metadata.domain.causation_id == command_id

    @pytest.mark.eventstore
    def test_auto_generated_correlation_id_flows_through_entire_pipeline(
        self, test_domain, task_id
    ):
        test_domain.process(
            CreateTask(task_id=task_id, title="Auto-corr test"),
            asynchronous=False,
        )

        handler_corr = _captured_context["during_handler"]["correlation_id"]
        assert handler_corr is not None

        cmd_msgs = _read_commands(test_domain, task_id)
        assert cmd_msgs[0].metadata.domain.correlation_id == handler_corr

        event_msgs = _read_events(test_domain, task_id)
        assert event_msgs[0].metadata.domain.correlation_id == handler_corr

    @pytest.mark.eventstore
    def test_sequential_process_calls_have_independent_contexts(
        self, test_domain, task_id
    ):
        test_domain.process(
            CreateTask(task_id=task_id, title="First call"),
            asynchronous=False,
        )
        first_corr = _captured_context["during_handler"]["correlation_id"]

        test_domain.process(
            CompleteTask(task_id=task_id),
            asynchronous=False,
        )
        second_corr = _captured_context["during_second_handler"]["correlation_id"]

        # Each call is a separate root, so each gets its own correlation ID.
        assert first_corr is not None
        assert second_corr is not None
        assert first_corr != second_corr

    @pytest.mark.eventstore
    def test_context_cleanup_between_process_calls(self, test_domain, task_id):
        test_domain.process(
            CreateTask(task_id=task_id, title="First"),
            asynchronous=False,
        )

        assert not hasattr(g, "message_in_context")

        test_domain.process(
            CompleteTask(task_id=task_id),
            asynchronous=False,
        )

        assert not hasattr(g, "message_in_context")
