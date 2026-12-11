"""Importable source for the UNINDEXED_FILTER_PATH diagnostic tests.

The rule reads method bodies through the behavioral view. The elements that the
rule flags must therefore be in an importable module. A class defined inside a test function
has a ``<locals>`` qualname, and the element index cannot find it. The test
registers subsets of :mod:`~tests.ir.support.unindexed_filter_domain.catalog`
as domains, with the indexes each case needs.
"""
