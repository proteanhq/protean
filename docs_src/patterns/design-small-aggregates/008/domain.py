import datetime

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Entity,
    Event,
    EventHandler,
    handle,
)
from protean.fields import auto, field
from protean.utils.globals import current_domain

domain = Domain(name="SmallAggregatesProjects")
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


# --8<-- [start:aggregates]
type ProjectId = str


class Project(Aggregate):
    project_id: ProjectId = auto(identifier=True)
    name: str
    description: str | None = None
    status: str = "active"
    progress: float = 0.0

    def update_progress(self, completed_count, total_count):
        if total_count > 0:
            self.progress = (completed_count / total_count) * 100


class Team(Aggregate):
    team_id: str = auto(identifier=True)
    project_id: ProjectId  # References Project
    members: list["TeamMember"] = field(via="team_team_id", default_factory=list)


class TeamMember(Entity, part_of=Team):
    user_id: str
    role: str = "member"


type TaskId = str


class Task(Aggregate):
    task_id: TaskId = auto(identifier=True)
    project_id: ProjectId  # References Project
    assignee_id: str | None = None  # References a User
    title: str
    status: str = "open"
    comments: list["Comment"] = field(via="task_task_id", default_factory=list)

    def complete(self):
        if self.status == "completed":
            return
        self.status = "completed"
        self.raise_(
            TaskCompleted(
                task_id=self.task_id,
                project_id=self.project_id,
            )
        )


class TaskCompleted(Event, part_of=Task):
    task_id: TaskId
    project_id: ProjectId


class Comment(Entity, part_of=Task):
    author_id: str
    content: str
    posted_at: datetime.datetime | None = None


class TimeEntry(Aggregate):
    entry_id: str = auto(identifier=True)
    task_id: TaskId  # References Task
    user_id: str  # References User
    hours: float
    description: str | None = None


# --8<-- [end:aggregates]


# --8<-- [start:progress_handler]
class RecalculateProgress(Command, part_of=Project):
    project_id: ProjectId


class TaskEventHandler(EventHandler, part_of=Task):
    @handle(TaskCompleted)
    def on_task_completed(self, event: TaskCompleted):
        current_domain.process(RecalculateProgress(project_id=event.project_id))


class ProjectCommandHandler(CommandHandler, part_of=Project):
    @handle(RecalculateProgress)
    def recalculate_progress(self, command: RecalculateProgress):
        # `count()` issues a SELECT COUNT(*); it does not load the tasks
        tasks = current_domain.repository_for(Task).query.filter(
            project_id=command.project_id
        )
        repo = current_domain.repository_for(Project)
        project = repo.get(command.project_id)
        project.update_progress(
            tasks.filter(status="completed").count(),
            tasks.count(),
        )
        repo.add(project)


# --8<-- [end:progress_handler]

domain.init()
