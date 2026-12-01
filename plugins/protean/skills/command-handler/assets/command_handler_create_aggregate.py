"""Create a project in one handler method, and load and change it in others.

Usage:
    command = CreateProject(
        project_id="PRJ-001",
        name="Website Redesign",
        owner_id="USR-001",
    )
    result = domain.process(command, asynchronous=False)
"""

from protean import Domain, handle
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class Project:
    """A project that groups tasks under an owner."""

    project_id: Identifier(identifier=True)
    name: String(required=True, max_length=200)
    description: String(max_length=2000)
    owner_id: String(required=True)
    status: String(default="active")

    def rename(self, new_name: str):
        if not new_name or not new_name.strip():
            raise ValueError("Project name cannot be empty")
        self.name = new_name.strip()

    def close(self):
        if self.status == "closed":
            raise ValueError("Project is already closed")
        self.status = "closed"


@domain.command(part_of="Project")
class CreateProject:
    """A request to create a new project."""

    project_id: Identifier(required=True)
    name: String(required=True, max_length=200)
    description: String(max_length=2000)
    owner_id: String(required=True)


@domain.command(part_of="Project")
class RenameProject:
    """A request to rename an existing project."""

    project_id: Identifier(required=True)
    new_name: String(required=True, max_length=200)


@domain.command(part_of="Project")
class CloseProject:
    """A request to close a project."""

    project_id: Identifier(required=True)


@domain.command_handler(part_of=Project)
class ProjectCommandHandler:
    """Handles the commands that create and change a Project."""

    @handle(CreateProject)
    def handle_create(self, command: CreateProject):
        project = Project(
            project_id=command.project_id,
            name=command.name,
            description=command.description,
            owner_id=command.owner_id,
        )
        domain.repository_for(Project).add(project)
        return project.project_id

    @handle(RenameProject)
    def handle_rename(self, command: RenameProject):
        project = domain.repository_for(Project).get(command.project_id)
        project.rename(new_name=command.new_name)
        domain.repository_for(Project).add(project)

    @handle(CloseProject)
    def handle_close(self, command: CloseProject):
        project = domain.repository_for(Project).get(command.project_id)
        project.close()
        domain.repository_for(Project).add(project)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        create_cmd = CreateProject(
            project_id="PRJ-001",
            name="Website Redesign",
            description="Complete redesign of the company website",
            owner_id="USR-001",
        )
        result = domain.process(create_cmd, asynchronous=False)
        print(f"Created project: {result}")

        rename_cmd = RenameProject(
            project_id="PRJ-001",
            new_name="Website Redesign v2",
        )
        domain.process(rename_cmd, asynchronous=False)
        print("Project renamed")

        close_cmd = CloseProject(project_id="PRJ-001")
        domain.process(close_cmd, asynchronous=False)
        print("Project closed")
