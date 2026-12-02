"""Name the install extra for each optional dependency and build its error message.

Protean puts each optional dependency in an install extra, so a plain
``pip install protean`` keeps the base install small. See ADR-0029. Code that
imports a package from a missing extra should raise an error that names the extra.
A bare ``ModuleNotFoundError`` names no extra.
"""

from typing import Literal

FeatureExtra = Literal["server", "shell", "scaffold", "mcp"]

# The CLI abort helper and the FastAPI integration both derive their guard from this
# map, so an extra's package set is defined in exactly one place. Package names use
# the casing ``ImportError.name`` reports, such as ``IPython``.
FEATURE_EXTRA_MODULES: dict[FeatureExtra, tuple[str, ...]] = {
    "server": ("fastapi", "uvicorn", "jinja2"),
    "shell": ("IPython",),
    "scaffold": ("copier",),
    "mcp": ("mcp",),
}


def missing_dependency_message(package: str, extra: FeatureExtra, feature: str) -> str:
    """Return the error message that tells the user which extra to install.

    Args:
        package: The import that failed.
        extra: The install extra that provides *package*.
        feature: What the caller was trying to do, such as ``"'protean new'"``.
    """
    # ``protean server --reload`` prints the same wording when watchfiles is missing.
    return (
        f"{feature} requires the '{package}' package. "
        f"Install it with 'pip install \"protean[{extra}]\"'."
    )
