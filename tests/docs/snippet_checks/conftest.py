"""Keep the main suite from collecting these files.

``test_snippets_runner.py`` copies each file into a temporary docs_src folder,
where a page includes its sections.
"""

collect_ignore_glob = ["*.py"]
