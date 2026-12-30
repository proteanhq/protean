# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Task(Aggregate):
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
        saved = repo.get(task.id)
        print(f"Loaded:  {saved.title} (done={saved.done})")
        print(f"ID:      {saved.id}")
# --8<-- [end:full]
