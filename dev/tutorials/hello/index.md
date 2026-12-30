# Hello, Protean!

Define an aggregate, save it, load it, in under 20 lines of Python.

## Prerequisites

- Python 3.12+
- Protean installed ([Installation](https://docs.proteanhq.com/dev/tutorials/installation/index.md))

## The Code

Create a new, empty folder for this sample with `mkdir hello`, then run `cd hello`. A folder belongs to one domain, subfolders included, so each domain's files need their own folder.

In the new folder, create a file called `hello.py`:

```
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
```

Run it:

```
$ python hello.py
Created: Buy groceries (done=False)
Loaded:  Buy groceries (done=False)
ID:      5eb04301-f191-4bca-9e49-8e5a948f07f6
```

The ID will differ on your machine, Protean generates a unique identifier for every aggregate instance automatically.

## What Just Happened?

Three things:

1. **You defined an aggregate**: `Task` is a domain concept, a cluster of data and rules treated as a single unit. `Task` inherits from `Aggregate`, and `domain.init()` registers it with the domain.
1. **You saved it**: `repository_for(Task)` gives you a repository, a persistence abstraction. The default in-memory adapter stores everything in a dictionary. No database required.
1. **You loaded it back**: `repo.get(task.task_id)` retrieves the task by its auto-generated ID. Everything round-trips cleanly.

All of this ran in-memory. No database, no configuration, no boilerplate. When you are ready for a real database, you swap in an adapter through [configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md). Your domain code stays exactly the same.

## Where to go next

Run `cd ..` to leave the `hello` folder before you start another sample.

Ready for more? The [Quickstart](https://docs.proteanhq.com/dev/tutorials/quickstart/index.md) builds a complete domain with commands, events, and handlers in 5 minutes.

Or work through the [Tutorial](https://docs.proteanhq.com/dev/tutorials/bookshelf/index.md), a guided set of chapters from aggregates to production.
