# Return Values from Command Handlers

## Overview

| Mode | How to invoke | Return value |
|------|--------------|--------------|
| Synchronous | `domain.process(cmd, asynchronous=False)` | Handler method's return value |
| Asynchronous | `domain.process(cmd)` | Position in event store |

The examples on this page use these elements:

```python
from protean import Aggregate, Command, CommandHandler, handle
from protean.fields import Identifier, String

class Account(Aggregate):
    account_id: Identifier(identifier=True)
    email: String(required=True)
    status: String(default="pending")

    def activate(self):
        self.status = "active"

class RegisterAccount(Command, part_of="Account"):
    account_id: Identifier(required=True)
    email: String(required=True)

class ActivateAccount(Command, part_of="Account"):
    account_id: Identifier(required=True)
```

## Synchronous Return Values

When processing synchronously, the handler's return value passes through to the caller:

```python
class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(RegisterAccount)
    def handle_register(self, command: RegisterAccount):
        account = Account(
            account_id=command.account_id,
            email=command.email,
        )
        domain.repository_for(Account).add(account)
        return account.account_id  # Returned to caller

    @handle(ActivateAccount)
    def handle_activate(self, command: ActivateAccount):
        account = domain.repository_for(Account).get(command.account_id)
        account.activate()
        domain.repository_for(Account).add(account)
        # Implicit return None
```

## Common Return Patterns

### Return nothing (void)

`handle_activate` in the handler above returns nothing, so the caller gets `None`.

## Asynchronous Processing

When processing asynchronously (the default), the handler's return value is ignored. `domain.process()` returns the position of the command in the event store. Inside a unit of work, a `sql` event store that shares the `default` database holds the command until the commit, and `process` returns `None`.

## Configuring Default Processing Mode

Set the domain-wide default in configuration:

```toml
# domain.toml
command_processing = "sync"  # or "async" (default)
```

Or in code:

```python
domain.config["command_processing"] = "sync"
```

```python
domain.init()

with domain.domain_context():
    # Synchronous: the handler's return value passes through to the caller
    register_cmd = RegisterAccount(account_id="ACC-001", email="jane@example.com")
    account_id = domain.process(register_cmd, asynchronous=False)
    assert account_id == "ACC-001"

    # Synchronous, void: handle_activate returns nothing, so the caller gets None
    result = domain.process(
        ActivateAccount(account_id="ACC-001"), asynchronous=False
    )
    assert result is None

    # Asynchronous: domain.process() returns the event store position
    cmd = RegisterAccount(account_id="ACC-002", email="sam@example.com")
    position = domain.process(cmd)
```

## Related

- [Error Handling](./error-handling.md): What happens when handlers raise exceptions
- `command`: Command processing reference
