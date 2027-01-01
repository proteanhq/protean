# Writing Docstrings and Comments

Protean's docstrings and `#` comments follow one standard in `src/protean/` and `tests/`. Each rule on this page names the check that enforces it. A rule marked "review" has no lint check, and the pull request review holds you to it.

The standard follows [PEP 257](https://peps.python.org/pep-0257/), [PEP 8](https://peps.python.org/pep-0008/#comments) and the [Google Python Style Guide](https://google.github.io/styleguide/pyguide.html#38-comments-and-docstrings). Where those sources leave a choice open, Protean follows what most of Django, SQLAlchemy, Pydantic and attrs do.

______________________________________________________________________

## When code gets a docstring

Public code in `src/protean/` always gets a docstring: every public module, class, method and function. Ruff rules `D100` to `D104` enforce it.

A magic method and `__init__` get no docstring. A class lists its constructor arguments in its own docstring, under `Args:`. The API reference merges `__init__` into the class, so the arguments show on the class's page.

A method that overrides a base class or port method carries [`@typing.override`](https://peps.python.org/pep-0698/). Mypy's `explicit-override` error code requires the marker. An override gets a docstring only when it adds to the base method's contract. Without one, `help()` and the API reference show the base method's docstring.

Private code gets a docstring only when its logic is not clear from its name, its type hints and its body (review).

A docstring or comment that restates the name, the signature, the hints or the code is deleted (review).

A domain element's class docstring is data. The IR copies it into the element's `description`, so every aggregate, entity, value object, command and event keeps one. The docstring says what the concept means in the domain:

```
class Order(Aggregate):
    """A customer's request to buy products, from checkout to delivery."""
```

______________________________________________________________________

## How a docstring reads

Docstrings use Google style. The API reference renders them with `docstring_style: google`, and ruff checks them with the Google convention.

**Summary line**: One line in the imperative mood, ending in a period ("Return the event."). A multi-line docstring starts its summary on the line with the opening `"""`, and a blank line follows it. Ruff `D401`, `D415`, `D212` and `D205` check this.

**Contract**: The docstring states what a caller relies on: what the code does, returns, raises or changes. It leaves out how the code works (review).

**`Args:`**: Each argument appears once, as `name: description`. The entry never repeats a type the hint already gives. Ruff `D417` and the docs build check that the names match the signature.

**`Returns:` and `Yields:`**: These sections appear only when they add to the summary and the return hint (review).

**`Raises:`**: Lists the exceptions a caller handles. It leaves out exceptions raised for misuse of the documented API, such as a wrong argument type (review).

**Promises**: A behaviour promise, such as "never returns None", needs a test that checks it (review).

**Lists**: A docstring never lists what the code beside it already lists: methods, fields, options, members, or a default the signature shows (review). An element's options are the one exception. Each element's class docstring holds its Meta Options table. A test checks that the table names every option.

**Examples**: A docstring may include an example.

```
from decimal import Decimal


def withdraw(self, amount: Decimal) -> None:
    """Take money out of the account and raise `FundsWithdrawn`.

    Args:
        amount: The sum to withdraw, in the account's currency.

    Raises:
        InsufficientFundsError: The balance is lower than `amount`.
    """
```

______________________________________________________________________

## When a test gets a docstring

A test, a test class or a test module gets no docstring by default. The test's name says what it checks. Ruff rules `D100` to `D104` and `D106` are off in `tests/` for this reason.

A test gets a docstring only for what its name cannot say: how to run it, an unusual setup, an external dependency, or the behaviour behind a regression test followed by its issue number. The docstring states the behaviour as a fact. It never opens with "Test that" or "Verify" (review).

Ruff checks the docstrings that remain in `tests/` against the same format rules.

______________________________________________________________________

## How a comment reads

A comment says why the code does something that a reader cannot work out from the code: a workaround, an ordering constraint, or a reason the simpler version fails (review). It is a full sentence with a capital letter (review).

```
# The loop runs over providers with events, because an event-sourced
# aggregate joins the identity map without opening a session. The event
# store holds its state.
```

A comment carries no line numbers, counts, version history or change narration such as "now uses X". That history belongs in the commit message (review).

An issue number appears in two places only:

- **TODO**: A TODO reads `TODO(#123): reason`. Ruff `TD003` checks the link.
- **Regression test**: The docstring states the behaviour in words, then the issue number.

An issue in another repository uses its full name: `owner/repo#123`.

Commented-out code is deleted. Ruff `ERA001` enforces it.

Tool directives such as `# noqa`, `# type:`, `# pragma` and `# fmt:` stay as they are. The `reveal_type` expectation comments in `tests/ext/fixtures/` are test data for the mypy plugin tests.

______________________________________________________________________

## Rules for both

Each docstring and comment is as short as its contract or reason allows: one line when one line carries it, and each fact once (review).

A docstring or comment opens with the fact. It never repeats the name of the code it belongs to (review).

The teaching assets in `src/protean/dx/pack/` and `src/protean/template/` are outside ruff's checks. Their examples follow the rules for private code. The skill's `SKILL.md` teaches each pattern lesson once. A domain element class there keeps a one-line docstring for the IR. A FastAPI endpoint keeps a one-line docstring, because FastAPI copies it into the OpenAPI description.

Run `ruff check` before you push. The [development setup](https://docs.proteanhq.com/dev/project/contributing/setup/index.md) installs the pre-commit hook that runs it on every commit.
