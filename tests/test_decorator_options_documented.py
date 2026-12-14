"""Check each decorator option against the Meta Options table in its class docstring.

The table is the one reference for what each decorator accepts. The API pages
render it. The decorator reference page and the guides link to it.
"""

from __future__ import annotations

import ast
import re

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.application_service import BaseApplicationService
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.database_model import BaseDatabaseModel
from protean.core.domain_service import BaseDomainService
from protean.core.entity import BaseEntity
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.query import BaseQuery
from protean.core.query_handler import BaseQueryHandler
from protean.core.repository import BaseRepository
from protean.core.subscriber import BaseSubscriber
from protean.core.upcaster import BaseUpcaster
from protean.core.value_object import BaseValueObject
from protean.utils.container import DerivedDefault

pytestmark = pytest.mark.no_test_domain

ELEMENTS = [
    BaseAggregate,
    BaseApplicationService,
    BaseCommand,
    BaseCommandHandler,
    BaseDatabaseModel,
    BaseDomainService,
    BaseEntity,
    BaseEvent,
    BaseEventHandler,
    BaseProcessManager,
    BaseProjection,
    BaseProjector,
    BaseQuery,
    BaseQueryHandler,
    BaseRepository,
    BaseSubscriber,
    BaseUpcaster,
    BaseValueObject,
]

# The framework sets this option while it resolves the cluster. A user never
# passes it, so the tables leave it out.
FRAMEWORK_SET = {"aggregate_cluster"}

# The decorator takes ``event_sourced`` and stores it as ``is_event_sourced``.
# The table documents only the decorator spelling.
DECORATOR_SPELLINGS = {BaseAggregate: {"event_sourced"}}

# The default of a decorator spelling is the default of the option it sets.
STORED_AS = {"event_sourced": "is_event_sourced"}

ROW = re.compile(r"^\|\s*``(\w+)``\s*\|", re.MULTILINE)


def meta_options_table(doc: str) -> list[str]:
    """Return the lines of the docstring's Meta Options table, header included.

    Raises:
        AssertionError: The docstring has no Meta Options heading.
    """
    heading = "**Meta Options**"
    assert heading in doc, "no **Meta Options** heading"
    rest = doc.split(heading, 1)[1].lstrip("\n")
    table = []
    for line in rest.splitlines():
        if not line.strip().startswith("|"):
            if table:
                break
            continue
        table.append(line.strip())
    return table


def meta_options_rows(doc: str) -> list[str]:
    """Return the option names in the docstring's Meta Options table, in order.

    Raises:
        AssertionError: The docstring has no Meta Options heading or no rows under it.
    """
    names = ROW.findall("\n".join(meta_options_table(doc)))
    assert names, "no rows under **Meta Options**"
    return names


def meta_options_defaults(doc: str) -> dict[str, str]:
    """Map each option in the Meta Options table to the text of its Default cell."""
    table = meta_options_table(doc)
    header = [cell.strip() for cell in table[0].strip("|").split("|")]
    column = header.index("Default")
    cells = {}
    for line in table[2:]:
        row = [cell.strip() for cell in line.strip("|").split("|")]
        cells[row[0].strip("`")] = row[column]
    return cells


def user_facing_options(cls: type) -> set[str]:
    internal = set(getattr(cls, "_internal_options", frozenset()))
    return {name for name, _ in cls._default_options} - internal - FRAMEWORK_SET


@pytest.mark.parametrize("cls", ELEMENTS, ids=lambda cls: cls.__name__)
def test_meta_options_table_names_every_option(cls):
    names = meta_options_rows(cls.__doc__ or "")

    assert len(names) == len(set(names)), f"an option is listed twice: {names}"
    spellings = DECORATOR_SPELLINGS.get(cls, set())
    stored = {STORED_AS[name] for name in spellings}
    assert set(names) == (user_facing_options(cls) - stored) | spellings


@pytest.mark.parametrize("cls", ELEMENTS, ids=lambda cls: cls.__name__)
def test_meta_options_default_column_matches_the_code(cls):
    defaults = dict(cls._default_options)

    for name, cell in meta_options_defaults(cls.__doc__ or "").items():
        default = defaults[STORED_AS.get(name, name)]
        if cell == "Required":
            assert default is None, (
                f"{name}: Required, but the code defaults to {default!r}"
            )
        elif cell.startswith("``"):
            assert ast.literal_eval(cell.strip("`")) == default, f"{name}: {cell}"
        else:
            assert isinstance(default, DerivedDefault), (
                f"{name}: {cell!r} is not a literal"
            )


DOC = """Summary.

    **Meta Options**

    | Option | Type | Default | Description |
    |--------|------|---------|-------------|
    | ``part_of`` | ``type`` | Required | The aggregate. |
    | ``suppress_checks`` | ``tuple`` | ``()`` | Codes to skip. |

    Example::
"""


def test_rows_are_read_up_to_the_end_of_the_table():
    assert meta_options_rows(DOC) == ["part_of", "suppress_checks"]


def test_default_cells_are_read_by_option():
    assert meta_options_defaults(DOC) == {
        "part_of": "Required",
        "suppress_checks": "``()``",
    }


def test_a_docstring_without_the_table_fails():
    with pytest.raises(AssertionError, match="no \\*\\*Meta Options\\*\\* heading"):
        meta_options_rows("Summary.")


def test_a_heading_without_rows_fails():
    with pytest.raises(AssertionError, match="no rows"):
        meta_options_rows("Summary.\n\n**Meta Options**\n\nNone yet.\n")
