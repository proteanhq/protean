"""Importable modules for the IR tests that parse an element's source file.

Some diagnostics, such as INFRA_IMPORT_IN_DOMAIN, find an element's source file
with ``importlib.util.find_spec`` and parse it. An element defined inside a test
function shares the test module's source, so these tests need a module of their
own.
"""
