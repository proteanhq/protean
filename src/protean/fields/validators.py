"""Validators that check a field's value."""

import re
from typing import Any, cast

from protean.exceptions import ValidationError


class MinLengthValidator:
    """Check that a value has at least ``min_length`` characters.

    Args:
        min_length: The fewest characters allowed, or ``None`` for no check.
    """

    def __init__(self, min_length: int | None) -> None:
        self.min_length = min_length
        self.message = f"value has less than {self.min_length} characters"

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when ``value`` is shorter than ``min_length``."""
        if self.min_length is not None and len(value) < self.min_length:
            raise ValidationError(self.message)


class MaxLengthValidator:
    """Check that a value has at most ``max_length`` characters.

    Args:
        max_length: The most characters allowed, or ``None`` for no check.
    """

    def __init__(self, max_length: int | None) -> None:
        self.max_length = max_length
        self.message = f"value has more than {self.max_length} characters"

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when ``value`` is longer than ``max_length``."""
        if self.max_length is not None and len(value) > self.max_length:
            raise ValidationError(self.message)


class MinValueValidator:
    """Check that a value is at least ``min_value``.

    Args:
        min_value: The lowest value allowed, or ``None`` for no check.
    """

    def __init__(self, min_value: Any) -> None:
        self.min_value = min_value
        self.message = f"value is lesser than {self.min_value}"

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when ``value`` is below ``min_value``."""
        if self.min_value is not None and value < self.min_value:
            raise ValidationError(self.message)


class MaxValueValidator:
    """Check that a value is at most ``max_value``.

    Args:
        max_value: The highest value allowed, or ``None`` for no check.
    """

    def __init__(self, max_value: Any) -> None:
        self.max_value = max_value
        self.message = f"value is greater than {self.max_value}"

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when ``value`` is above ``max_value``."""
        if self.max_value is not None and value > self.max_value:
            raise ValidationError(self.message)


class RegexValidator:
    """Check a value against a regular expression.

    An argument left as ``None`` keeps the class attribute of the same name.

    Args:
        regex: The pattern, as a string or a compiled pattern.
        message: The ``ValidationError`` message.
        code: The error code.
        inverse_match: When true, a match fails the check.
        flags: ``re`` flags. They apply only to a string ``regex``.
    """

    regex: str | re.Pattern[str] = ""
    message = "invalid value"
    code = "invalid"
    inverse_match = False
    flags = 0

    def __init__(
        self,
        regex: str | re.Pattern[str] | None = None,
        message: str | None = None,
        code: str | None = None,
        inverse_match: bool | None = None,
        flags: int | None = None,
    ) -> None:
        if regex is not None:
            self.regex = regex
        if message is not None:
            self.message = message
        if code is not None:
            self.code = code
        if inverse_match is not None:
            self.inverse_match = inverse_match
        if flags is not None:
            self.flags = flags
        if self.flags and not isinstance(self.regex, str):
            raise TypeError(
                "If flags are set, regex must be a regular expression string."
            )

        self.regex = re.compile(self.regex, self.flags)

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when ``str(value)`` has no match for the pattern.

        With ``inverse_match`` set, it raises when ``str(value)`` has a match.
        """
        # ``__init__`` always compiles ``self.regex``, so it is a pattern here.
        compiled_regex = cast("re.Pattern[str]", self.regex)
        regex_matches = compiled_regex.search(str(value))
        invalid_input = regex_matches if self.inverse_match else not regex_matches
        if invalid_input:
            raise ValidationError(self.message)


class PatternValidator:
    """Check that a whole value matches a regular expression.

    ``RegexValidator`` passes a value that holds a match anywhere. This check
    passes a value only when the pattern matches all of it, as ``re.fullmatch``
    does, so ``"ABC-123\\n"`` fails ``[A-Z]{3}-\\d{3}``.

    Args:
        pattern: The regular expression, as a string.

    Raises:
        re.error: ``pattern`` is not a valid regular expression.
    """

    def __init__(self, pattern: str) -> None:
        self.pattern = pattern
        self.regex = re.compile(pattern)
        # The text Pydantic gives for its own ``pattern`` constraint.
        self.message = f"String should match pattern '{pattern}'"

    def __call__(self, value: Any) -> None:
        """Raise ``ValidationError`` when the pattern does not match all of ``value``."""
        if self.regex.fullmatch(value) is None:
            raise ValidationError(self.message)
