# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain()


type TaskId = str


class Task(Aggregate):
    task_id: TaskId = auto(identifier=True)
    title: str = field(max_length=100)
    done: bool = False


domain.init()

if __name__ == "__main__":
    with domain.domain_context():
        # Create
        task = Task(title="Buy groceries")
        print(f"Created: {task.title} (done={task.done})")

        # Save
        repo = domain.repository_for(Task)
        repo.add(task)

        # Load
        saved = repo.get(task.task_id)
        print(f"Loaded:  {saved.title} (done={saved.done})")
        print(f"ID:      {saved.task_id}")
# --8<-- [end:full]
