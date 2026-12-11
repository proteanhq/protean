"""Keep the main suite from collecting these files.

Each file here is a synthetic test suite that
``tests/conformance/test_every_flag_is_tested.py`` copies into a scratch
folder and collects in-process with ``pytest.Module.from_parent``, to exercise
the untested-flag check against a real set of test items.
"""

collect_ignore_glob = ["*.py"]
