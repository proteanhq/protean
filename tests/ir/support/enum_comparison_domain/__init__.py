"""Importable source for the ENUM_COMPARED_WITH_RAW_VALUE diagnostic tests.

The rule reads method bodies through the behavioral view, so the elements it
checks must sit in an importable module. A class defined inside a test function
has a ``<locals>`` qualname, and the element index cannot find it.
"""
