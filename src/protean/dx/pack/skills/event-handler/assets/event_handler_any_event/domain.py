"""Audit every event on the Task stream with a `$any` handler.

Usage:
    task = Task(task_id="TASK-001", title="Write docs", assignee="alice")
    task.create()
    domain.repository_for(Task).add(task)
    # TaskAuditor processes TaskCreated via $any handler
"""

from protean import Aggregate, Domain, Event, EventHandler, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"


class TaskCreated(Event, part_of="Task"):
    """Raised when a task is created."""

    task_id: Identifier(required=True)
    title: String(required=True)
    assignee: String(required=True)


class TaskCompleted(Event, part_of="Task"):
    """Raised when a task is completed."""

    task_id: Identifier(required=True)


class Task(Aggregate):
    """A piece of work assigned to one person."""

    task_id: Identifier(identifier=True)
    title: String(required=True)
    assignee: String(required=True)
    status: String(default="pending")

    def create(self):
        self.status = "open"
        self.raise_(
            TaskCreated(
                task_id=self.task_id,
                title=self.title,
                assignee=self.assignee,
            )
        )

    def complete(self):
        if self.status != "open":
            raise ValueError(f"Cannot complete task in '{self.status}' status")
        self.status = "completed"
        self.raise_(TaskCompleted(task_id=self.task_id))


class AuditLog(Aggregate):
    """The audit entry for one event."""

    entry_id: Identifier(identifier=True, max_length=255)
    event_type: String(required=True)
    details: Text(required=True)


class TaskAuditor(
    EventHandler,
    part_of=AuditLog,
    stream_category=Task.meta_.stream_category,
):
    """Records each event on the Task stream in the audit log."""

    @handle("$any")
    def on_any_task_event(self, event):
        repository = domain.repository_for(AuditLog)
        entry_id = event._metadata.headers.id
        try:
            repository.get(entry_id)
        except ObjectNotFoundError:
            repository.add(
                AuditLog(
                    entry_id=entry_id,
                    event_type=event.__class__.__name__,
                    details=(
                        f"Event received: {event.__class__.__name__}"
                        f" - {event.to_dict()}"
                    ),
                )
            )
        else:
            return  # Already recorded. A second add would log the event twice.


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        task = Task(
            task_id="TASK-001",
            title="Write documentation",
            assignee="alice",
        )
        task.create()
        domain.repository_for(Task).add(task)
        print("Task created - audit log entry created")

        task.complete()
        domain.repository_for(Task).add(task)
        print("Task completed - audit log entry created")
