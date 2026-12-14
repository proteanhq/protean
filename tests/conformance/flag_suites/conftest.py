"""Keep the main suite from collecting these files.

Each file here is a synthetic test suite. A test in
``tests/conformance/test_every_flag_is_tested.py`` writes it, as is or with one
marker changed, into a scratch folder. The test then collects it in-process
with ``pytest.Module.from_parent`` to run the untested-flag check against a
real set of test items.
"""

collect_ignore_glob = ["*.py"]
