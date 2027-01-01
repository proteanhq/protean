# Command Handlers

CQRS ES

Here is how to write the class that receives a [command](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md), changes an aggregate and saves it. To learn what a command handler is responsible for, see [Command Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md).

## Define a command handler

Subclass `CommandHandler`, and name the aggregate in `part_of`. Write one method for each command, and decorate it with `@handle`. In the method, load the aggregate, call its method, and save it with `add()`:

```
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Command, CommandHandler, Domain, Event, handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

publishing = Domain(name="Publishing")


def utc_now():
    return datetime.now(UTC)


class ArticleStatus(Enum):
    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"


class PublishArticle(Command, part_of="Article"):
    article_id: str
    published_at: datetime = field(default_factory=utc_now)


class ArticlePublished(Event, part_of="Article"):
    article_id: str
    published_at: datetime | None = None


class Article(Aggregate):
    article_id: str = auto(identifier=True)
    status: ArticleStatus = ArticleStatus.DRAFT
    published_at: datetime = field(default_factory=utc_now)

    def publish(self, published_at: datetime) -> None:
        self.status = ArticleStatus.PUBLISHED
        self.published_at = published_at

        self.raise_(
            ArticlePublished(article_id=self.article_id, published_at=published_at)
        )


class ArticleCommandHandler(CommandHandler, part_of=Article):
    @handle(PublishArticle)
    def publish_article(self, command: PublishArticle) -> None:
        article = current_domain.repository_for(Article).get(command.article_id)
        article.publish(published_at=command.published_at)
        current_domain.repository_for(Article).add(article)
```

Give each command one handler method in the whole domain. A second method for the same command in the same class raises `NotSupportedError`. A method for it in another handler class raises `IncorrectUsageError`.

Protean finds the method from the command's type, so you register no route.

The CommandHandler reference lists every class keyword.

## Return a value to the caller

Return the value from the handler method:

```
from protean import Aggregate, Command, CommandHandler, Domain, handle
from protean.fields import auto
from protean.utils.globals import current_domain

domain = Domain(name="Accounts")
type AccountId = str


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)
    email: str
    name: str


class RegisterCommand(Command, part_of=Account):
    email: str
    name: str


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(RegisterCommand)
    def register(self, command: RegisterCommand) -> AccountId:
        account = Account(email=command.email, name=command.name)
        current_domain.repository_for(Account).add(account)

        # Return the account ID for immediate use
        return account.account_id
```

Process the command with `asynchronous=False` to get the value back:

```
def register_account(command):
    # Process command synchronously and get the return value
    result = domain.process(command, asynchronous=False)
    return result
```

A command that the server handles later has no value for the caller. `domain.process()` then returns the command's position in the event store:

```
def submit_registration(command):
    # Process command asynchronously (default)
    position = domain.process(command)  # or domain.process(command, asynchronous=True)
    return position
```

The Domain.process reference states each case in which it returns `None`. To set the mode for the whole domain, see [Handle a command at once or later](https://docs.proteanhq.com/dev/guides/change-state/commands/#synchronous-vs-asynchronous-processing).

## Read the idempotency key

A caller can [send an idempotency key](https://docs.proteanhq.com/dev/guides/change-state/commands/#idempotency) with a command. Read the key from the command's metadata, and pass it to an external service that accepts one:

```
from types import SimpleNamespace


class PaymentIntents:
    """A stand-in for the Stripe SDK that records each ``create`` call."""

    def __init__(self):
        self.created = []

    def create(self, **kwargs):
        self.created.append(kwargs)


stripe = SimpleNamespace(PaymentIntent=PaymentIntents())


class ChargeCard(Command, part_of=Account):
    account_id: str
    amount: float


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(ChargeCard)
    def charge(self, command: ChargeCard):
        key = command._metadata.headers.idempotency_key

        # Pass through to external APIs that support idempotency
        stripe.PaymentIntent.create(
            amount=command.amount,
            currency="usd",
            idempotency_key=key,
        )
```

A handler that adds to a value, such as a counter, can store the keys it processed on the aggregate and skip a repeated one. The [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md) pattern shows this and other checks.

## Handle an error

With `asynchronous=False`, catch the exception around `domain.process()`. The exception of the handler reaches that call.

For a command that the server handles, define a `handle_error` class method. The server calls it with the exception and the message:

```
import logging

logger = logging.getLogger(__name__)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(RegisterCommand)
    def register(self, command: RegisterCommand):
        # Command handling logic that might raise exceptions
        ...

    @classmethod
    def handle_error(cls, exc: Exception, message):
        """Custom error handling logic for command processing failures"""
        # Log the error
        logger.error(f"Failed to process command: {exc}")

        # Perform recovery operations
        # Example: notify monitoring systems, attempt retry, etc.
```

Use `handle_error` to log the failure or to notify someone. [Custom error handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#custom-error-handling) states what happens to the message afterwards.

## Retry transient failures

Set `retries` to run a handler again after an error such as a dropped connection or a timeout:

```
class DebitAccount(Command, part_of=Account):
    account_id: str
    amount: float


class AccountCommandHandler(
    CommandHandler,
    part_of=Account,
    retries=3,
    backoff="exponential",
):
    @handle(DebitAccount)
    def debit(self, command: DebitAccount):
        # A ConnectionError here is retried up to 3 times with
        # exponential backoff before propagating.
        ...
```

Set `retry_exceptions` to name the exceptions that Protean retries. Your list replaces the configured one:

```
class AccountCommandHandler(
    CommandHandler,
    part_of=Account,
    retries=2,
    retry_exceptions=[ConnectionError],
):
    @handle(DebitAccount)
    def debit(self, command: DebitAccount):
        # Only a ConnectionError is retried. A TimeoutError propagates at once.
        ...
```

[Transient retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#transient-retry) states what each attempt rolls back, how a nested handler behaves, and how to turn the retry on for the whole domain.

## Test a command handler

Process a command with `asynchronous=False`, and check the state of the aggregate:

```
# fragment
def test_publish_article(test_domain):
    # Arrange
    article = Article(article_id="1", status=ArticleStatus.DRAFT)
    test_domain.repository_for(Article).add(article)

    # Act
    test_domain.process(
        PublishArticle(article_id="1"),
        asynchronous=False,
    )

    # Assert
    refreshed = test_domain.repository_for(Article).get("1")
    assert refreshed.status is ArticleStatus.PUBLISHED
```

To handle every command at once in your tests, set `command_processing = "sync"` in the configuration of the test domain. To test a return value, assert on the result of `domain.process()`.

______________________________________________________________________

See also

**Concept overview:** [Command Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md): The role of command handlers in processing commands and persisting state.

**Related guides:**

- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Defining commands and submitting them for processing.
- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Persisting and retrieving aggregates.
- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): An alternative to command handlers for synchronous use cases.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Transaction management and commit lifecycle.

**Reference:**

- [Sequential Processing](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md): Handle the commands with one value in order.

**Patterns:**

- [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md): When to use which, with decision tree and comparison table.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Keeping handlers thin by pushing logic into the domain model.
- [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md): Handling duplicate commands safely.
