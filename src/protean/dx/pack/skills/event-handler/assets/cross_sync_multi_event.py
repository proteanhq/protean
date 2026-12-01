"""Turn several Task events into different TeamMember commands from one event handler.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        domain.repository_for(TeamMember).add(
            TeamMember(member_id="M-1", name="Alice")
        )
        task = Task(title="Write docs")
        domain.repository_for(Task).add(task)
        domain.process(AssignTask(task_id=task.id, assignee_id="M-1"))
        # Alice's assigned_count is now 1.
"""

from protean import Domain, current_domain, handle
from protean.fields import Identifier, Integer, List, String

domain = Domain(__name__)

# Both run in-process, as in a test. Each Task event reaches the event handler when the
# task's unit of work commits. Each command reaches its handler as soon as it is issued.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


@domain.event(part_of="Task")
class TaskAssigned:
    """Raised when a task is assigned to a team member."""

    task_id: Identifier(required=True)
    assignee_id: Identifier(required=True)


@domain.event(part_of="Task")
class TaskCompleted:
    """Raised when a task is completed."""

    task_id: Identifier(required=True)
    assignee_id: Identifier(required=True)


@domain.event(part_of="Task")
class TaskUnassigned:
    """Raised when a task is unassigned from a team member."""

    task_id: Identifier(required=True)
    assignee_id: Identifier(required=True)


@domain.command(part_of="Task")
class AssignTask:
    """A request to assign a task to a team member."""

    task_id: Identifier(required=True)
    assignee_id: Identifier(required=True)


@domain.command(part_of="Task")
class CompleteTask:
    """A request to mark a task as completed."""

    task_id: Identifier(required=True)


@domain.command(part_of="Task")
class UnassignTask:
    """A request to take a task away from its assignee."""

    task_id: Identifier(required=True)


@domain.command(part_of="TeamMember")
class RecordAssignment:
    """A request to add one task to a member's open workload."""

    member_id: Identifier(required=True)
    change_id: Identifier(required=True)


@domain.command(part_of="TeamMember")
class RecordCompletion:
    """A request to move one task from a member's open workload to completed."""

    member_id: Identifier(required=True)
    change_id: Identifier(required=True)


@domain.command(part_of="TeamMember")
class RecordUnassignment:
    """A request to remove one task from a member's open workload."""

    member_id: Identifier(required=True)
    change_id: Identifier(required=True)


@domain.aggregate
class Task:
    """A piece of work whose assignment changes a team member's workload."""

    title: String(required=True, max_length=200)
    assignee_id: Identifier()
    status: String(default="open")

    def assign_to(self, assignee_id):
        self.assignee_id = assignee_id
        self.status = "assigned"
        self.raise_(TaskAssigned(task_id=self.id, assignee_id=assignee_id))

    def complete(self):
        self.status = "completed"
        self.raise_(TaskCompleted(task_id=self.id, assignee_id=self.assignee_id))

    def unassign(self):
        previous_assignee = self.assignee_id
        self.assignee_id = None
        self.status = "open"
        self.raise_(TaskUnassigned(task_id=self.id, assignee_id=previous_assignee))


@domain.aggregate
class TeamMember:
    """A team member's task counts, with the ids of the Task events already applied."""

    member_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    assigned_count: Integer(default=0)
    completed_count: Integer(default=0)
    applied_change_ids: List(content_type=String)

    def record_assignment(self, change_id):
        self.assigned_count += 1
        self._mark_applied(change_id)

    def record_completion(self, change_id):
        self.assigned_count -= 1
        self.completed_count += 1
        self._mark_applied(change_id)

    def record_unassignment(self, change_id):
        self.assigned_count -= 1
        self._mark_applied(change_id)

    def _mark_applied(self, change_id):
        self.applied_change_ids = [*self.applied_change_ids, change_id]


@domain.command_handler(part_of=Task)
class TaskCommandHandler:
    """Handles the commands that change a Task."""

    @handle(AssignTask)
    def assign_task(self, command: AssignTask):
        repo = current_domain.repository_for(Task)
        task = repo.get(command.task_id)
        task.assign_to(command.assignee_id)
        repo.add(task)

    @handle(CompleteTask)
    def complete_task(self, command: CompleteTask):
        repo = current_domain.repository_for(Task)
        task = repo.get(command.task_id)
        task.complete()
        repo.add(task)

    @handle(UnassignTask)
    def unassign_task(self, command: UnassignTask):
        repo = current_domain.repository_for(Task)
        task = repo.get(command.task_id)
        task.unassign()
        repo.add(task)


@domain.command_handler(part_of=TeamMember)
class TeamMemberCommandHandler:
    """Handles the commands that change a TeamMember."""

    @handle(RecordAssignment)
    def record_assignment(self, command: RecordAssignment):
        repo = current_domain.repository_for(TeamMember)
        member = repo.get(command.member_id)
        if command.change_id in member.applied_change_ids:
            return
        member.record_assignment(command.change_id)
        repo.add(member)

    @handle(RecordCompletion)
    def record_completion(self, command: RecordCompletion):
        repo = current_domain.repository_for(TeamMember)
        member = repo.get(command.member_id)
        if command.change_id in member.applied_change_ids:
            return
        member.record_completion(command.change_id)
        repo.add(member)

    @handle(RecordUnassignment)
    def record_unassignment(self, command: RecordUnassignment):
        repo = current_domain.repository_for(TeamMember)
        member = repo.get(command.member_id)
        if command.change_id in member.applied_change_ids:
            return
        member.record_unassignment(command.change_id)
        repo.add(member)


@domain.event_handler(part_of=Task)
class WorkloadSyncHandler:
    """Turns Task lifecycle events into TeamMember workload commands."""

    @handle(TaskAssigned)
    def on_task_assigned(self, event: TaskAssigned):
        current_domain.process(
            RecordAssignment(
                member_id=event.assignee_id,
                change_id=event._metadata.headers.id,
            )
        )

    @handle(TaskCompleted)
    def on_task_completed(self, event: TaskCompleted):
        current_domain.process(
            RecordCompletion(
                member_id=event.assignee_id,
                change_id=event._metadata.headers.id,
            )
        )

    @handle(TaskUnassigned)
    def on_task_unassigned(self, event: TaskUnassigned):
        current_domain.process(
            RecordUnassignment(
                member_id=event.assignee_id,
                change_id=event._metadata.headers.id,
            )
        )
