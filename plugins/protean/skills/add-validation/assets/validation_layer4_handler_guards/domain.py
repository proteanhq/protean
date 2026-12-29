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

from protean import Aggregate, Command, CommandHandler, Domain, Entity, handle
from protean.exceptions import ValidationError
from protean.fields import auto, field

domain = Domain()


class TaskBoard(Aggregate):
    """A team's board of tasks."""

    board_id: str = auto(identifier=True)
    name: str = field(max_length=100)
    tasks: list["Task"] = field(default_factory=list)

    def add_task(self, title, description=""):
        self.tasks.append(Task(title=title, description=description, status="open"))

    def assign_task(self, task_id, assignee):
        task = next((t for t in self.tasks if t.id == task_id), None)
        if task is None:
            raise ValidationError(
                {"task_id": [f"Task '{task_id}' not found on this board"]}
            )
        task.assignee = assignee
        task.status = "assigned"


class Task(Entity, part_of="TaskBoard"):
    """One piece of work on a board."""

    title: str = field(max_length=200)
    description: str | None = field(max_length=1000, default=None)
    status: str = field(max_length=20, default="open")
    assignee: str | None = field(max_length=100, default=None)


class CreateTask(Command, part_of="TaskBoard"):
    """A request to add a task to a board."""

    board_id: str
    task_title: str = field(max_length=200)
    task_description: str | None = field(max_length=1000, default=None)
    requested_by_role: str = field(max_length=50)


class AssignTask(Command, part_of="TaskBoard"):
    """A request to assign a task to a team member."""

    board_id: str
    task_id: str
    assignee: str = field(max_length=100)
    # Holds "true" or "false".
    assignee_is_active: str = field(max_length=100)


ALLOWED_ROLES = {"manager", "admin", "lead"}


class TaskBoardCommandHandler(CommandHandler, part_of=TaskBoard):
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


domain.init()


if __name__ == "__main__":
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
