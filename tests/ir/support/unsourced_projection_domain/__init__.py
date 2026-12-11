"""Importable source for the UNSOURCED_PROJECTION_FIELD diagnostic tests.

The rule reads projector method bodies through the behavioral view. The
projections and projectors must therefore be in an importable module. The
element index cannot find a class defined inside a test function, because its
qualname contains ``<locals>``. The test registers
:mod:`~tests.ir.support.unsourced_projection_domain.catalog` as a domain and
builds the IR once.
"""
