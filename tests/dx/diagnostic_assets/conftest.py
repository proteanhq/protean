"""Keep the main suite from collecting these files.

``test_asset_diagnostics.py`` copies each file into a temporary skills tree and
runs ``Domain.check`` on it in a child interpreter.
"""

collect_ignore_glob = ["*.py"]
