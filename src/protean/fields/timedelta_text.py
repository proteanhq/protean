"""The rule that text for a ``datetime.timedelta`` field has one reading, for fields and updates."""

import re
from datetime import timedelta
from typing import Any

from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import PydanticCustomError

TIMEDELTA_ADAPTER: TypeAdapter[timedelta] = TypeAdapter(timedelta)

_NEGATIVE_DAY_COUNT = re.compile(rb"-([0-9]+) *d", re.IGNORECASE)


def refuse_ambiguous_timedelta(v: Any) -> Any:
    """Return ``v``, unless it is text with a negative day count and a time part other than zero.

    Raises:
        PydanticCustomError: ``v`` is such text, as ``-1 day, 1:00:00`` is.
        OverflowError: ``v`` is text with a negative day count, and its duration is
            outside the range of ``timedelta``.
    """
    if not isinstance(v, (str, bytes)):
        return v
    text = v.encode(errors="replace") if isinstance(v, str) else v
    match = _NEGATIVE_DAY_COUNT.match(text)
    if match is None:
        return v
    try:
        read = TIMEDELTA_ADAPTER.validate_python(v)
    except PydanticValidationError:
        # Pydantic's own check of the field reports the error.
        return v
    # ``int()`` refuses text of more than 4,300 digits, and Pydantic skips any
    # number of leading zeros.
    days = int(match[1].lstrip(b"0") or b"0")
    # ``str()`` puts the minus on the day count only, and Pydantic puts it on the
    # whole duration. The two agree on a zero day count or a zero time part.
    if days == 0 or read == timedelta(days=-days):
        return v
    raise PydanticCustomError(
        "timedelta_ambiguous_text",
        "Text with a negative day count and a time has two readings. Write the "
        "value as an ISO 8601 duration, such as `-PT23H`",
    )
