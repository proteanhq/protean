"""Guard TaskBoard commands in the command handler (layer 4).

Usage:
    domain.process(
        CreateTask(
            board_id="TB-001",
            task_title="Build feature",
            requested_by_role="manager",
        ),
        asynchronous=False,
    )
"""

from protean import Domain, handle
from protean.exceptions import ValidationError
from protean.fields import Auto, HasMany, Identifier, String

domain = Domain()


@domain.aggregate
class TaskBoard:
    """A team's board of tasks."""

    board_id: Auto(identifier=True)
    name: String(required=True, max_length=100)
    tasks = HasMany("Task")

    def add_task(self, title, description=""):
        self.add_tasks(Task(title=title, description=description, status="open"))

    def assign_task(self, task_id, assignee):
        task = next((t for t in self.tasks if t.id == task_id), None)
        if task is None:
            raise ValidationError(
                {"task_id": [f"Task '{task_id}' not found on this board"]}
            )
        task.assignee = assignee
        task.status = "assigned"


@domain.entity(part_of="TaskBoard")
class Task:
    """One piece of work on a board."""

    title: String(required=True, max_length=200)
    description: String(max_length=1000)
    status: String(max_length=20, default="open")
    assignee: String(max_length=100)


@domain.command(part_of="TaskBoard")
class CreateTask:
    """A request to add a task to a board."""

    board_id: Identifier(required=True)
    task_title: String(required=True, max_length=200)
    task_description: String(max_length=1000)
    requested_by_role: String(required=True)


@domain.command(part_of="TaskBoard")
class AssignTask:
    """A request to assign a task to a team member."""

    board_id: Identifier(required=True)
    task_id: Identifier(required=True)
    assignee: String(required=True, max_length=100)
    # Holds "true" or "false".
    assignee_is_active: String(required=True)


ALLOWED_ROLES = {"manager", "admin", "lead"}


@domain.command_handler(part_of=TaskBoard)
class TaskBoardCommandHandler:
    """Handles the commands that change a TaskBoard."""

    @handle(CreateTask)
    def handle_create_task(self, command: CreateTask):
        if command.requested_by_role not in ALLOWED_ROLES:
            raise ValidationError(
                {
                    "authorization": [
                        f"Role '{command.requested_by_role}' cannot create tasks. "
                        f"Required: {sorted(ALLOWED_ROLES)}"
                    ]
                }
            )

        repo = domain.repository_for(TaskBoard)
        board = repo.get(command.board_id)

        board.add_task(
            title=command.task_title,
            description=command.task_description or "",
        )
        repo.add(board)

    @handle(AssignTask)
    def handle_assign_task(self, command: AssignTask):
        if command.assignee_is_active != "true":
            raise ValidationError(
                {
                    "assignee": [
                        f"Cannot assign to '{command.assignee}': team member is not active"
                    ]
                }
            )

        repo = domain.repository_for(TaskBoard)
        board = repo.get(command.board_id)

        board.assign_task(
            task_id=command.task_id,
            assignee=command.assignee,
        )
        repo.add(board)


if __name__ == "__main__":
    domain.init(traverse=False)
    with domain.domain_context():
        board = TaskBoard(name="Sprint Board")
        domain.repository_for(TaskBoard).add(board)
        board_id = board.board_id

        domain.process(
            CreateTask(
                board_id=board_id,
                task_title="Build feature",
                requested_by_role="manager",
            ),
            asynchronous=False,
        )
        print("Task created by manager")

        try:
            domain.process(
                CreateTask(
                    board_id=board_id,
                    task_title="Hack system",
                    requested_by_role="intern",
                ),
                asynchronous=False,
            )
        except ValidationError as e:
            print(f"Unauthorized: {e}")
