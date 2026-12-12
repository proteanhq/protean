"""Keep the main suite from collecting these files.

``tests/field/test_field_definition_styles.py`` runs each file with ``exec`` in
a fresh module that it registers in ``sys.modules`` first.
"""

collect_ignore_glob = ["*.py"]
