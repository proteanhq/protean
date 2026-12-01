"""Audit every event on the Task stream with a `$any` handler.

Usage:
    task = Task(task_id="TASK-001", title="Write docs", assignee="alice")
    task.create()
    domain.repository_for(Task).add(task)
    # TaskAuditor processes TaskCreated via $any handler
"""

from protean import Domain, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import Identifier, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"


@domain.event(part_of="Task")
class TaskCreated:
    """Raised when a task is created."""

    task_id: Identifier(required=True)
    title: String(required=True)
    assignee: String(required=True)


@domain.event(part_of="Task")
class TaskCompleted:
    """Raised when a task is completed."""

    task_id: Identifier(required=True)


@domain.aggregate
class Task:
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


@domain.aggregate
class AuditLog:
    """One entry per audited event, keyed by the event's id."""

    entry_id: Identifier(identifier=True)
    event_type: String(required=True)
    details: Text(required=True)


@domain.event_handler(part_of=AuditLog, stream_category=Task.meta_.stream_category)
class TaskAuditor:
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


if __name__ == "__main__":
    domain.init(traverse=False)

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
