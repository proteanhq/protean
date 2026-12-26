"""Importable source for the PLAIN_ALIAS_FIELD_TYPE diagnostic tests.

The rule reads annotations and aliases from source, so the elements must sit in
an importable package. This module re-exports ``CustomerId`` for the test of a
re-exported alias.
"""

from tests.ir.support.plain_alias_domain.types import CustomerId

__all__ = ["CustomerId"]
