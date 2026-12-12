"""Keep the main suite from collecting these files.

``test_classes_stay_held_after_shutdown.py`` copies ``guarded_domain.py`` into a
temporary folder, where the supervisor's guard imports it.
"""

collect_ignore_glob = ["*.py"]
