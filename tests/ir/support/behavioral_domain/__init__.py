"""Domain package for the tests of the behavioral analysis.

The element index finds a class in two ways. It walks the domain's package on
disk, and it resolves a registered element's ``__module__`` by name. Both ways
need a package that exists on disk and imports. The package walk never finds a
class defined inside a test function. A package written to ``tmp_path`` cannot
test the lookup by name with real Protean elements.

``elements`` holds one element of every type whose methods carry a role tag.
``helpers`` holds a plain class in a module that registers nothing. The index
finds that class only because the walk covers the whole package.
"""
