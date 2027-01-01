"""Keep the main suite from collecting these files.

``test_external_event_dispatch.py`` copies them into a temporary folder and runs them there.
"""

collect_ignore_glob = ["*.py"]
