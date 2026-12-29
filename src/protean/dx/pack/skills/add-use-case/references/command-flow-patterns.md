# Command Flow Patterns

The handler methods on this page work on three small aggregates and their commands. Define them first:

```python
class Account(Aggregate):
    username: str = field(max_length=50)
    email: str = field(max_length=254)

    @classmethod
    def register(cls, username, email):
        return cls(username=username, email=email)


class Ticket(Aggregate):
    assignee: str | None = field(max_length=100, default=None)

    def assign(self, assignee):
        self.assignee = assignee


class Expense(Aggregate):
    status: str = field(max_length=20, default="submitted")
    approved_by: str | None = field(max_length=100, default=None)

    def approve(self, approved_by):
        self.status = "approved"
        self.approved_by = approved_by


class RegisterAccount(Command, part_of=Account):
    username: str = field(max_length=50)
    email: str = field(max_length=254)


class AssignTicket(Command, part_of=Ticket):
    ticket_id: str
    assignee: str = field(max_length=100)


class ApproveExpense(Command, part_of=Expense):
    expense_id: str
    approved_by: str = field(max_length=100)
    requested_by_role: str = field(max_length=50)


ALLOWED_ROLES = ["manager", "finance"]
```

## Create pattern

The handler creates a new aggregate using a factory method.

```python
@handle(RegisterAccount)
def handle_register(self, command):
    account = Account.register(username=command.username, email=command.email)
    domain.repository_for(Account).add(account)
```

**When to use**: Creating new domain objects (registration, submission, initialization).

## Update pattern

The handler loads an existing aggregate, calls a method to mutate state, and persists.

```python
@handle(AssignTicket)
def handle_assign(self, command):
    ticket = domain.repository_for(Ticket).get(command.ticket_id)
    ticket.assign(assignee=command.assignee)
    domain.repository_for(Ticket).add(ticket)
```

**When to use**: Modifying existing domain objects (approval, assignment, status change).

## Guard pattern

The handler performs authorization or context checks before delegating to the aggregate.

```python
@handle(ApproveExpense)
def handle_approve(self, command):
    # Guard: authorization
    if command.requested_by_role not in ALLOWED_ROLES:
        raise ValidationError({"authorization": ["Not authorized"]})

    # Guard: existence
    expense = domain.repository_for(Expense).get(command.expense_id)

    # Business logic
    expense.approve(approved_by=command.approved_by)
    domain.repository_for(Expense).add(expense)
```

**When to use**: Actions requiring authorization, existence validation, or external context checks (Layer 4 validation).

## One command, one handler method

Each command maps to exactly one handler method.
