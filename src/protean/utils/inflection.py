"""Convert names between snake_case, CamelCase, dashed and human-readable forms."""

import re


def camelize(string: str, uppercase_first_letter: bool = True) -> str:
    """Convert an underscored string to CamelCase.

    Examples::

        >>> camelize("device_type")
        'DeviceType'
        >>> camelize("device_type", False)
        'deviceType'

    :func:`camelize` does not always undo :func:`underscore`::

        >>> camelize(underscore("IOError"))
        'IoError'

    Args:
        string: An underscored name.
        uppercase_first_letter: ``True`` gives UpperCamelCase and ``False``
            gives lowerCamelCase.
    """
    if uppercase_first_letter:
        return re.sub(r"(?:^|_)(.)", lambda m: m.group(1).upper(), string)
    else:
        return string[0].lower() + camelize(string)[1:]


def dasherize(word: str) -> str:
    """Replace each underscore in *word* with a dash."""
    return word.replace("_", "-")


def humanize(word: str) -> str:
    """Turn an underscored name into a label for display.

    The function strips a trailing ``"_id"``, turns underscores into spaces and
    capitalizes the first word only.

    Examples::

        >>> humanize("employee_salary")
        "Employee salary"
        >>> humanize("author_id")
        "Author"
    """
    word = re.sub(r"_id$", "", word)
    word = word.replace("_", " ")
    word = re.sub(r"(?i)([a-z\d]*)", lambda m: m.group(1).lower(), word)
    word = re.sub(r"^\w", lambda m: m.group(0).upper(), word)
    return word


def titleize(word: str) -> str:
    """Turn a name or phrase into a title for display, with every word capitalized.

    Examples::

      >>> titleize("man from the boondocks")
      "Man From The Boondocks"
      >>> titleize("x-men: the last stand")
      "X Men: The Last Stand"
      >>> titleize("TheManWithoutAPast")
      "The Man Without A Past"
      >>> titleize("raiders_of_the_lost_ark")
      "Raiders Of The Lost Ark"
    """
    return re.sub(
        r"\b('?[a-z])",
        lambda match: match.group(1).capitalize(),
        humanize(underscore(word)),
    )


def underscore(word: str) -> str:
    """Convert a CamelCase or dashed *word* to lowercase with underscores.

    Example::

        >>> underscore("DeviceType")
        "device_type"

    :func:`camelize` does not always undo :func:`underscore`::

        >>> camelize(underscore("IOError"))
        "IoError"
    """
    word = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", word)
    word = re.sub(r"([a-z\d])([A-Z])", r"\1_\2", word)
    word = word.replace("-", "_")
    return word.lower()
