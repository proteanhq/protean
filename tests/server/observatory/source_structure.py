import re


def js_function_body(source: str, name: str) -> str:
    """Return the text between the braces of the JavaScript function ``name``.

    The scan counts braces and parses nothing, so an unbalanced brace inside a
    string or a regex literal in the body cuts the result short.
    """
    match = re.search(rf"function\s+{re.escape(name)}\s*\(", source)
    assert match, f"the script declares no function {name}"
    start = source.index("{", match.end())
    depth = 0
    for index in range(start, len(source)):
        if source[index] == "{":
            depth += 1
        elif source[index] == "}":
            depth -= 1
            if depth == 0:
                return source[start + 1 : index]
    raise AssertionError(f"function {name} has no closing brace")


def div_block(html: str, opening: str) -> str:
    """Return the ``div`` that starts with the tag text ``opening``, up to its closing tag."""
    start = html.index(opening)
    depth = 0
    for match in re.finditer(r"<div\b|</div>", html[start:]):
        depth += 1 if match.group() == "<div" else -1
        if depth == 0:
            return html[start : start + match.end()]
    raise AssertionError(f"the div {opening!r} has no closing tag")
