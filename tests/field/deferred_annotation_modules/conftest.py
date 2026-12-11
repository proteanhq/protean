"""Keep the main suite from collecting these files.

``tests/field/test_field_definition_styles.py`` runs each file with ``exec`` in
a fresh module. ``deferred_annotation_style.py`` raises when its class body
runs, so importing it would fail collection.
"""

collect_ignore_glob = ["*.py"]
