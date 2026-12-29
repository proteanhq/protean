# Request Validation

The complete implementation is in
[assets/api_endpoint_with_pydantic/domain.py](../assets/api_endpoint_with_pydantic/domain.py).

## Walkthrough

### The command carries the domain rules

```python
from protean import Aggregate, Command, CommandHandler, current_domain


class Account(Aggregate):
    account_id: str = auto(identifier=True)
    email: str = field(max_length=254)
    name: str = field(max_length=50)


class RegisterAccount(Command, part_of=Account):
    account_id: str
    email: str = field(max_length=254)
    name: str = field(max_length=50)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(RegisterAccount)
    def register(self, command: RegisterAccount) -> str:
        account = Account(
            account_id=command.account_id,
            email=command.email,
            name=command.name,
        )
        current_domain.repository_for(Account).add(account)
        return account.account_id
```

### The Pydantic model checks the shape

```python
from pydantic import BaseModel, Field


class RegisterAccountRequest(BaseModel):
    account_id: str = Field(..., min_length=1)
    email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(..., min_length=1)
```

- `pattern` checks the email format at the HTTP boundary.
- `min_length=1` rejects an empty string. A string of spaces still passes it.
- The name's 50-character limit is a domain rule. It lives on the command.
- FastAPI builds the OpenAPI schema from this model, so it documents the API
  for clients.

### From the Pydantic model to the command

```python
from fastapi import APIRouter

router = APIRouter(prefix="/accounts")


@router.post("/register", status_code=201)
def register_account(body: RegisterAccountRequest):
    command = RegisterAccount(
        account_id=body.account_id,
        email=body.email,
        name=body.name,
    )
    account_id = current_domain.process(command, asynchronous=False)
    return {"account_id": account_id, "status": "registered"}
```

The endpoint maps each field of the validated `body` to the command by hand.
This keeps the translation visible, and the Pydantic model and the command can
change separately.

### FastAPI's 422

When the body does not match the model, FastAPI returns 422 before the
endpoint runs:

```json
{
  "detail": [
    {
      "type": "string_pattern_mismatch",
      "loc": ["body", "email"],
      "msg": "String should match pattern '^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$'",
      "input": "not-an-email",
      "ctx": {"pattern": "^[^@\\s]+@[^@\\s]+\\.[^@\\s]+$"}
    }
  ]
}
```

### Protean's 400

A name of 60 characters passes the model and fails the command's
`max_length=50`. The `RegisterAccount` constructor raises `ValidationError`,
and the client gets 400 with the messages for each failing field:

```json
{
  "error": {"name": ["String should have at most 50 characters"]},
  "correlation_id": "94068d166ee746f892cf5aa38746dc9a"
}
```

## When to use Pydantic vs a raw dict

| Approach | Use when |
|----------|----------|
| Pydantic model | Public APIs, format checks such as email, a documented schema |
| `payload: dict` | Internal APIs and small payloads, where the command's fields do all the checking |

With `payload: dict`, FastAPI checks only that the body is a JSON object. A
body that is not, such as a JSON array or malformed JSON, still gets FastAPI's
422. Every value inside the object goes to the command, which rejects what its
fields reject, with a 400. A field also converts what it can: an `int`
field stores `"5"` as `5`. A `str` field refuses `5` and `true`, unless it is declared with
`field(identifier=True)`, which stores them as strings.

## Related

- [Response Patterns](./response-patterns.md): The full exception-to-status map
- [Anti-patterns](./anti-patterns.md): Common validation mistakes
- [command skill](../../command/SKILL.md): Domain command definitions
