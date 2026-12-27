"""Compare DDL text across the supported SQLAlchemy versions."""

import re

_QUOTED_COLLATION = re.compile(r'\bCOLLATE "([a-z_][a-z0-9_]*)"')


def unquoted_collations(ddl: str) -> str:
    """Return ``ddl`` with the quotes removed from each lower-case collation name.

    SQLAlchemy 2.0 quotes every collation name, and 2.1 quotes only a name that
    needs it.
    """
    return _QUOTED_COLLATION.sub(r"COLLATE \1", ddl)
